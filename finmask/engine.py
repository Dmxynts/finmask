# -*- coding: utf-8 -*-
"""Core FinMaskEngine orchestrating detection, normalization, masking, and restoration."""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from finmask.compliance import annotate_plan_entities, assess_plan, irreversible_tag_for
from finmask.models import (
    AuditRecord,
    Detection,
    EntityGroup,
    EntityType,
    MaskMode,
    MaskPlan,
)
from finmask.normalizer import build_entity_groups, expand_aliases_in_texts, resolve_overlaps
from finmask.recognizers import (
    BaseRecognizer,
    FinancialPatternRecognizer,
    GLiNERRecognizer,
    JiebaRecognizer,
    OllamaRecognizer,
    RegexRecognizer,
)
from finmask.vault import LocalVault, VaultSession

_DATE_VALUE_RE = re.compile(r"(\d{4})([-/.年])(\d{1,2})([-/.月])(\d{1,2})(日?)")


def shift_date_string(date_str: str, delta_days: int) -> str:
    """Shift a date string while preserving its original separator/padding style."""
    m = _DATE_VALUE_RE.fullmatch(date_str.strip())
    if not m:
        return date_str
    year, sep1, month, sep2, day, suffix = m.groups()
    try:
        dt = datetime(int(year), int(month), int(day)) + timedelta(days=delta_days)
    except ValueError:
        return date_str
    m_str = f"{dt.month:02d}" if len(month) == 2 else str(dt.month)
    d_str = f"{dt.day:02d}" if len(day) == 2 else str(dt.day)
    return f"{dt.year}{sep1}{m_str}{sep2}{d_str}{suffix}"


class FinMaskEngine:
    """Offline Chinese financial desensitization engine."""

    def __init__(self, vault_dir: str | Path | None = None):
        self.vault = LocalVault(vault_dir=vault_dir)

    def _build_recognizers(self, backend: str = "default") -> list[BaseRecognizer]:
        recs: list[BaseRecognizer] = [
            RegexRecognizer(),
            FinancialPatternRecognizer(),
            JiebaRecognizer(),
        ]
        if backend == "gliner":
            recs.append(GLiNERRecognizer())
        elif backend == "ollama":
            recs.append(OllamaRecognizer())
        elif backend != "default":
            raise ValueError(f"Unknown NER backend: {backend}")
        return recs

    def detect_in_texts(
        self,
        texts: list[str],
        mode: MaskMode = MaskMode.RESEARCH,
        custom_terms: Iterable[str] | None = None,
        whitelist_terms: Iterable[str] | None = None,
        backend: str = "default",
    ) -> tuple[list[list[Detection]], list[EntityGroup], float]:
        t0 = time.perf_counter()
        recognizers = self._build_recognizers(backend=backend)
        custom_list = [t.strip() for t in (custom_terms or []) if t and t.strip()]
        wl_set = {t.strip() for t in (whitelist_terms or []) if t and t.strip()}

        raw_per_text: list[list[Detection]] = []
        for text in texts:
            dets: list[Detection] = []
            for rec in recognizers:
                dets.extend(rec.detect(text, mode))
            for term in custom_list:
                pos = 0
                while True:
                    idx = text.find(term, pos)
                    if idx == -1:
                        break
                    dets.append(Detection(idx, idx + len(term), term, EntityType.CUSTOM, "custom", priority=100))
                    pos = idx + len(term)
            if wl_set:
                dets = [d for d in dets if d.text not in wl_set]
            raw_per_text.append(dets)

        expanded = expand_aliases_in_texts(texts, raw_per_text)
        if wl_set:
            expanded = [resolve_overlaps([d for d in dets if d.text not in wl_set]) for dets in expanded]

        groups = build_entity_groups(expanded)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return expanded, groups, elapsed_ms

    def analyze_text(
        self,
        text: str,
        mode: MaskMode = MaskMode.RESEARCH,
        custom_terms: Iterable[str] | None = None,
        whitelist_terms: Iterable[str] | None = None,
        backend: str = "default",
    ) -> MaskPlan:
        expanded, groups, elapsed_ms = self.detect_in_texts(
            [text],
            mode=mode,
            custom_terms=custom_terms,
            whitelist_terms=whitelist_terms,
            backend=backend,
        )
        plan = MaskPlan(
            mode=mode,
            entities=groups,
            detections=expanded[0] if expanded else [],
            date_shift_enabled=(mode == MaskMode.DILIGENCE),
            duration_ms=elapsed_ms,
        )
        annotate_plan_entities(plan)
        plan.compliance_summary = assess_plan(plan, irreversible=False)
        return plan

    def _build_mapping_from_groups(
        self,
        groups: list[EntityGroup],
        irreversible: bool = False,
        mode: MaskMode = MaskMode.RESEARCH,
    ) -> tuple[dict[str, str], dict[str, str], dict[str, int]]:
        from finmask.compliance import classify_entity

        orig_to_ph: dict[str, str] = {}
        ph_to_orig: dict[str, str] = {}
        counts: dict[str, int] = {}
        for g in groups:
            if not g.enabled:
                continue
            counts[g.entity_type.value] = counts.get(g.entity_type.value, 0) + g.count
            tag = classify_entity(g.entity_type, mode=mode)
            lvl = g.jrt0197_level or tag.jrt0197_level
            for form in g.all_forms():
                if irreversible:
                    orig_to_ph[form] = irreversible_tag_for(g.entity_type, lvl)
                else:
                    ph = g.placeholder_for(form)
                    orig_to_ph[form] = ph
                    ph_to_orig[ph] = form
        return orig_to_ph, ph_to_orig, counts

    def replace_text_using_mapping(
        self,
        text: str,
        orig_to_ph: dict[str, str],
        date_shift_days: int | None = None,
        date_orig_to_ph: dict[str, str] | None = None,
    ) -> tuple[str, int]:
        """Replace all enabled entity forms (longest-first) and optionally shift dates."""
        if not text:
            return text, 0

        # Build replacement pattern from all enabled entity strings (longest first avoids partial clash)
        terms = sorted(orig_to_ph.keys(), key=len, reverse=True)
        out = text
        if terms:
            pattern = re.compile("|".join(re.escape(t) for t in terms))
            out = pattern.sub(lambda m: orig_to_ph[m.group(0)], out)

        shifted_dates = 0
        if date_shift_days is not None:
            def _date_sub(m: re.Match[str]) -> str:
                nonlocal shifted_dates
                orig_d = m.group(0)
                shifted = shift_date_string(orig_d, date_shift_days)
                if shifted != orig_d:
                    shifted_dates += 1
                    if date_orig_to_ph is not None:
                        # Record exact shifted->orig so restore recovers format 100%
                        date_orig_to_ph[shifted] = orig_d
                return shifted

            out = _DATE_VALUE_RE.sub(_date_sub, out)

        return out, shifted_dates

    def apply_text(
        self,
        text: str,
        plan: MaskPlan,
        session_id: str | None = None,
        irreversible: bool = False,
    ) -> tuple[str, VaultSession | None, AuditRecord]:
        t0 = time.perf_counter()
        use_irrev = irreversible or plan.irreversible
        annotate_plan_entities(plan)
        summary = assess_plan(plan, irreversible=use_irrev)
        plan.compliance_summary = summary

        orig_to_ph, ph_to_orig, counts = self._build_mapping_from_groups(
            plan.entities, irreversible=use_irrev, mode=plan.mode
        )
        input_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

        if use_irrev:
            anon_sid = f"ANON-{secrets.token_hex(4)}"
            from finmask.vault import _generate_date_shift_days

            date_delta = _generate_date_shift_days() if plan.date_shift_enabled else None
            masked_text, shifted_count = self.replace_text_using_mapping(
                text,
                orig_to_ph,
                date_shift_days=date_delta,
                date_orig_to_ph=None,
            )
            if shifted_count:
                counts[EntityType.DATE.value] = shifted_count
            sess: VaultSession | None = None
            rec_sid = anon_sid
        else:
            sess = self.vault.new_session(
                mode=plan.mode.value,
                placeholder_to_orig=ph_to_orig,
                orig_to_placeholder=orig_to_ph,
                session_id=session_id,
            )
            date_delta = sess.date_shift_days if plan.date_shift_enabled else None
            date_shifted_to_orig: dict[str, str] = {}
            masked_text, shifted_count = self.replace_text_using_mapping(
                text,
                orig_to_ph,
                date_shift_days=date_delta,
                date_orig_to_ph=date_shifted_to_orig,
            )
            if date_shifted_to_orig:
                sess.excel_metadata["text_shifted_dates"] = date_shifted_to_orig
                self.vault.save_session(sess)
                counts[EntityType.DATE.value] = shifted_count
            rec_sid = sess.session_id

        duration_ms = round((time.perf_counter() - t0) * 1000 + plan.duration_ms, 2)
        audit = AuditRecord(
            session_id=rec_sid,
            timestamp=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            mode=plan.mode.value,
            input_type="text",
            entity_counts=counts,
            scaled_cells_count=0,
            shifted_dates_count=shifted_count,
            duration_ms=duration_ms,
            max_jrt0197_level=summary["max_jrt0197_level"],
            level_breakdown=summary["level_breakdown"],
            processing_nature=summary["processing_nature"],
            input_sha256=input_hash,
        )
        self.vault.append_audit(audit)
        return masked_text, sess, audit

    def restore_text(self, masked_text: str, session_id: str) -> str:
        """Restore placeholders and shifted dates in `masked_text` using local Vault."""
        sess = self.vault.load_session(session_id)
        out = masked_text
        # Restore exact shifted dates first if recorded
        shifted_map: dict[str, str] = sess.excel_metadata.get("text_shifted_dates", {})
        if shifted_map:
            d_pat = re.compile("|".join(re.escape(k) for k in sorted(shifted_map.keys(), key=len, reverse=True)))
            out = d_pat.sub(lambda m: shifted_map[m.group(0)], out)

        if sess.placeholder_to_orig:
            keys = sorted(sess.placeholder_to_orig.keys(), key=len, reverse=True)
            pat = re.compile("|".join(re.escape(k) for k in keys))
            out = pat.sub(lambda m: sess.placeholder_to_orig[m.group(0)], out)
        return out
