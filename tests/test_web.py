# -*- coding: utf-8 -*-
"""End-to-end FastAPI Web UI and static asset offline verification tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from finmask.samples import DEMO_TEXT, generate_demo_docx, generate_demo_excel
from finmask.web.app import STATIC_DIR, create_app


def test_static_assets_have_zero_external_urls() -> None:
    for p in STATIC_DIR.iterdir():
        if p.is_file():
            content = p.read_text(encoding="utf-8")
            assert "http://" not in content, f"External http URL found in {p.name}"
            assert "https://" not in content, f"External https URL found in {p.name}"


def test_web_text_excel_word_and_vault_lifecycle(tmp_path: Path) -> None:
    app = create_app(vault_dir=tmp_path / ".vault", work_dir=tmp_path / "work")
    client = TestClient(app)

    # Index page & sample text
    assert client.get("/").status_code == 200
    s_resp = client.get("/api/sample-text")
    assert s_resp.status_code == 200
    assert "星河城市建设投资集团有限公司" in s_resp.json()["text"]

    # Analyze -> Mask -> Restore text
    a_resp = client.post("/api/analyze/text", json={"text": DEMO_TEXT, "mode": "research"})
    assert a_resp.status_code == 200
    plan = a_resp.json()

    m_resp = client.post(
        "/api/mask/text",
        json={
            "text": DEMO_TEXT,
            "mode": "research",
            "entities": plan["entities"],
            "date_shift_enabled": plan["date_shift_enabled"],
        },
    )
    assert m_resp.status_code == 200
    m_data = m_resp.json()
    sid = m_data["session_id"]
    assert "星河城投" not in m_data["masked_text"]

    r_resp = client.post("/api/restore/text", json={"masked_text": m_data["masked_text"], "session_id": sid})
    assert r_resp.status_code == 200
    assert r_resp.json()["restored_text"] == DEMO_TEXT

    # Upload real generated Excel, mask, download, and restore
    xl_src = generate_demo_excel(tmp_path / "upload.xlsx")
    with xl_src.open("rb") as f:
        af_resp = client.post(
            "/api/analyze/file",
            files={"file": ("upload.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"mode": "research"},
        )
    assert af_resp.status_code == 200
    af_data = af_resp.json()

    mf_resp = client.post(
        "/api/mask/file",
        json={
            "file_token": af_data["file_token"],
            "mode": "research",
            "entities": af_data["plan"]["entities"],
            "column_plans": af_data["plan"]["column_plans"],
            "date_shift_enabled": False,
        },
    )
    assert mf_resp.status_code == 200
    mf_data = mf_resp.json()
    dl_resp = client.get(f"/api/download/{mf_data['download_token']}")
    assert dl_resp.status_code == 200
    assert len(dl_resp.content) > 1000

    rf_resp = client.post(
        "/api/restore/file",
        files={"file": ("masked.xlsx", dl_resp.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"session_id": mf_data["session_id"]},
    )
    assert rf_resp.status_code == 200
    dl_rest = client.get(f"/api/download/{rf_resp.json()['download_token']}")
    assert dl_rest.status_code == 200

    # Upload real generated Word, mask, download
    doc_src = generate_demo_docx(tmp_path / "memo.docx")
    with doc_src.open("rb") as f:
        ad_resp = client.post(
            "/api/analyze/file",
            files={"file": ("memo.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"mode": "diligence"},
        )
    assert ad_resp.status_code == 200
    ad_data = ad_resp.json()
    md_resp = client.post(
        "/api/mask/file",
        json={
            "file_token": ad_data["file_token"],
            "mode": "diligence",
            "entities": ad_data["plan"]["entities"],
            "column_plans": [],
            "date_shift_enabled": True,
        },
    )
    assert md_resp.status_code == 200

    # Audit & burn vault
    audit_resp = client.get("/api/audit")
    assert audit_resp.status_code == 200
    assert len(audit_resp.json()["records"]) >= 3

    burn_resp = client.delete(f"/api/vaults/{sid}")
    assert burn_resp.status_code == 200
    assert burn_resp.json()["burned"] is True
