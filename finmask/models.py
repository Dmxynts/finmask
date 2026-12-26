# -*- coding: utf-8 -*-
"""Data models for finmask."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class MaskMode(str, Enum):
    """Preset masking modes tailored to financial workflows."""

    RESEARCH = "research"  # 资管/投研模式
    DILIGENCE = "diligence"  # 尽调/保密模式


class EntityType(str, Enum):
    """Supported entity types for detection and masking."""

    ID_CARD = "ID_CARD"
    PHONE = "PHONE"
    BANK_CARD = "BANK_CARD"
    EMAIL = "EMAIL"
    CREDIT_CODE = "CREDIT_CODE"
    SEC_ACCOUNT = "SEC_ACCOUNT"
    INTERNAL_IP = "INTERNAL_IP"
    CONTRACT_NO = "CONTRACT_NO"
    ORG = "ORG"
    PRODUCT = "PRODUCT"
    PERSON = "PERSON"
    BOND_OR_TICKER = "BOND_OR_TICKER"
    DATE = "DATE"
    CUSTOM = "CUSTOM"


@dataclass
class Detection:
    """Single detected span in a text string."""

    start: int
    end: int
    text: str
    entity_type: EntityType
    source: str
    priority: int
    canonical_hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "end": self.end,
            "text": self.text,
            "entity_type": self.entity_type.value,
            "source": self.source,
            "priority": self.priority,
            "canonical_hint": self.canonical_hint,
        }


@dataclass
class EntityGroup:
    """Normalized entity group combining full names and aliases."""

    group_id: str
    canonical: str
    entity_type: EntityType
    placeholder: str
    aliases: list[str] = field(default_factory=list)
    alias_placeholders: dict[str, str] = field(default_factory=dict)
    count: int = 0
    enabled: bool = True
    sources: list[str] = field(default_factory=list)
    jrt0197_level: str = ""
    jrt0158_level: str = ""
    nfra_category: str = ""

    def all_forms(self) -> list[str]:
        forms = [self.canonical]
        for a in self.aliases:
            if a not in forms:
                forms.append(a)
        return forms

    def placeholder_for(self, form: str) -> str:
        if form == self.canonical:
            return self.placeholder
        return self.alias_placeholders.get(form, self.placeholder)

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "canonical": self.canonical,
            "entity_type": self.entity_type.value,
            "placeholder": self.placeholder,
            "aliases": list(self.aliases),
            "alias_placeholders": dict(self.alias_placeholders),
            "count": self.count,
            "enabled": self.enabled,
            "sources": list(self.sources),
            "jrt0197_level": self.jrt0197_level,
            "jrt0158_level": self.jrt0158_level,
            "nfra_category": self.nfra_category,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EntityGroup":
        return cls(
            group_id=data["group_id"],
            canonical=data["canonical"],
            entity_type=EntityType(data["entity_type"]),
            placeholder=data["placeholder"],
            aliases=list(data.get("aliases", [])),
            alias_placeholders=dict(data.get("alias_placeholders", {})),
            count=int(data.get("count", 0)),
            enabled=bool(data.get("enabled", True)),
            sources=list(data.get("sources", [])),
            jrt0197_level=str(data.get("jrt0197_level", "")),
            jrt0158_level=str(data.get("jrt0158_level", "")),
            nfra_category=str(data.get("nfra_category", "")),
        )


@dataclass
class ExcelColumnPlan:
    """Masking action plan for a single Excel/CSV column."""

    sheet: str
    col_idx: int
    col_letter: str
    header: str
    action: str  # "scale" | "keep" | "text_mask" | "date_shift"
    reason: str
    sample_values: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet": self.sheet,
            "col_idx": self.col_idx,
            "col_letter": self.col_letter,
            "header": self.header,
            "action": self.action,
            "reason": self.reason,
            "sample_values": list(self.sample_values),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExcelColumnPlan":
        return cls(
            sheet=data["sheet"],
            col_idx=int(data["col_idx"]),
            col_letter=data["col_letter"],
            header=data["header"],
            action=data["action"],
            reason=data.get("reason", ""),
            sample_values=list(data.get("sample_values", [])),
        )


@dataclass
class MaskPlan:
    """Complete analysis and review plan before masking is applied."""

    mode: MaskMode
    entities: list[EntityGroup] = field(default_factory=list)
    detections: list[Detection] = field(default_factory=list)
    column_plans: list[ExcelColumnPlan] = field(default_factory=list)
    date_shift_enabled: bool = False
    irreversible: bool = False
    compliance_summary: dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "entities": [e.to_dict() for e in self.entities],
            "detections": [d.to_dict() for d in self.detections],
            "column_plans": [c.to_dict() for c in self.column_plans],
            "date_shift_enabled": self.date_shift_enabled,
            "irreversible": self.irreversible,
            "compliance_summary": dict(self.compliance_summary),
            "duration_ms": self.duration_ms,
        }


@dataclass
class AuditRecord:
    """Zero-plaintext audit log entry."""

    session_id: str
    timestamp: str
    mode: str
    input_type: str
    entity_counts: dict[str, int]
    scaled_cells_count: int = 0
    shifted_dates_count: int = 0
    duration_ms: float = 0.0
    max_jrt0197_level: str = "L1"
    level_breakdown: dict[str, int] = field(default_factory=dict)
    processing_nature: str = "reversible_deid"
    input_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "timestamp": self.timestamp,
            "mode": self.mode,
            "input_type": self.input_type,
            "entity_counts": dict(self.entity_counts),
            "scaled_cells_count": self.scaled_cells_count,
            "shifted_dates_count": self.shifted_dates_count,
            "duration_ms": self.duration_ms,
            "max_jrt0197_level": self.max_jrt0197_level,
            "level_breakdown": dict(self.level_breakdown),
            "processing_nature": self.processing_nature,
            "input_sha256": self.input_sha256,
        }
