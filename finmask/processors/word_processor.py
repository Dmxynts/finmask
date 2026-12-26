# -*- coding: utf-8 -*-
"""Word (.docx) processor covering body paragraphs, tables, headers, and footers."""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from finmask.compliance import annotate_plan_entities, assess_plan
from finmask.engine import FinMaskEngine, shift_date_string
from finmask.models import AuditRecord, EntityType, MaskMode, MaskPlan
from finmask.vault import VaultSession, _generate_date_shift_days


def _iter_table_paragraphs(table: Table) -> Iterable[Paragraph]:
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                yield p
            for nested in cell.tables:
                yield from _iter_table_paragraphs(nested)


def _iter_all_paragraphs(doc: Document) -> Iterable[Paragraph]:
    for p in doc.paragraphs:
        yield p
    for t in doc.tables:
        yield from _iter_table_paragraphs(t)
    for section in doc.sections:
        for hf in (
            section.header,
            section.footer,
            section.first_page_header,
            section.first_page_footer,
            section.even_page_header,
            section.even_page_footer,
        ):
            if hf is None:
                continue
            for p in hf.paragraphs:
                yield p
            for t in hf.tables:
                yield from _iter_table_paragraphs(t)


def _replace_in_paragraph(paragraph: Paragraph, replacer) -> int:
    """Replace text inside a python-docx Paragraph, handling cross-run XML splits cleanly."""
    full_text = paragraph.text
    if not full_text:
        return 0

    new_text, extra = replacer(full_text)
    if new_text == full_text:
        return extra

    runs = paragraph.runs
    if not runs:
        paragraph.text = new_text
        return extra

    # If every change fits neatly inside single runs, edit per-run to keep mixed formatting
    if len(runs) == 1:
        runs[0].text = new_text
        return extra

    # Check if run-by-run replacement produces identical full text; if so, preserve per-run formatting
    run_outputs: list[str] = []
    for r in runs:
        rt, _ = replacer(r.text)
        run_outputs.append(rt)
    if "".join(run_outputs) == new_text:
        for r, rt in zip(runs, run_outputs):
            if r.text != rt:
                r.text = rt
        return extra

    # Cross-run match: place replaced text into first non-empty run (keeps its font/size/color) and clear rest
    target_idx = 0
    for idx, r in enumerate(runs):
        if r.text:
            target_idx = idx
            break
    for idx, r in enumerate(runs):
        r.text = new_text if idx == target_idx else ""
    return extra


def analyze_docx(
    engine: FinMaskEngine,
    path: str | Path,
    mode: MaskMode = MaskMode.RESEARCH,
    custom_terms: Iterable[str] | None = None,
    whitelist_terms: Iterable[str] | None = None,
    backend: str = "default",
) -> tuple[MaskPlan, str]:
    """Analyze a .docx file across paragraphs, tables, headers, and footers."""
    t0 = time.perf_counter()
    doc = Document(str(path))
    texts = [p.text for p in _iter_all_paragraphs(doc) if p.text and p.text.strip()]
    _, groups, _ = engine.detect_in_texts(
        texts,
        mode=mode,
        custom_terms=custom_terms,
        whitelist_terms=whitelist_terms,
        backend=backend,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    plan = MaskPlan(
        mode=mode,
        entities=groups,
        detections=[],
        column_plans=[],
        date_shift_enabled=(mode == MaskMode.DILIGENCE),
        duration_ms=elapsed_ms,
    )
    annotate_plan_entities(plan)
    plan.compliance_summary = assess_plan(plan, irreversible=False)
    preview_text = "\n".join(texts[:30])
    return plan, preview_text


def mask_docx(
    engine: FinMaskEngine,
    path: str | Path,
    out_path: str | Path,
    plan: MaskPlan,
    session_id: str | None = None,
    irreversible: bool = False,
) -> tuple[VaultSession | None, AuditRecord, str]:
    """Mask all text surfaces in a .docx file and save masked copy."""
    t0 = time.perf_counter()
    p = Path(path)
    doc = Document(str(p))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    use_irrev = irreversible or plan.irreversible
    annotate_plan_entities(plan)
    summary = assess_plan(plan, irreversible=use_irrev)
    plan.compliance_summary = summary
    input_hash = hashlib.sha256(p.read_bytes()).hexdigest()[:16]

    orig_to_ph, ph_to_orig, counts = engine._build_mapping_from_groups(
        plan.entities, irreversible=use_irrev, mode=plan.mode
    )
    if use_irrev:
        sess: VaultSession | None = None
        date_delta = _generate_date_shift_days() if plan.date_shift_enabled else None
        rec_sid = f"ANON-{secrets.token_hex(4)}"
    else:
        sess = engine.vault.new_session(
            mode=plan.mode.value,
            placeholder_to_orig=ph_to_orig,
            orig_to_placeholder=orig_to_ph,
            session_id=session_id,
        )
        date_delta = sess.date_shift_days if plan.date_shift_enabled else None
        rec_sid = sess.session_id

    date_shifted_to_orig: dict[str, str] = {}
    shifted_total = 0

    def _repl(s: str) -> tuple[str, int]:
        return engine.replace_text_using_mapping(
            s,
            orig_to_ph,
            date_shift_days=date_delta,
            date_orig_to_ph=None if use_irrev else date_shifted_to_orig,
        )

    for para in _iter_all_paragraphs(doc):
        shifted_total += _replace_in_paragraph(para, _repl)

    doc.save(str(out))

    if date_shifted_to_orig and sess is not None:
        sess.excel_metadata["text_shifted_dates"] = date_shifted_to_orig
        counts[EntityType.DATE.value] = shifted_total
    elif shifted_total:
        counts[EntityType.DATE.value] = shifted_total
    if sess is not None:
        sess.excel_metadata["file_ext"] = ".docx"
        engine.vault.save_session(sess)

    duration_ms = round((time.perf_counter() - t0) * 1000 + plan.duration_ms, 2)
    audit = AuditRecord(
        session_id=rec_sid,
        timestamp=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        mode=plan.mode.value,
        input_type="docx",
        entity_counts=counts,
        scaled_cells_count=0,
        shifted_dates_count=shifted_total,
        duration_ms=duration_ms,
        max_jrt0197_level=summary["max_jrt0197_level"],
        level_breakdown=summary["level_breakdown"],
        processing_nature=summary["processing_nature"],
        input_sha256=input_hash,
    )
    engine.vault.append_audit(audit)

    masked_preview = "\n".join(para.text for para in _iter_all_paragraphs(doc) if para.text and para.text.strip())[:4000]
    return sess, audit, masked_preview


def restore_docx(
    engine: FinMaskEngine,
    masked_path: str | Path,
    out_path: str | Path,
    session_id: str,
) -> Path:
    """Restore masked entities and shifted dates in a .docx file."""
    sess = engine.vault.load_session(session_id)
    doc = Document(str(masked_path))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    shifted_map: dict[str, str] = sess.excel_metadata.get("text_shifted_dates", {})
    d_pat = (
        re.compile("|".join(re.escape(k) for k in sorted(shifted_map.keys(), key=len, reverse=True)))
        if shifted_map
        else None
    )
    ph_to_orig = sess.placeholder_to_orig
    ph_pat = (
        re.compile("|".join(re.escape(k) for k in sorted(ph_to_orig.keys(), key=len, reverse=True)))
        if ph_to_orig
        else None
    )

    def _restore_str(s: str) -> tuple[str, int]:
        res = s
        if d_pat is not None:
            res = d_pat.sub(lambda m: shifted_map[m.group(0)], res)
        if ph_pat is not None:
            res = ph_pat.sub(lambda m: ph_to_orig[m.group(0)], res)
        return res, 0

    for p in _iter_all_paragraphs(doc):
        _replace_in_paragraph(p, _restore_str)

    doc.save(str(out))
    return out
