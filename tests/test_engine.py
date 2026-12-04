# -*- coding: utf-8 -*-
"""Tests for core FinMaskEngine, recognizers, alias normalization, vault, and audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from finmask.engine import FinMaskEngine
from finmask.models import MaskMode
from finmask.samples import (
    DEMO_TEXT,
    FICTIONAL_CARD_1,
    FICTIONAL_ID_1,
)


def test_research_mode_masks_sensitive_and_preserves_public(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    plan = engine.analyze_text(DEMO_TEXT, mode=MaskMode.RESEARCH)
    masked, sess, audit = engine.apply_text(DEMO_TEXT, plan)

    # Sensitive entities & short aliases must be masked
    for secret in [
        "星澜稳盈1号集合资产管理计划",
        "晨曦证券股份有限公司",
        "晨曦证券",
        "海川商业银行股份有限公司深圳分行",
        "海川银行",
        "星河城市建设投资集团有限公司",
        "星河城投",
        "陈志远",
        "林书瑶",
        "周明轩",
        FICTIONAL_ID_1,
        FICTIONAL_CARD_1,
        "13800138001",
        "chen.zy@chenxisec-demo.cn",
        "91320100MA1X88990K",
        "HT-2026-XF09",
        "10.24.18.66:8080",
        "ZX88201944",
    ]:
        assert secret not in masked, f"Secret leaked in masked text: {secret}"

    # Public terms & tickers must remain unmasked in RESEARCH mode
    for pub in ["中债估值", "LPR", "SHIBOR", "沪深300", "证监会", "上交所", "113050.SH"]:
        assert pub in masked, f"Public term falsely masked: {pub}"

    # Lossless roundtrip
    restored = engine.restore_text(masked, sess.session_id)
    assert restored == DEMO_TEXT

    # Full-name and short-name share group placeholder prefix
    org_groups = [g for g in plan.entities if g.canonical == "星河城市建设投资集团有限公司"]
    assert len(org_groups) == 1
    assert "星河城投" in org_groups[0].aliases
    assert org_groups[0].placeholder_for("星河城投").startswith(org_groups[0].placeholder[:-1])

    # Audit log must contain ZERO plaintext
    audit_text = (tmp_path / ".vault" / "audit.jsonl").read_text(encoding="utf-8")
    for secret in ["星河城市建设投资集团有限公司", "陈志远", FICTIONAL_ID_1, FICTIONAL_CARD_1]:
        assert secret not in audit_text
    parsed = json.loads(audit_text.splitlines()[0])
    assert parsed["session_id"] == sess.session_id


def test_diligence_mode_masks_tickers_and_shifts_dates_losslessly(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    plan = engine.analyze_text(DEMO_TEXT, mode=MaskMode.DILIGENCE)
    masked, sess, _ = engine.apply_text(DEMO_TEXT, plan)

    assert "113050.SH" not in masked
    assert "2026-11-28" not in masked
    restored = engine.restore_text(masked, sess.session_id)
    assert restored == DEMO_TEXT


def test_vault_encryption_and_burn(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    plan = engine.analyze_text(DEMO_TEXT, mode=MaskMode.RESEARCH)
    _, sess, _ = engine.apply_text(DEMO_TEXT, plan)

    vault_file = tmp_path / ".vault" / f"{sess.session_id}.vault"
    assert vault_file.exists()
    raw_bytes = vault_file.read_bytes()
    assert "星河城市建设投资集团有限公司".encode("utf-8") not in raw_bytes

    assert engine.vault.burn(sess.session_id) is True
    assert not vault_file.exists()
    with pytest.raises(FileNotFoundError):
        engine.restore_text("test", sess.session_id)


def test_custom_terms_and_whitelist_override(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    text = "拟启动内部代号Apollo项目，对手方为星河城投（联系张伟）。"
    plan = engine.analyze_text(text, custom_terms=["Apollo"], whitelist_terms=["张伟"])
    masked, sess, _ = engine.apply_text(text, plan)
    assert "Apollo" not in masked
    assert "张伟" in masked
    assert engine.restore_text(masked, sess.session_id) == text
