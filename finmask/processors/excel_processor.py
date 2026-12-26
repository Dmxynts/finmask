# -*- coding: utf-8 -*-
"""Excel (.xlsx) and CSV processors with ratio-preserving financial scaling and formula protection."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import openpyxl
from openpyxl.utils import get_column_letter

from finmask.compliance import annotate_plan_entities, assess_plan
from finmask.engine import FinMaskEngine, shift_date_string
from finmask.models import (
    AuditRecord,
    EntityType,
    ExcelColumnPlan,
    MaskMode,
    MaskPlan,
)
from finmask.vault import VaultSession, _generate_date_shift_days, _generate_scale_factor

_KEEP_HEADER_RE = re.compile(
    r"(率|%|比例|占比|权重|久期|凸性|期限|年限|评级|分位|排名|序号|编号|代码|净价|全价|转股价|溢价|YTM|DV01|PE|PB|ROE|EPS|数量|笔数)",
    re.IGNORECASE,
)
_DATE_HEADER_RE = re.compile(r"(日期|到期日|起息日|行权日|交易日|发行日|回售日|时间)")
_SCALE_HEADER_RE = re.compile(
    r"(金额|市值|面值|余额|成本|规模|本金|利息|损益|盈亏|营收|收入|利润|现金流|成交额|持仓|资产|负债|总额|净额|认购|兑付|万元|亿元|元)"
)
_NUMERIC_STR_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_DATE_STR_RE = re.compile(r"^\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?$")


def _is_formula(val: Any) -> bool:
    return isinstance(val, str) and val.startswith("=")


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _classify_column(
    sheet_name: str,
    col_idx: int,
    header: str,
    cells: list[tuple[Any, str | None]],
    mode: MaskMode,
) -> ExcelColumnPlan:
    """Determine masking action for an Excel/CSV column."""
    col_letter = get_column_letter(col_idx)
    samples = [str(v) for v, _ in cells if v is not None and str(v).strip()][:3]
    non_formula_vals = [(v, nf) for v, nf in cells if v is not None and not _is_formula(v)]

    # Check explicit % formatting first
    has_pct_fmt = any(nf and "%" in nf for _, nf in non_formula_vals)
    if has_pct_fmt:
        return ExcelColumnPlan(
            sheet=sheet_name,
            col_idx=col_idx,
            col_letter=col_letter,
            header=header,
            action="keep",
            reason="百分比格式原样保留",
            sample_values=samples,
        )

    # Check date column by header or cell types
    is_date_vals = any(isinstance(v, (date, datetime)) for v, _ in non_formula_vals) or (
        len(non_formula_vals) > 0
        and all(isinstance(v, str) and _DATE_STR_RE.match(v.strip()) for v, _ in non_formula_vals)
    )
    if _DATE_HEADER_RE.search(header) or is_date_vals:
        action = "date_shift" if mode == MaskMode.DILIGENCE else "keep"
        reason = "尽调模式日期统一偏移" if action == "date_shift" else "投研模式日期保留"
        return ExcelColumnPlan(
            sheet=sheet_name,
            col_idx=col_idx,
            col_letter=col_letter,
            header=header,
            action=action,
            reason=reason,
            sample_values=samples,
        )

    # Rate / ratio / code / metric keywords override scaling
    if _KEEP_HEADER_RE.search(header):
        # If it is a code/text column containing tickers or entity strings, allow text_mask in diligence if stringy
        has_strings = any(isinstance(v, str) and not _NUMERIC_STR_RE.match(v.strip()) for v, _ in non_formula_vals)
        if has_strings and mode == MaskMode.DILIGENCE and ("代码" in header or "编号" in header):
            return ExcelColumnPlan(
                sheet=sheet_name,
                col_idx=col_idx,
                col_letter=col_letter,
                header=header,
                action="text_mask",
                reason="尽调模式代码/编号文本脱敏",
                sample_values=samples,
            )
        return ExcelColumnPlan(
            sheet=sheet_name,
            col_idx=col_idx,
            col_letter=col_letter,
            header=header,
            action="keep",
            reason="利率/比例/指标/代码原样保留",
            sample_values=samples,
        )

    # Numeric money/amount columns -> scale
    has_numbers = any(_is_number(v) for v, _ in non_formula_vals)
    if _SCALE_HEADER_RE.search(header) and has_numbers:
        return ExcelColumnPlan(
            sheet=sheet_name,
            col_idx=col_idx,
            col_letter=col_letter,
            header=header,
            action="scale",
            reason="金额/规模同比例随机缩放",
            sample_values=samples,
        )

    # Pure string columns -> text_mask
    if any(isinstance(v, str) and v.strip() for v, _ in non_formula_vals):
        return ExcelColumnPlan(
            sheet=sheet_name,
            col_idx=col_idx,
            col_letter=col_letter,
            header=header,
            action="text_mask",
            reason="文本列执行实体脱敏",
            sample_values=samples,
        )

    return ExcelColumnPlan(
        sheet=sheet_name,
        col_idx=col_idx,
        col_letter=col_letter,
        header=header,
        action="keep",
        reason="默认原样保留",
        sample_values=samples,
    )


def _read_csv_rows(path: Path) -> tuple[list[list[str]], str]:
    raw = path.read_bytes()
    used_enc = "utf-8-sig"
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            used_enc = enc
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    return rows, used_enc


def _coerce_csv_value(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return raw
    if s.startswith("="):
        return raw
    if _NUMERIC_STR_RE.match(s):
        return float(s) if "." in s else int(s)
    return raw


def analyze_excel(
    engine: FinMaskEngine,
    path: str | Path,
    mode: MaskMode = MaskMode.RESEARCH,
    custom_terms: Iterable[str] | None = None,
    whitelist_terms: Iterable[str] | None = None,
    backend: str = "default",
) -> tuple[MaskPlan, list[dict[str, Any]]]:
    """Analyze an .xlsx or .csv file and produce entity + column plans + preview rows."""
    t0 = time.perf_counter()
    p = Path(path)
    ext = p.suffix.lower()

    texts_to_scan: list[str] = []
    column_plans: list[ExcelColumnPlan] = []
    previews: list[dict[str, Any]] = []

    if ext == ".csv":
        rows, _ = _read_csv_rows(p)
        if rows:
            headers = [str(h).strip() for h in rows[0]]
            data_rows = rows[1:]
            for c_idx, hdr in enumerate(headers, start=1):
                col_cells = [(_coerce_csv_value(r[c_idx - 1]) if c_idx - 1 < len(r) else None, None) for r in data_rows]
                column_plans.append(_classify_column("CSV", c_idx, hdr, col_cells, mode))
            for r in rows:
                for cell in r:
                    if isinstance(cell, str) and cell.strip() and not _is_formula(cell):
                        texts_to_scan.append(cell)
            previews.append({
                "sheet": "CSV",
                "headers": headers,
                "rows": rows[1:7],
            })
    else:
        wb = openpyxl.load_workbook(p, data_only=False)
        for ws in wb.worksheets:
            max_row = ws.max_row or 0
            max_col = ws.max_column or 0
            if max_row == 0 or max_col == 0:
                continue
            headers = [str(ws.cell(1, c).value or f"列{c}").strip() for c in range(1, max_col + 1)]
            for c in range(1, max_col + 1):
                col_cells = [
                    (ws.cell(r, c).value, ws.cell(r, c).number_format)
                    for r in range(2, max_row + 1)
                ]
                column_plans.append(_classify_column(ws.title, c, headers[c - 1], col_cells, mode))

            sheet_preview_rows: list[list[str]] = []
            for r in range(1, max_row + 1):
                row_vals: list[str] = []
                for c in range(1, max_col + 1):
                    v = ws.cell(r, c).value
                    if isinstance(v, str) and v.strip() and not _is_formula(v):
                        texts_to_scan.append(v)
                    row_vals.append("" if v is None else str(v))
                if 2 <= r <= 7:
                    sheet_preview_rows.append(row_vals)
            previews.append({
                "sheet": ws.title,
                "headers": headers,
                "rows": sheet_preview_rows,
            })

    _, groups, _ = engine.detect_in_texts(
        texts_to_scan,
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
        column_plans=column_plans,
        date_shift_enabled=(mode == MaskMode.DILIGENCE),
        duration_ms=elapsed_ms,
    )
    annotate_plan_entities(plan)
    plan.compliance_summary = assess_plan(plan, irreversible=False)
    return plan, previews


def mask_excel(
    engine: FinMaskEngine,
    path: str | Path,
    out_path: str | Path,
    plan: MaskPlan,
    session_id: str | None = None,
    irreversible: bool = False,
) -> tuple[VaultSession | None, AuditRecord, dict[str, Any]]:
    """Mask an .xlsx or .csv file using `plan` and return vault session, audit, and invariance proof."""
    t0 = time.perf_counter()
    p = Path(path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()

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
        k = _generate_scale_factor()
        delta_days = _generate_date_shift_days()
        rec_sid = f"ANON-{secrets.token_hex(4)}"
    else:
        sess = engine.vault.new_session(
            mode=plan.mode.value,
            placeholder_to_orig=ph_to_orig,
            orig_to_placeholder=orig_to_ph,
            session_id=session_id,
        )
        k = sess.scale_factor
        delta_days = sess.date_shift_days
        rec_sid = sess.session_id

    col_action_map: dict[tuple[str, int], str] = {
        (cp.sheet, cp.col_idx): cp.action for cp in plan.column_plans
    }

    scaled_cells: list[dict[str, Any]] = []
    shifted_dates: list[dict[str, Any]] = []
    ratio_proofs: list[dict[str, Any]] = []
    preview_after: list[dict[str, Any]] = []

    if ext == ".csv":
        rows, enc = _read_csv_rows(p)
        if rows:
            headers = rows[0]
            # Track before/after numeric vectors per scaled column
            col_before: dict[int, list[float]] = {}
            col_after: dict[int, list[float]] = {}
            new_rows: list[list[Any]] = []
            for r_idx, row in enumerate(rows, start=1):
                new_row: list[Any] = []
                for c_idx, raw_val in enumerate(row, start=1):
                    if r_idx == 1:
                        masked_hdr, _ = engine.replace_text_using_mapping(raw_val, orig_to_ph)
                        new_row.append(masked_hdr)
                        continue
                    action = col_action_map.get(("CSV", c_idx), "text_mask")
                    coerced = _coerce_csv_value(raw_val)
                    if _is_formula(raw_val):
                        new_row.append(raw_val)
                    elif action == "scale" and _is_number(coerced):
                        orig_num = float(coerced)
                        scaled_num = round(orig_num * k, 4)
                        col_before.setdefault(c_idx, []).append(orig_num)
                        col_after.setdefault(c_idx, []).append(scaled_num)
                        scaled_cells.append({"sheet": "CSV", "row": r_idx, "col": c_idx, "orig": orig_num})
                        new_row.append(scaled_num)
                    elif action == "date_shift" and isinstance(raw_val, str) and _DATE_STR_RE.match(raw_val.strip()):
                        shifted_s = shift_date_string(raw_val.strip(), delta_days)
                        shifted_dates.append({"sheet": "CSV", "row": r_idx, "col": c_idx, "orig": raw_val.strip()})
                        new_row.append(shifted_s)
                    elif action == "text_mask" and isinstance(raw_val, str):
                        masked_s, _ = engine.replace_text_using_mapping(raw_val, orig_to_ph)
                        new_row.append(masked_s)
                    else:
                        new_row.append(raw_val)
                new_rows.append(new_row)

            for c_idx, b_vals in col_before.items():
                a_vals = col_after[c_idx]
                b_sum = sum(b_vals)
                a_sum = sum(a_vals)
                max_err = 0.0
                if b_sum != 0 and a_sum != 0:
                    for bv, av in zip(b_vals, a_vals):
                        err = abs((bv / b_sum) - (av / a_sum))
                        if err > max_err:
                            max_err = err
                hdr_name = headers[c_idx - 1] if c_idx - 1 < len(headers) else f"列{c_idx}"
                ratio_proofs.append({
                    "sheet": "CSV",
                    "header": hdr_name,
                    "before_sum": round(b_sum, 4),
                    "after_sum": round(a_sum, 4),
                    "scale_factor": k,
                    "max_ratio_error": max_err,
                    "before_ratios": [round(bv / b_sum, 6) if b_sum else 0.0 for bv in b_vals[:5]],
                    "after_ratios": [round(av / a_sum, 6) if a_sum else 0.0 for av in a_vals[:5]],
                })

            with out.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerows(new_rows)
            preview_after.append({
                "sheet": "CSV",
                "headers": [str(x) for x in new_rows[0]],
                "rows": [[str(c) for c in r] for r in new_rows[1:7]],
            })
    else:
        wb = openpyxl.load_workbook(p, data_only=False)
        for ws in wb.worksheets:
            max_row = ws.max_row or 0
            max_col = ws.max_column or 0
            if max_row == 0 or max_col == 0:
                continue

            headers = [str(ws.cell(1, c).value or f"列{c}").strip() for c in range(1, max_col + 1)]
            col_before: dict[int, list[float]] = {}
            col_after: dict[int, list[float]] = {}

            for r in range(1, max_row + 1):
                for c in range(1, max_col + 1):
                    cell = ws.cell(r, c)
                    val = cell.value
                    if val is None or _is_formula(val):
                        continue
                    if r == 1:
                        if isinstance(val, str):
                            cell.value, _ = engine.replace_text_using_mapping(val, orig_to_ph)
                        continue

                    action = col_action_map.get((ws.title, c), "text_mask")
                    if action == "scale" and _is_number(val):
                        orig_num = float(val)
                        scaled_num = round(orig_num * k, 4)
                        col_before.setdefault(c, []).append(orig_num)
                        col_after.setdefault(c, []).append(scaled_num)
                        scaled_cells.append({
                            "sheet": ws.title,
                            "coord": cell.coordinate,
                            "row": r,
                            "col": c,
                            "orig": orig_num,
                        })
                        cell.value = scaled_num
                    elif action == "date_shift":
                        if isinstance(val, datetime):
                            shifted_dates.append({
                                "sheet": ws.title,
                                "coord": cell.coordinate,
                                "row": r,
                                "col": c,
                                "kind": "datetime",
                                "orig": val.isoformat(),
                            })
                            cell.value = val + timedelta(days=delta_days)
                        elif isinstance(val, date):
                            shifted_dates.append({
                                "sheet": ws.title,
                                "coord": cell.coordinate,
                                "row": r,
                                "col": c,
                                "kind": "date",
                                "orig": val.isoformat(),
                            })
                            cell.value = val + timedelta(days=delta_days)
                        elif isinstance(val, str) and _DATE_STR_RE.match(val.strip()):
                            shifted_dates.append({
                                "sheet": ws.title,
                                "coord": cell.coordinate,
                                "row": r,
                                "col": c,
                                "kind": "str",
                                "orig": val.strip(),
                            })
                            cell.value = shift_date_string(val.strip(), delta_days)
                    elif action == "text_mask" and isinstance(val, str):
                        cell.value, _ = engine.replace_text_using_mapping(val, orig_to_ph)

            for c_idx, b_vals in col_before.items():
                a_vals = col_after[c_idx]
                b_sum = sum(b_vals)
                a_sum = sum(a_vals)
                max_err = 0.0
                if b_sum != 0 and a_sum != 0:
                    for bv, av in zip(b_vals, a_vals):
                        err = abs((bv / b_sum) - (av / a_sum))
                        if err > max_err:
                            max_err = err
                ratio_proofs.append({
                    "sheet": ws.title,
                    "header": headers[c_idx - 1],
                    "before_sum": round(b_sum, 4),
                    "after_sum": round(a_sum, 4),
                    "scale_factor": k,
                    "max_ratio_error": max_err,
                    "before_ratios": [round(bv / b_sum, 6) if b_sum else 0.0 for bv in b_vals[:5]],
                    "after_ratios": [round(av / a_sum, 6) if a_sum else 0.0 for av in a_vals[:5]],
                })

            preview_rows = []
            for r in range(2, min(max_row, 7) + 1):
                preview_rows.append(["" if ws.cell(r, c).value is None else str(ws.cell(r, c).value) for c in range(1, max_col + 1)])
            preview_after.append({
                "sheet": ws.title,
                "headers": [str(ws.cell(1, c).value or f"列{c}") for c in range(1, max_col + 1)],
                "rows": preview_rows,
            })

        wb.save(out)

    if sess is not None:
        sess.excel_metadata["scaled_cells"] = scaled_cells
        sess.excel_metadata["shifted_dates"] = shifted_dates
        sess.excel_metadata["file_ext"] = ext
        engine.vault.save_session(sess)

    if shifted_dates:
        counts[EntityType.DATE.value] = len(shifted_dates)

    duration_ms = round((time.perf_counter() - t0) * 1000 + plan.duration_ms, 2)
    audit = AuditRecord(
        session_id=rec_sid,
        timestamp=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        mode=plan.mode.value,
        input_type="csv" if ext == ".csv" else "xlsx",
        entity_counts=counts,
        scaled_cells_count=len(scaled_cells),
        shifted_dates_count=len(shifted_dates),
        duration_ms=duration_ms,
        max_jrt0197_level=summary["max_jrt0197_level"],
        level_breakdown=summary["level_breakdown"],
        processing_nature=summary["processing_nature"],
        input_sha256=input_hash,
    )
    engine.vault.append_audit(audit)
    details = {
        "ratio_proofs": ratio_proofs,
        "preview_after": preview_after,
        "scale_factor": k if not use_irrev else None,
        "date_shift_days": delta_days if not use_irrev else None,
        "compliance_summary": summary,
    }
    return sess, audit, details


def restore_excel(
    engine: FinMaskEngine,
    masked_path: str | Path,
    out_path: str | Path,
    session_id: str,
) -> Path:
    """Restore scaled numbers, shifted dates, and masked strings in an .xlsx or .csv file."""
    sess = engine.vault.load_session(session_id)
    p = Path(masked_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()

    k = sess.scale_factor
    delta_days = sess.date_shift_days
    ph_to_orig = sess.placeholder_to_orig
    ph_pattern = (
        re.compile("|".join(re.escape(ph) for ph in sorted(ph_to_orig.keys(), key=len, reverse=True)))
        if ph_to_orig
        else None
    )

    scaled_index = {
        (item["sheet"], int(item["row"]), int(item["col"])): item
        for item in sess.excel_metadata.get("scaled_cells", [])
    }
    date_index = {
        (item["sheet"], int(item["row"]), int(item["col"])): item
        for item in sess.excel_metadata.get("shifted_dates", [])
    }

    if ext == ".csv":
        rows, _ = _read_csv_rows(p)
        restored_rows: list[list[Any]] = []
        for r_idx, row in enumerate(rows, start=1):
            new_row: list[Any] = []
            for c_idx, raw_val in enumerate(row, start=1):
                if _is_formula(raw_val):
                    new_row.append(raw_val)
                elif ("CSV", r_idx, c_idx) in scaled_index:
                    coerced = _coerce_csv_value(raw_val)
                    if _is_number(coerced) and k != 0:
                        # Recover exact value via division (and preserve precision)
                        restored = round(float(coerced) / k, 4)
                        if abs(restored - round(restored)) < 1e-3:
                            restored = int(round(restored))
                        new_row.append(restored)
                    else:
                        new_row.append(raw_val)
                elif ("CSV", r_idx, c_idx) in date_index:
                    item = date_index[("CSV", r_idx, c_idx)]
                    new_row.append(item.get("orig") or shift_date_string(raw_val, -delta_days))
                elif ph_pattern and isinstance(raw_val, str):
                    new_row.append(ph_pattern.sub(lambda m: ph_to_orig[m.group(0)], raw_val))
                else:
                    new_row.append(raw_val)
            restored_rows.append(new_row)
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerows(restored_rows)
        return out

    wb = openpyxl.load_workbook(p, data_only=False)
    for ws in wb.worksheets:
        max_row = ws.max_row or 0
        max_col = ws.max_column or 0
        for r in range(1, max_row + 1):
            for c in range(1, max_col + 1):
                cell = ws.cell(r, c)
                val = cell.value
                if val is None or _is_formula(val):
                    continue
                key = (ws.title, r, c)
                if key in scaled_index:
                    if _is_number(val) and k != 0:
                        orig_saved = scaled_index[key].get("orig")
                        calc = round(float(val) / k, 4)
                        # If cell still corresponds to the masked value, restore cleanly
                        if orig_saved is not None and abs(calc - float(orig_saved)) < 0.05:
                            cell.value = int(orig_saved) if float(orig_saved).is_integer() else float(orig_saved)
                        else:
                            cell.value = calc
                elif key in date_index:
                    item = date_index[key]
                    kind = item.get("kind")
                    if kind == "datetime" and isinstance(val, datetime):
                        cell.value = val - timedelta(days=delta_days)
                    elif kind == "date" and isinstance(val, date):
                        cell.value = val - timedelta(days=delta_days)
                    elif isinstance(val, str):
                        cell.value = shift_date_string(val, -delta_days)
                elif ph_pattern and isinstance(val, str):
                    cell.value = ph_pattern.sub(lambda m: ph_to_orig[m.group(0)], val)

    wb.save(out)
    return out
