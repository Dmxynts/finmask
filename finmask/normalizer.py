# -*- coding: utf-8 -*-
"""Entity overlap resolution, full-to-short alias discovery, and grouping."""

from __future__ import annotations

import re

from finmask.models import Detection, EntityGroup, EntityType
from finmask.whitelist import PUBLIC_WHITELIST

_TYPE_PREFIX = {
    EntityType.ID_CARD: "ID",
    EntityType.PHONE: "PHONE",
    EntityType.BANK_CARD: "CARD",
    EntityType.EMAIL: "EMAIL",
    EntityType.CREDIT_CODE: "USCC",
    EntityType.SEC_ACCOUNT: "ACCT",
    EntityType.INTERNAL_IP: "IP",
    EntityType.CONTRACT_NO: "CTR",
    EntityType.ORG: "ORG",
    EntityType.PRODUCT: "PROD",
    EntityType.PERSON: "PER",
    EntityType.BOND_OR_TICKER: "TICKER",
    EntityType.DATE: "DATE",
    EntityType.CUSTOM: "CUSTOM",
}

_ORG_STRIP_PATTERNS = (
    "（特殊普通合伙）",
    "(特殊普通合伙)",
    "股份有限公司",
    "有限责任公司",
    "有限公司",
    "投资控股集团有限公司",
    "投资集团有限公司",
    "控股集团有限公司",
    "集团有限公司",
    "资产管理有限公司",
    "基金管理有限公司",
    "证券股份有限公司",
    "银行股份有限公司",
    "信托有限责任公司",
    "信托有限公司",
    "律师事务所",
    "会计师事务所",
    "资管分公司",
)

_CITY_PREFIXES = (
    "北京", "上海", "深圳", "广州", "杭州", "南京", "成都", "重庆", "武汉",
    "苏州", "天津", "西安", "长沙", "郑州", "青岛", "宁波", "厦门", "珠海",
    "中国", "香港", "前海",
)


def resolve_overlaps(detections: list[Detection]) -> list[Detection]:
    """Keep non-overlapping detections; higher priority wins, then longer span."""
    if not detections:
        return []
    ordered = sorted(
        detections,
        key=lambda d: (-d.priority, -(d.end - d.start), d.start),
    )
    accepted: list[Detection] = []
    for det in ordered:
        if det.start >= det.end or not det.text:
            continue
        overlaps = any(not (det.end <= a.start or det.start >= a.end) for a in accepted)
        if not overlaps:
            accepted.append(det)
    accepted.sort(key=lambda d: d.start)
    return accepted


def derive_short_candidates(full_name: str, entity_type: EntityType) -> list[str]:
    """Derive plausible Chinese financial short-name candidates from a full org/product name."""
    candidates: list[str] = []
    if entity_type == EntityType.ORG:
        # Handle special urban-investment / bank-branch patterns BEFORE stripping suffixes
        for pat, rep in (
            ("城市建设投资控股集团有限公司", "城投"),
            ("城市建设投资集团有限公司", "城投"),
            ("城市建设投资有限公司", "城投"),
            ("城乡建设投资集团有限公司", "城投"),
            ("建设投资集团有限公司", "建投"),
        ):
            if pat in full_name:
                short = full_name.replace(pat, rep)
                if len(short) >= 2:
                    candidates.append(short)

        # Handle "XX商业银行股份有限公司深圳分行" -> "XX银行"
        m_bank = re.match(r"^([\u4e00-\u9fa5]{2,6}?)(?:商业)?银行", full_name)
        if m_bank:
            candidates.append(m_bank.group(1) + "银行")

        stem = full_name
        for suf in sorted(_ORG_STRIP_PATTERNS, key=len, reverse=True):
            if stem.endswith(suf) and len(stem) - len(suf) >= 2:
                stem = stem[: -len(suf)]
                break
        if stem != full_name and len(stem) >= 2:
            candidates.append(stem)

        # Common compression on stripped stem
        for pat, rep in (("城市建设投资", "城投"), ("城乡建设投资", "城投"), ("建设投资", "建投")):
            if pat in stem:
                short = stem.replace(pat, rep)
                if len(short) >= 2:
                    candidates.append(short)

        # Without city prefix if still >= 3 chars
        for c in list(candidates):
            for city in _CITY_PREFIXES:
                if c.startswith(city) and len(c) - len(city) >= 3:
                    candidates.append(c[len(city):])

        # Also handle "XX证券资管分公司" -> "XX证券"
        if full_name.endswith("资管分公司") and len(full_name) > 5:
            base = full_name[:-5]
            if len(base) >= 2:
                candidates.append(base)
        m = re.match(r"^([\u4e00-\u9fa5]{2,6}(?:证券|银行|基金|信托))", full_name)
        if m:
            candidates.append(m.group(1))
        # "云帆资产管理有限公司" -> "云帆资管"
        m_am = re.match(r"^([\u4e00-\u9fa5]{2,6})资产管理", full_name)
        if m_am:
            candidates.append(m_am.group(1) + "资管")

    elif entity_type == EntityType.PRODUCT:
        for suf in (
            "集合资产管理计划",
            "单一资产管理计划",
            "专项资产管理计划",
            "资产支持专项计划",
            "私募证券投资基金",
            "私募股权投资基金",
            "集合资金信托计划",
            "单一资金信托计划",
            "定向资管计划",
        ):
            if suf in full_name:
                idx = full_name.index(suf)
                prefix = full_name[:idx]
                tail = full_name[idx + len(suf):]
                if len(prefix) >= 2:
                    candidates.append(prefix + tail)
                    if tail:
                        candidates.append(prefix)

    cleaned: list[str] = []
    seen = {full_name}
    for cand in candidates:
        cand = cand.strip()
        if len(cand) >= 2 and cand not in seen and cand not in PUBLIC_WHITELIST:
            seen.add(cand)
            cleaned.append(cand)
    cleaned.sort(key=len, reverse=True)
    return cleaned


def expand_aliases_in_texts(
    texts: list[str],
    initial_detections_per_text: list[list[Detection]],
) -> list[list[Detection]]:
    """Discover short-form occurrences across all texts/sheets using full entities found anywhere."""
    # Collect full ORG / PRODUCT texts across all texts
    full_entities: list[tuple[str, EntityType]] = []
    seen_full: set[tuple[str, EntityType]] = set()
    for dets in initial_detections_per_text:
        for d in dets:
            if d.entity_type in (EntityType.ORG, EntityType.PRODUCT):
                key = (d.text, d.entity_type)
                if key not in seen_full:
                    seen_full.add(key)
                    full_entities.append(key)

    # Map candidate short form -> canonical full name (prefer longest canonical match)
    alias_to_canonical: dict[str, tuple[str, EntityType]] = {}
    for full_name, et in sorted(full_entities, key=lambda x: -len(x[0])):
        for cand in derive_short_candidates(full_name, et):
            if cand not in alias_to_canonical and (cand, et) not in seen_full:
                alias_to_canonical[cand] = (full_name, et)

    if not alias_to_canonical:
        return [resolve_overlaps(dets) for dets in initial_detections_per_text]

    sorted_aliases = sorted(alias_to_canonical.keys(), key=len, reverse=True)
    updated_all: list[list[Detection]] = []
    for text, dets in zip(texts, initial_detections_per_text):
        resolved = resolve_overlaps(dets)
        # Re-tag existing detections if a jieba `nt` or `ORG` matches an alias
        for d in resolved:
            if d.text in alias_to_canonical and d.entity_type in (EntityType.ORG, EntityType.PRODUCT):
                d.canonical_hint = alias_to_canonical[d.text][0]

        for alias in sorted_aliases:
            canon_name, et = alias_to_canonical[alias]
            start_pos = 0
            while True:
                idx = text.find(alias, start_pos)
                if idx == -1:
                    break
                end_idx = idx + len(alias)
                start_pos = end_idx
                overlaps = any(not (end_idx <= r.start or idx >= r.end) for r in resolved)
                if not overlaps:
                    det = Detection(
                        start=idx,
                        end=end_idx,
                        text=alias,
                        entity_type=et,
                        source="alias_linker",
                        priority=72,
                        canonical_hint=canon_name,
                    )
                    resolved.append(det)
        updated_all.append(resolve_overlaps(resolved))

    return updated_all


def build_entity_groups(detections_per_text: list[list[Detection]]) -> list[EntityGroup]:
    """Group detections into EntityGroups with deterministic lossless placeholders."""
    # Group key: (entity_type, canonical_text)
    groups_map: dict[tuple[EntityType, str], EntityGroup] = {}
    type_counters: dict[EntityType, int] = {}

    # First pass: ensure canonical full forms are created before aliases
    all_dets: list[Detection] = []
    for dets in detections_per_text:
        all_dets.extend(dets)

    # Order: detections without canonical_hint first (longer first), then aliases
    ordered = sorted(
        all_dets,
        key=lambda d: (0 if d.canonical_hint is None else 1, -len(d.text), d.start),
    )

    for det in ordered:
        if det.entity_type == EntityType.DATE:
            # Dates are handled via date-shifting rather than entity placeholder groups
            continue
        canonical = det.canonical_hint or det.text
        key = (det.entity_type, canonical)
        if key not in groups_map:
            idx = type_counters.get(det.entity_type, 0) + 1
            type_counters[det.entity_type] = idx
            prefix = _TYPE_PREFIX.get(det.entity_type, "ENT")
            placeholder = f"[{prefix}_{idx:02d}]"
            groups_map[key] = EntityGroup(
                group_id=f"{prefix}_{idx:02d}",
                canonical=canonical,
                entity_type=det.entity_type,
                placeholder=placeholder,
            )

        grp = groups_map[key]
        grp.count += 1
        if det.source not in grp.sources:
            grp.sources.append(det.source)

        if det.text != canonical:
            if det.text not in grp.aliases:
                grp.aliases.append(det.text)
                alias_num = len(grp.aliases)
                base = grp.placeholder[:-1]  # strip trailing ]
                grp.alias_placeholders[det.text] = f"{base}_简称{alias_num}]"

    return list(groups_map.values())
