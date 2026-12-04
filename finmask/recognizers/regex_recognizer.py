# -*- coding: utf-8 -*-
"""Checksum-validated regex recognizer for structured Chinese financial PII."""

from __future__ import annotations

import re

from finmask.models import Detection, EntityType, MaskMode
from finmask.recognizers.base import BaseRecognizer

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK_CHARS = "10X98765432"

_ID_CARD_RE = re.compile(r"(?<![0-9A-Za-z])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx])(?![0-9A-Za-z])")
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
_BANK_CARD_RE = re.compile(r"(?<!\d)(\d{16,19})(?!\d)")
_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._%+-])")
_CREDIT_CODE_RE = re.compile(r"(?<![0-9A-Za-z])([0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10})(?![0-9A-Za-z])")
_PRIVATE_IP_RE = re.compile(
    r"(?<!\d)("
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r")(?:\:\d{1,5})?(?!\d)"
)
_CONTRACT_NO_RE = re.compile(r"(?<![0-9A-Za-z-])((?:HT|XY|CTR|AGMT)-[0-9A-Za-z-]{4,})(?![0-9A-Za-z-])", re.IGNORECASE)
_SEC_ACCOUNT_RE = re.compile(
    r"(?:资金账号|证券账号|股东代码|客户号|托管账号|交易账户|银行账号|账户号)[：:\s]*([A-Za-z0-9-]{6,22})"
)
_TICKER_RE = re.compile(r"(?<![0-9A-Za-z])(\d{6}\.(?:SH|SZ|BJ|IB|OF))(?![0-9A-Za-z])")
_DATE_RE = re.compile(r"(?<!\d)(\d{4}[-/年](?:0?[1-9]|1[0-2])[-/月](?:0?[1-9]|[12]\d|3[01])日?)(?!\d)")


def is_valid_cn_id_card(code: str) -> bool:
    """Validate 18-digit Chinese resident ID card using ISO 7064 Mod 11-2."""
    if len(code) != 18 or not code[:17].isdigit():
        return False
    total = sum(int(ch) * w for ch, w in zip(code[:17], _ID_WEIGHTS))
    expected = _ID_CHECK_CHARS[total % 11]
    return code[17].upper() == expected


def is_valid_luhn(digits: str) -> bool:
    """Validate card number using Luhn checksum."""
    if not digits.isdigit() or not (16 <= len(digits) <= 19):
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class RegexRecognizer(BaseRecognizer):
    """High-precision regex + checksum recognizer."""

    name = "regex"

    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        results: list[Detection] = []
        id_spans: list[tuple[int, int]] = []

        for m in _ID_CARD_RE.finditer(text):
            val = m.group(1)
            if is_valid_cn_id_card(val):
                id_spans.append((m.start(1), m.end(1)))
                results.append(Detection(m.start(1), m.end(1), val, EntityType.ID_CARD, self.name, priority=90))

        for m in _CREDIT_CODE_RE.finditer(text):
            val = m.group(1)
            results.append(Detection(m.start(1), m.end(1), val, EntityType.CREDIT_CODE, self.name, priority=90))

        for m in _BANK_CARD_RE.finditer(text):
            s, e = m.start(1), m.end(1)
            if any(not (e <= is_ or s >= ie) for is_, ie in id_spans):
                continue
            val = m.group(1)
            if is_valid_luhn(val):
                results.append(Detection(s, e, val, EntityType.BANK_CARD, self.name, priority=89))

        for m in _PHONE_RE.finditer(text):
            val = m.group(1)
            results.append(Detection(m.start(1), m.end(1), val, EntityType.PHONE, self.name, priority=88))

        for m in _EMAIL_RE.finditer(text):
            val = m.group(1)
            results.append(Detection(m.start(1), m.end(1), val, EntityType.EMAIL, self.name, priority=88))

        for m in _PRIVATE_IP_RE.finditer(text):
            val = m.group(0)
            results.append(Detection(m.start(0), m.end(0), val, EntityType.INTERNAL_IP, self.name, priority=88))

        for m in _CONTRACT_NO_RE.finditer(text):
            val = m.group(1)
            results.append(Detection(m.start(1), m.end(1), val, EntityType.CONTRACT_NO, self.name, priority=87))

        for m in _SEC_ACCOUNT_RE.finditer(text):
            val = m.group(1)
            s, e = m.start(1), m.end(1)
            if any(not (e <= is_ or s >= ie) for is_, ie in id_spans):
                continue
            results.append(Detection(s, e, val, EntityType.SEC_ACCOUNT, self.name, priority=86))

        if mode == MaskMode.DILIGENCE:
            for m in _TICKER_RE.finditer(text):
                val = m.group(1)
                results.append(Detection(m.start(1), m.end(1), val, EntityType.BOND_OR_TICKER, self.name, priority=85))

            for m in _DATE_RE.finditer(text):
                val = m.group(1)
                results.append(Detection(m.start(1), m.end(1), val, EntityType.DATE, self.name, priority=80))

        return results
