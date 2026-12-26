# -*- coding: utf-8 -*-
"""Chinese financial data compliance classification and assessment (v0.2).

Aligned with:
- JR/T 0197—2020 《金融数据安全 数据安全分级指南》 (L1..L5)
- JR/T 0158—2018 《证券期货业数据分类分级指引》 (1级..4级)
- 金规〔2024〕24号 《银行保险机构数据安全管理办法》 (核心/重要/一般-敏感/其他一般)
- 《个人信息保护法》(PIPL 第4、28、51、73条)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from finmask.models import EntityType, MaskMode, MaskPlan

_LEVEL_RANK = {"L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5}


@dataclass(frozen=True)
class ComplianceTag:
    """Regulatory classification tag attached to an entity type."""

    jrt0197_level: str  # "L1".."L5"
    jrt0158_level: str  # "1级".."4级"
    nfra_category: str  # "公开数据" | "其他一般数据" | "一般-敏感数据" | "核心/重要数据"
    legal_basis: str
    handling_advice: str

    def to_dict(self) -> dict[str, str]:
        return {
            "jrt0197_level": self.jrt0197_level,
            "jrt0158_level": self.jrt0158_level,
            "nfra_category": self.nfra_category,
            "legal_basis": self.legal_basis,
            "handling_advice": self.handling_advice,
        }


def classify_entity(entity_type: EntityType, mode: MaskMode = MaskMode.RESEARCH) -> ComplianceTag:
    """Map a detected EntityType to JR/T 0197, JR/T 0158, and NFRA classification tiers."""
    if entity_type in (EntityType.ID_CARD, EntityType.BANK_CARD, EntityType.SEC_ACCOUNT):
        return ComplianceTag(
            jrt0197_level="L4",
            jrt0158_level="3-4级",
            nfra_category="一般-敏感数据",
            legal_basis="JR/T 0197-2020 4级 / PIPL第28条（敏感个人信息与金融账户核心标识）",
            handling_advice="强制脱敏或不可逆匿名化；若为可逆去标识化，建议仅送入本地模型或零留存(ZDR)企业接口。",
        )
    if entity_type in (
        EntityType.PHONE,
        EntityType.EMAIL,
        EntityType.PERSON,
        EntityType.CONTRACT_NO,
        EntityType.CREDIT_CODE,
        EntityType.INTERNAL_IP,
    ):
        return ComplianceTag(
            jrt0197_level="L3",
            jrt0158_level="2-3级",
            nfra_category="一般-敏感数据",
            legal_basis="JR/T 0197-2020 3级 / JR/T 0158-2018 2-3级（客户识别与内部网络信息）",
            handling_advice="执行假名化或不可逆泛化，禁止原样送入公有云网页版大模型。",
        )
    if entity_type in (EntityType.ORG, EntityType.PRODUCT, EntityType.CUSTOM, EntityType.DATE):
        return ComplianceTag(
            jrt0197_level="L2",
            jrt0158_level="2级",
            nfra_category="一般-敏感数据",
            legal_basis="JR/T 0197-2020 2-3级 / JR/T 0158-2018 2级（业务主体与产品关联数据）",
            handling_advice="机构全称与简称保持统一占位编号；涉未公开项目日期建议统一平移或匿名化。",
        )
    if entity_type == EntityType.BOND_OR_TICKER:
        if mode == MaskMode.DILIGENCE:
            return ComplianceTag(
                jrt0197_level="L2",
                jrt0158_level="2级",
                nfra_category="一般-敏感数据",
                legal_basis="JR/T 0197-2020 2级（尽调模式下防持仓/项目关联重识别）",
                handling_advice="尽调/保密模式下对证券代码执行假名化隔离。",
            )
        return ComplianceTag(
            jrt0197_level="L1",
            jrt0158_level="1级",
            nfra_category="公开数据",
            legal_basis="JR/T 0197-2020 1级 / JR/T 0158-2018 1级（公开证券市场代码）",
            handling_advice="投研模式下可保留，便于结合公开市场分析。",
        )
    return ComplianceTag(
        jrt0197_level="L2",
        jrt0158_level="2级",
        nfra_category="其他一般数据",
        legal_basis="JR/T 0197-2020 参考基线",
        handling_advice="按业务最小必要原则复核。",
    )


def annotate_plan_entities(plan: MaskPlan) -> None:
    """Populate JR/T 0197, JR/T 0158, and NFRA labels on every EntityGroup in `plan`."""
    for grp in plan.entities:
        tag = classify_entity(grp.entity_type, mode=plan.mode)
        grp.jrt0197_level = tag.jrt0197_level
        grp.jrt0158_level = tag.jrt0158_level
        grp.nfra_category = tag.nfra_category


def assess_plan(plan: MaskPlan, irreversible: bool = False) -> dict[str, Any]:
    """Compute document-level compliance summary and channel guidance."""
    level_breakdown: dict[str, int] = {}
    max_level = "L1"
    max_rank = 1

    for grp in plan.entities:
        if not grp.enabled:
            continue
        tag = classify_entity(grp.entity_type, mode=plan.mode)
        lvl = grp.jrt0197_level or tag.jrt0197_level
        level_breakdown[lvl] = level_breakdown.get(lvl, 0) + max(grp.count, 1)
        rank = _LEVEL_RANK.get(lvl, 1)
        if rank > max_rank:
            max_rank = rank
            max_level = lvl

    if irreversible:
        nature_code = "irreversible_anon"
        nature_label = "不可逆匿名化（PIPL 第4/73条：不保存映射表）"
        channel_rec = "已剥离可逆映射与 Vault 落盘；仍须经人工 3 秒复核排除马赛克重识别风险后使用。"
    else:
        nature_code = "reversible_deid"
        nature_label = "可逆去标识化（PIPL 第51/73条：仍属受控个人信息，需配合加密Vault与人工复核）"
        if max_rank >= 4:
            channel_rec = "检测到 L4 高敏字段：若采用可逆去标识化，建议仅送入本地模型或签署 ZDR（零数据留存）协议的企业专属 API；若须使用公有模型，建议切换为「不可逆匿名化」并人工复核。"
        elif max_rank == 3:
            channel_rec = "检测到 L3 敏感字段：须经 3 秒人工复核确认后，方可送入受控/不参与训练的 AI 通道。"
        elif max_rank == 2:
            channel_rec = "检测到 L2 内部关联信息：建议按最小必要原则复核并留意简称及准标识符。"
        else:
            channel_rec = "仅含 L1 公开数据，未发现敏感实体。"

    return {
        "max_jrt0197_level": max_level,
        "level_breakdown": level_breakdown,
        "processing_nature": nature_code,
        "processing_nature_label": nature_label,
        "channel_recommendation": channel_rec,
        "standards": [
            "JR/T 0197—2020",
            "JR/T 0158—2018",
            "金规〔2024〕24号",
            "PIPL 第4/28/51/73条",
        ],
    }


def irreversible_tag_for(entity_type: EntityType, level: str) -> str:
    """Return a non-reversible generalized placeholder tag (no lookup vault stored)."""
    label_map = {
        EntityType.ID_CARD: "身份证",
        EntityType.BANK_CARD: "银行卡",
        EntityType.SEC_ACCOUNT: "交易账户",
        EntityType.PHONE: "手机号",
        EntityType.EMAIL: "邮箱",
        EntityType.CREDIT_CODE: "信用代码",
        EntityType.INTERNAL_IP: "内网IP",
        EntityType.CONTRACT_NO: "合同号",
        EntityType.ORG: "机构",
        EntityType.PRODUCT: "产品",
        EntityType.PERSON: "人员",
        EntityType.BOND_OR_TICKER: "证券代码",
        EntityType.DATE: "日期",
        EntityType.CUSTOM: "敏感项",
    }
    cn = label_map.get(entity_type, "敏感项")
    return f"[已匿名_{level}_{cn}]"
