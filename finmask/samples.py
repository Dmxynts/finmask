# -*- coding: utf-8 -*-
"""100% fictional Chinese financial demo datasets (text, .xlsx, .docx) for testing and demos."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from docx import Document


def make_fictional_id_card(body17: str = "11010519900315001") -> str:
    """Build a synthetically valid 18-digit Chinese ID card for testing."""
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    chars = "10X98765432"
    total = sum(int(c) * w for c, w in zip(body17, weights))
    return body17 + chars[total % 11]


def make_fictional_bank_card(prefix15: str = "622202000000123") -> str:
    """Build a synthetically valid 16-digit Luhn bank card for testing."""
    digits = [int(c) for c in prefix15]
    # Append 0 as placeholder check digit, compute Luhn
    rev = digits[::-1]
    total = 0
    for idx, d in enumerate(rev):
        # Position 1, 3, 5... from right (excluding final check digit) gets doubled
        if idx % 2 == 0:
            v = d * 2
            total += v - 9 if v > 9 else v
        else:
            total += d
    check = (10 - (total % 10)) % 10
    return prefix15 + str(check)


FICTIONAL_ID_1 = make_fictional_id_card("31010419880520003")
FICTIONAL_ID_2 = make_fictional_id_card("44030519921108005")
FICTIONAL_CARD_1 = make_fictional_bank_card("622202000008801")
FICTIONAL_CARD_2 = make_fictional_bank_card("622588000009902")

DEMO_TEXT: str = f"""【虚构示例 · 固收资管投决会纪要与尽调备忘】
会议日期：2026-11-28
产品名称：星澜稳盈1号集合资产管理计划（内部交易账户：ZX88201944）
管理人：晨曦证券股份有限公司（简称：晨曦证券），项目负责人：陈志远，联系电话 13800138001，邮箱 chen.zy@chenxisec-demo.cn。
托管人：海川商业银行股份有限公司深圳分行（简称：海川银行），客户经理：林书瑶（手机 13900139002）。

一、拟投资标的情况（虚构）
1. 发行人：星河城市建设投资集团有限公司（下称“星河城投”，统一社会信用代码 91320100MA1X88990K），法定代表人：周明轩（身份证号 {FICTIONAL_ID_1}），收款银行账号 {FICTIONAL_CARD_1}。
2. 关联交易：拟与云帆资产管理有限公司签署协议 HT-2026-XF09，涉及债券 113050.SH。风控经理苏婉晴提示，应结合中债估值、票面利率 4.25%、久期 3.18 年及当前 LPR 与 SHIBOR 走势综合评估，并参考沪深300指数波动与证监会、上交所最新自律规则。
3. 内网估值节点：10.24.18.66:8080，备份复核人：赵启明（身份证号 {FICTIONAL_ID_2}，账户 {FICTIONAL_CARD_2}）。
"""


def generate_demo_excel(out_path: str | Path) -> Path:
    """Generate a 100% fictional 2-sheet asset management Excel workbook with formulas."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()

    # Sheet 1: 持仓明细
    ws1 = wb.active
    ws1.title = "持仓明细"
    headers1 = [
        "序号",
        "资管产品",
        "交易对手",
        "证券代码",
        "持仓金额(万元)",
        "持仓占比",
        "票面利率",
        "修正久期",
        "到期日",
        "托管账号",
    ]
    ws1.append(headers1)

    rows1 = [
        [1, "星澜稳盈1号集合资产管理计划", "星河城市建设投资集团有限公司", "113050.SH", 3200.00, "=E2/$E$7", 0.0425, 3.18, date(2028, 6, 15), "TG99018821"],
        [2, "星澜稳盈1号集合资产管理计划", "星河城投", "127088.SZ", 1800.00, "=E3/$E$7", 0.0380, 2.45, date(2027, 11, 20), "TG99018821"],
        [3, "晨曦添利2号单一资产管理计划", "云帆资产管理有限公司", "240112.IB", 2500.00, "=E4/$E$7", 0.0310, 4.12, date(2029, 3, 10), "TG99018822"],
        [4, "晨曦添利2号单一资产管理计划", "海川商业银行股份有限公司深圳分行", "118015.SH", 1500.00, "=E5/$E$7", 0.0295, 1.85, date(2027, 5, 8), "TG99018823"],
        [5, "星澜稳盈1号集合资产管理计划", "远景新能源科技有限公司", "123199.SZ", 1000.00, "=E6/$E$7", 0.0460, 2.90, date(2028, 9, 1), "TG99018821"],
    ]
    for r in rows1:
        ws1.append(r)
    ws1.append(["合计", "", "", "", "=SUM(E2:E6)", "=SUM(F2:F6)", "", "", "", ""])

    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for c in range(1, len(headers1) + 1):
        cell = ws1.cell(1, c)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r in range(2, 8):
        ws1.cell(r, 5).number_format = "#,##0.00"
        ws1.cell(r, 6).number_format = "0.00%"
        if r <= 6:
            ws1.cell(r, 7).number_format = "0.00%"
            ws1.cell(r, 9).number_format = "yyyy-mm-dd"

    # Sheet 2: 对手方与客户汇总 (tests cross-sheet shared entity/alias mapping)
    ws2 = wb.create_sheet("对手方与客户汇总")
    headers2 = ["客户名称", "简称", "联系人", "手机号", "授信额度(万元)", "已用余额(万元)", "协议编号"]
    ws2.append(headers2)
    rows2 = [
        ["星河城市建设投资集团有限公司", "星河城投", "陈志远", "13800138001", 8000.00, 5000.00, "HT-2026-XF09"],
        ["云帆资产管理有限公司", "云帆资管", "林书瑶", "13900139002", 5000.00, 2500.00, "HT-2026-YF12"],
        ["海川商业银行股份有限公司深圳分行", "海川银行", "苏婉晴", "13700137003", 12000.00, 1500.00, "AGMT-2026-HC03"],
        ["远景新能源科技有限公司", "远景科技", "赵启明", "13600136004", 3000.00, 1000.00, "CTR-2026-YJ07"],
    ]
    for r in rows2:
        ws2.append(r)
    for c in range(1, len(headers2) + 1):
        cell = ws2.cell(1, c)
        cell.fill = header_fill
        cell.font = header_font
    for r in range(2, 6):
        ws2.cell(r, 5).number_format = "#,##0.00"
        ws2.cell(r, 6).number_format = "#,##0.00"

    wb.save(out)
    return out


def generate_demo_docx(out_path: str | Path) -> Path:
    """Generate a 100% fictional .docx memo with header, footer, table, and cross-run styled text."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    section = doc.sections[0]
    hdr_p = section.header.paragraphs[0]
    hdr_p.text = "机密备忘录 | 晨曦证券股份有限公司 · 星澜稳盈1号集合资产管理计划"
    ftr_p = section.footer.paragraphs[0]
    ftr_p.text = "内部流转 · 联系人：陈志远 (13800138001) | 协议编号 HT-2026-XF09"

    doc.add_heading("虚构项目投决会纪要与尽调备忘", level=1)
    p1 = doc.add_paragraph()
    p1.add_run("一、项目概况：管理人 ")
    r_org = p1.add_run("晨曦证券股份有限公司")
    r_org.bold = True
    p1.add_run("（简称：晨曦证券）拟通过产品 ")
    p1.add_run("星澜稳盈1号集合资产管理计划")
    p1.add_run(" 认购 ")
    p1.add_run("星河城市建设投资集团有限公司")
    p1.add_run(" 发行的债券 113050.SH。日期：2026-11-28。")

    p2 = doc.add_paragraph(
        f"二、核心要素：星河城投统一社会信用代码为 91320100MA1X88990K，法定代表人：周明轩"
        f"（身份证号 {FICTIONAL_ID_1}），收款银行账号 {FICTIONAL_CARD_1}。"
        f"托管人为海川商业银行股份有限公司深圳分行（海川银行），项目负责人：陈志远，客户经理：林书瑶（13900139002）。"
        f"参照中债估值、LPR 及沪深300市场表现，并遵守证监会与上交所相关规定。"
    )

    table = doc.add_table(rows=3, cols=4)
    table.style = "Table Grid"
    headers = ["主体角色", "机构/人员名称", "标识/账号", "备注"]
    for idx, h in enumerate(headers):
        table.rows[0].cells[idx].text = h
    row_data = [
        ["发行人", "星河城市建设投资集团有限公司", "91320100MA1X88990K", "星河城投主承"],
        ["托管人", "海川商业银行股份有限公司深圳分行", "TG99018821", "联系苏婉晴 13700137003"],
    ]
    for r_i, row_vals in enumerate(row_data, start=1):
        for c_i, val in enumerate(row_vals):
            table.rows[r_i].cells[c_i].text = val

    doc.save(str(out))
    return out


def generate_all_samples(samples_dir: str | Path = "samples") -> dict[str, Path]:
    base = Path(samples_dir)
    base.mkdir(parents=True, exist_ok=True)
    xlsx_path = generate_demo_excel(base / "虚构_固收资管持仓台账.xlsx")
    docx_path = generate_demo_docx(base / "虚构_投决会纪要与尽调备忘.docx")
    txt_path = base / "虚构_投决会纪要文本.txt"
    txt_path.write_text(DEMO_TEXT, encoding="utf-8")
    return {"xlsx": xlsx_path, "docx": docx_path, "txt": txt_path}
