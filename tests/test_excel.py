# -*- coding: utf-8 -*-
"""Tests for Excel (.xlsx) and CSV processors."""

from __future__ import annotations

import csv
from pathlib import Path

import openpyxl

from finmask.engine import FinMaskEngine
from finmask.models import MaskMode
from finmask.processors import analyze_excel, mask_excel, restore_excel
from finmask.samples import generate_demo_excel


def test_xlsx_ratio_invariance_formula_protection_and_roundtrip(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    src = generate_demo_excel(tmp_path / "demo.xlsx")
    masked_path = tmp_path / "demo.masked.xlsx"
    restored_path = tmp_path / "demo.restored.xlsx"

    plan, previews = analyze_excel(engine, src, mode=MaskMode.RESEARCH)
    assert len(previews) == 2

    # Verify smart column actions
    col_map = {(c.sheet, c.header): c.action for c in plan.column_plans}
    assert col_map[("持仓明细", "持仓金额(万元)")] == "scale"
    assert col_map[("持仓明细", "持仓占比")] == "keep"
    assert col_map[("持仓明细", "票面利率")] == "keep"
    assert col_map[("持仓明细", "修正久期")] == "keep"
    assert col_map[("持仓明细", "证券代码")] == "keep"

    sess, audit, details = mask_excel(engine, src, masked_path, plan)
    assert audit.scaled_cells_count > 0

    # Check ratio invariance error < 1e-9
    for rp in details["ratio_proofs"]:
        assert rp["max_ratio_error"] < 1e-9

    wb_orig = openpyxl.load_workbook(src, data_only=False)
    wb_mask = openpyxl.load_workbook(masked_path, data_only=False)

    # Formulas must be untouched
    assert wb_mask["持仓明细"]["E7"].value == "=SUM(E2:E6)"
    assert wb_mask["持仓明细"]["F2"].value == "=E2/$E$7"
    # Rates and public tickers preserved in RESEARCH mode
    assert wb_mask["持仓明细"]["G2"].value == 0.0425
    assert wb_mask["持仓明细"]["D2"].value == "113050.SH"
    # Amounts scaled
    assert wb_mask["持仓明细"]["E2"].value != wb_orig["持仓明细"]["E2"].value
    # Sensitive entities masked consistently across sheets
    s1_org = str(wb_mask["持仓明细"]["C2"].value)
    s2_org = str(wb_mask["对手方与客户汇总"]["A2"].value)
    s2_short = str(wb_mask["对手方与客户汇总"]["B2"].value)
    assert s1_org == s2_org
    assert "星河" not in s1_org
    assert "星河" not in s2_short
    assert s2_short.startswith(s1_org[:-1])

    # Roundtrip restoration
    restore_excel(engine, masked_path, restored_path, sess.session_id)
    wb_rest = openpyxl.load_workbook(restored_path, data_only=False)
    assert wb_rest["持仓明细"]["E2"].value == wb_orig["持仓明细"]["E2"].value
    assert wb_rest["持仓明细"]["C2"].value == "星河城市建设投资集团有限公司"
    assert wb_rest["对手方与客户汇总"]["B2"].value == "星河城投"
    assert wb_rest["对手方与客户汇总"]["C2"].value == "陈志远"


def test_xlsx_diligence_mode_shifts_dates_and_masks_tickers(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    src = generate_demo_excel(tmp_path / "demo.xlsx")
    masked_path = tmp_path / "demo_d.masked.xlsx"
    restored_path = tmp_path / "demo_d.restored.xlsx"

    plan, _ = analyze_excel(engine, src, mode=MaskMode.DILIGENCE)
    sess, audit, _ = mask_excel(engine, src, masked_path, plan)
    assert audit.shifted_dates_count == 5

    wb_orig = openpyxl.load_workbook(src, data_only=False)
    wb_mask = openpyxl.load_workbook(masked_path, data_only=False)
    assert wb_mask["持仓明细"]["I2"].value != wb_orig["持仓明细"]["I2"].value
    assert wb_mask["持仓明细"]["D2"].value != "113050.SH"

    restore_excel(engine, masked_path, restored_path, sess.session_id)
    wb_rest = openpyxl.load_workbook(restored_path, data_only=False)
    assert wb_rest["持仓明细"]["I2"].value == wb_orig["持仓明细"]["I2"].value
    assert wb_rest["持仓明细"]["D2"].value == "113050.SH"


def test_csv_mask_and_restore(tmp_path: Path) -> None:
    engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
    csv_src = tmp_path / "positions.csv"
    with csv_src.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["交易对手", "持仓金额(万元)", "票面利率"])
        w.writerow(["晨曦证券股份有限公司", "4000", "3.85%"])
        w.writerow(["云帆资产管理有限公司", "6000", "4.10%"])

    csv_masked = tmp_path / "positions.masked.csv"
    csv_restored = tmp_path / "positions.restored.csv"
    plan, _ = analyze_excel(engine, csv_src, mode=MaskMode.RESEARCH)
    sess, _, details = mask_excel(engine, csv_src, csv_masked, plan)
    assert details["ratio_proofs"][0]["max_ratio_error"] < 1e-9

    masked_text = csv_masked.read_text(encoding="utf-8-sig")
    assert "晨曦证券股份有限公司" not in masked_text
    assert "3.85%" in masked_text

    restore_excel(engine, csv_masked, csv_restored, sess.session_id)
    with csv_restored.open("r", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[1][0] == "晨曦证券股份有限公司"
    assert float(rows[1][1]) == 4000.0
