# -*- coding: utf-8 -*-
"""Tests for JR/T 0197/0158 compliance grading, irreversible anonymization, and destruction certificates."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from finmask.engine import FinMaskEngine
from finmask.models import EntityType, MaskMode
from finmask.processors import analyze_docx, analyze_excel, mask_docx, mask_excel
from finmask.samples import (
    DEMO_TEXT,
    FICTIONAL_CARD_1,
    FICTIONAL_ID_1,
    generate_demo_docx,
    generate_demo_excel,
)
from finmask.web.app import create_app


def test_jrt0197_grading_and_summary(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    plan = engine.analyze_text(DEMO_TEXT, mode=MaskMode.RESEARCH)

    assert plan.compliance_summary["max_jrt0197_level"] == "L4"
    assert plan.compliance_summary["processing_nature"] == "reversible_deid"
    assert plan.compliance_summary["level_breakdown"].get("L4", 0) >= 2

    id_groups = [g for g in plan.entities if g.entity_type == EntityType.ID_CARD]
    org_groups = [g for g in plan.entities if g.entity_type == EntityType.ORG]
    assert id_groups and all(g.jrt0197_level == "L4" for g in id_groups)
    assert id_groups and all(g.nfra_category == "一般-敏感数据" for g in id_groups)
    assert org_groups and all(g.jrt0197_level == "L2" for g in org_groups)


def test_irreversible_anonymization_text_excel_word_no_vault(tmp_path: Path) -> None:
    vault_dir = tmp_path / ".vault"
    engine = FinMaskEngine(vault_dir=vault_dir)

    # 1. Text
    plan = engine.analyze_text(DEMO_TEXT, mode=MaskMode.DILIGENCE)
    masked, sess, audit = engine.apply_text(DEMO_TEXT, plan, irreversible=True)
    assert sess is None
    assert audit.session_id.startswith("ANON-")
    assert audit.processing_nature == "irreversible_anon"
    assert audit.max_jrt0197_level == "L4"
    assert len(audit.input_sha256) == 16
    assert "[已匿名_L4_身份证]" in masked
    assert FICTIONAL_ID_1 not in masked
    assert FICTIONAL_CARD_1 not in masked
    assert list(vault_dir.glob("*.vault")) == []

    # 2. Excel (still preserves ratios!)
    xl_src = generate_demo_excel(tmp_path / "demo.xlsx")
    xl_out = tmp_path / "demo.anon.xlsx"
    xl_plan, _ = analyze_excel(engine, xl_src, mode=MaskMode.RESEARCH)
    xl_sess, xl_audit, details = mask_excel(engine, xl_src, xl_out, xl_plan, irreversible=True)
    assert xl_sess is None
    assert xl_audit.processing_nature == "irreversible_anon"
    assert details["scale_factor"] is None
    for rp in details["ratio_proofs"]:
        assert rp["max_ratio_error"] < 1e-9
    assert list(vault_dir.glob("*.vault")) == []

    # 3. Word
    doc_src = generate_demo_docx(tmp_path / "memo.docx")
    doc_out = tmp_path / "memo.anon.docx"
    doc_plan, _ = analyze_docx(engine, doc_src, mode=MaskMode.DILIGENCE)
    doc_sess, doc_audit, preview = mask_docx(engine, doc_src, doc_out, doc_plan, irreversible=True)
    assert doc_sess is None
    assert doc_audit.processing_nature == "irreversible_anon"
    assert "星河城市建设投资集团有限公司" not in preview
    assert list(vault_dir.glob("*.vault")) == []

    # Verify audit log contains zero plaintext
    audit_text = (vault_dir / "audit.jsonl").read_text(encoding="utf-8")
    for secret in ["星河城市建设投资集团有限公司", "陈志远", FICTIONAL_ID_1, FICTIONAL_CARD_1]:
        assert secret not in audit_text
    records = [json.loads(line) for line in audit_text.splitlines() if line.strip()]
    assert len(records) == 3
    assert all(r["processing_nature"] == "irreversible_anon" for r in records)


def test_burn_with_certificate_and_web_api(tmp_path: Path) -> None:
    app = create_app(vault_dir=tmp_path / ".vault", work_dir=tmp_path / "work")
    client = TestClient(app)

    a_resp = client.post("/api/analyze/text", json={"text": DEMO_TEXT, "mode": "research"})
    assert a_resp.status_code == 200
    plan = a_resp.json()
    assert plan["compliance_summary"]["max_jrt0197_level"] == "L4"

    # Irreversible mask via Web API
    m_anon = client.post(
        "/api/mask/text",
        json={
            "text": DEMO_TEXT,
            "mode": "research",
            "entities": plan["entities"],
            "date_shift_enabled": False,
            "irreversible": True,
        },
    )
    assert m_anon.status_code == 200
    assert m_anon.json()["reversible"] is False
    assert m_anon.json()["audit"]["processing_nature"] == "irreversible_anon"
    assert list((tmp_path / ".vault").glob("*.vault")) == []

    # Reversible mask -> delete with destruction certificate
    m_rev = client.post(
        "/api/mask/text",
        json={
            "text": DEMO_TEXT,
            "mode": "research",
            "entities": plan["entities"],
            "date_shift_enabled": False,
            "irreversible": False,
        },
    )
    assert m_rev.status_code == 200
    sid = m_rev.json()["session_id"]
    assert m_rev.json()["reversible"] is True

    d_resp = client.delete(f"/api/vaults/{sid}")
    assert d_resp.status_code == 200
    cert = d_resp.json()["certificate"]
    assert cert["session_id"] == sid
    assert cert["status"] == "DESTROYED"
    assert cert["overwritten_bytes"] > 0
    assert cert["method"] == "ZERO_OVERWRITE_FSYNC_UNLINK"
