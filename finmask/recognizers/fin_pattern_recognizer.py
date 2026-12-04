# -*- coding: utf-8 -*-
"""Financial Chinese organization, product, and contextual person patterns."""

from __future__ import annotations

import re

from finmask.models import Detection, EntityType, MaskMode
from finmask.recognizers.base import BaseRecognizer
from finmask.whitelist import COMMON_SURNAMES, NON_PERSON_FRAGMENTS, PUBLIC_WHITELIST

_PRODUCT_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9]{2,20}"
    r"(?:集合资产管理计划|单一资产管理计划|专项资产管理计划|资产支持专项计划"
    r"|私募证券投资基金|私募股权投资基金|集合资金信托计划|单一资金信托计划"
    r"|定向资管计划|债券型基金|混合型基金)"
    r"(?:\d+号|[A-Za-z0-9]+期)?)"
)

_ORG_SUFFIXES = (
    r"银行(?:股份有限公司|有限责任公司|有限公司)?[\u4e00-\u9fa5]{1,8}(?:分行|支行)"
    r"|证券(?:股份有限公司|有限责任公司|有限公司)?[\u4e00-\u9fa5]{1,10}(?:资管分公司|分公司|营业部)"
    r"|城市建设投资(?:控股)?(?:集团)?(?:股份有限公司|有限责任公司|有限公司)"
    r"|投资控股集团有限公司|投资集团有限公司|控股集团有限公司|集团有限公司"
    r"|证券股份有限公司|基金管理有限公司|银行股份有限公司"
    r"|信托有限责任公司|信托有限公司|资产管理有限公司|资管分公司"
    r"|股份有限公司|有限责任公司|有限公司"
    r"|城投集团"
    r"|律师事务所|会计师事务所(?:（特殊普通合伙）|\(特殊普通合伙\))?"
)

_ORG_RE = re.compile(
    rf"([\u4e00-\u9fa5A-Za-z0-9（）()]{{2,28}}(?:{_ORG_SUFFIXES}))"
)

_LEADING_TRIM_WORDS = (
    "关于", "委托", "托管于", "拟向", "拟与", "交易对手", "发行人", "管理人", "托管人",
    "承销商", "担保人", "客户", "甲方", "乙方", "丙方", "丁方", "在", "于", "为",
    "系", "是", "及", "和", "与", "向", "由", "被", "对", "将", "拟", "经", "的",
    "持仓", "认购", "兑付", "签署", "包括", "涉及", "针对", "来自", "所属", "以及",
)

_PERSON_ROLE_RE = re.compile(
    r"(?:法定代表人|项目负责人|投资经理|风控经理|经办人|联系人|客户经理|签署人|实际控制人|董事长|总经理|审批人|复核人|甲方代表|乙方代表)"
    r"[：:\s]*([\u4e00-\u9fa5]{2,4})"
)

_PERSON_TRAILING_STOP = frozenset("提示表示称说指建议认为签署确认核验负责联系电手邮及和与的于在为系是对向由将拟并等")


def _trim_org_prefix(text: str, start: int, end: int) -> tuple[int, int, str]:
    """Strip common Chinese prepositions, verbs, and role prefixes from matched org spans."""
    s = start
    chunk = text[s:end]

    # Trim punctuation / whitespace if captured by parentheses rule
    while chunk and chunk[0] in "（()）:：,，、;； ":
        s += 1
        chunk = text[s:end]

    # Iteratively strip leading role words/particles, longest first
    sorted_prefixes = sorted(_LEADING_TRIM_WORDS, key=len, reverse=True)
    changed = True
    while changed and len(chunk) > 4:
        changed = False
        # Also trim colon/space prefix inside chunk e.g. "甲方：星河..."
        for sep in ("：", ":", "、"):
            if sep in chunk[:8]:
                idx = chunk.index(sep) + 1
                s += idx
                chunk = text[s:end]
                changed = True
                break
        if changed:
            continue
        for pref in sorted_prefixes:
            if chunk.startswith(pref) and len(chunk) - len(pref) >= 4:
                s += len(pref)
                chunk = text[s:end]
                changed = True
                break

    return s, end, chunk


def _looks_like_person(name: str) -> bool:
    if not (2 <= len(name) <= 4):
        return False
    if name in PUBLIC_WHITELIST:
        return False
    if any(frag in name for frag in NON_PERSON_FRAGMENTS):
        return False
    return (name[0] in COMMON_SURNAMES) or (len(name) >= 3 and name[:2] in COMMON_SURNAMES)


class FinancialPatternRecognizer(BaseRecognizer):
    """Pattern-based recognizer tuned for Chinese financial products, orgs, and roles."""

    name = "fin_pattern"

    def detect(self, text: str, mode: MaskMode) -> list[Detection]:
        results: list[Detection] = []

        for m in _PRODUCT_RE.finditer(text):
            s, e, val = _trim_org_prefix(text, m.start(1), m.end(1))
            if len(val) >= 4 and val not in PUBLIC_WHITELIST:
                results.append(Detection(s, e, val, EntityType.PRODUCT, self.name, priority=80))

        for m in _ORG_RE.finditer(text):
            s, e, val = _trim_org_prefix(text, m.start(1), m.end(1))
            if len(val) >= 4 and val not in PUBLIC_WHITELIST:
                results.append(Detection(s, e, val, EntityType.ORG, self.name, priority=75))

        for m in _PERSON_ROLE_RE.finditer(text):
            val = m.group(1)
            start_idx = m.start(1)
            # If 4-char match is not a compound-surname name and ends with a verb/particle, trim trailing char
            if len(val) == 4 and val[:2] not in COMMON_SURNAMES and val[-1] in _PERSON_TRAILING_STOP:
                val = val[:3]
            elif len(val) == 3 and val[-1] in _PERSON_TRAILING_STOP:
                val = val[:2]
            if _looks_like_person(val):
                results.append(Detection(start_idx, start_idx + len(val), val, EntityType.PERSON, self.name, priority=70))

        return results
