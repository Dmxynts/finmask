# -*- coding: utf-8 -*-
"""Tests for Word (.docx) processor including headers, footers, tables, and cross-run XML."""

from __future__ import annotations

from pathlib import Path

from docx import Document

from finmask.engine import FinMaskEngine
from finmask.models import MaskMode
from finmask.processors import analyze_docx, mask_docx, restore_docx
from finmask.samples import FICTIONAL_CARD_1, FICTIONAL_ID_1, generate_demo_docx


def test_docx_body_table_header_footer_and_cross_run_roundtrip(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    src = generate_demo_docx(tmp_path / "memo.docx")
    # Add a paragraph intentionally split mid-entity across XML runs
    doc = Document(str(src))
    split_p = doc.add_paragraph()
    split_p.add_run("跨Run测试：星河城市")
    split_p.add_run("建设投资集团有限公司（陈")
    split_p.add_run("志远）")
    doc.save(str(src))

    masked_path = tmp_path / "memo.masked.docx"
    restored_path = tmp_path / "memo.restored.docx"

    plan, _ = analyze_docx(engine, src, mode=MaskMode.DILIGENCE)
    sess, _, _ = mask_docx(engine, src, masked_path, plan)

    d_mask = Document(str(masked_path))
    hdr_text = d_mask.sections[0].header.paragraphs[0].text
    ftr_text = d_mask.sections[0].footer.paragraphs[0].text
    body_text = "\n".join(p.text for p in d_mask.paragraphs)
    table_text = "\n".join(c.text for r in d_mask.tables[0].rows for c in r.cells)
    all_masked = "\n".join([hdr_text, ftr_text, body_text, table_text])

    for secret in [
        "晨曦证券股份有限公司",
        "星河城市建设投资集团有限公司",
        "星河城投",
        "陈志远",
        "林书瑶",
        "苏婉晴",
        "13800138001",
        FICTIONAL_ID_1,
        FICTIONAL_CARD_1,
        "HT-2026-XF09",
    ]:
        assert secret not in all_masked, f"Leaked in docx: {secret}"

    # Public regulator / benchmark terms preserved
    assert "证监会" in body_text
    assert "中债估值" in body_text

    restore_docx(engine, masked_path, restored_path, sess.session_id)
    d_orig = Document(str(src))
    d_rest = Document(str(restored_path))

    assert [p.text for p in d_rest.paragraphs] == [p.text for p in d_orig.paragraphs]
    assert d_rest.sections[0].header.paragraphs[0].text == d_orig.sections[0].header.paragraphs[0].text
    assert d_rest.sections[0].footer.paragraphs[0].text == d_orig.sections[0].footer.paragraphs[0].text
    assert [c.text for r in d_rest.tables[0].rows for c in r.cells] == [
        c.text for r in d_orig.tables[0].rows for c in r.cells
    ]
