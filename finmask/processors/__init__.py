# -*- coding: utf-8 -*-
"""Document processors for Excel/CSV and Word."""

from finmask.processors.excel_processor import analyze_excel, mask_excel, restore_excel
from finmask.processors.word_processor import analyze_docx, mask_docx, restore_docx

__all__ = [
    "analyze_excel",
    "mask_excel",
    "restore_excel",
    "analyze_docx",
    "mask_docx",
    "restore_docx",
]
