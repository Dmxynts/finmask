# -*- coding: utf-8 -*-
"""Encrypted local session vault and zero-plaintext audit logging."""

from __future__ import annotations

import json
import os
import random
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from finmask.models import AuditRecord


def _default_vault_dir() -> Path:
    env_dir = os.environ.get("FINMASK_VAULT_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.cwd() / ".vault"


@dataclass
class VaultSession:
    """Session state stored encrypted on local disk for lossless round-trip restoration."""

    session_id: str
    created_at: str
    mode: str
    scale_factor: float
    date_shift_days: int
    placeholder_to_orig: dict[str, str] = field(default_factory=dict)
    orig_to_placeholder: dict[str, str] = field(default_factory=dict)
    excel_metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "created_at": self.created_at,
            "mode": self.mode,
            "scale_factor": self.scale_factor,
            "date_shift_days": self.date_shift_days,
            "placeholder_to_orig": dict(self.placeholder_to_orig),
            "orig_to_placeholder": dict(self.orig_to_placeholder),
            "excel_metadata": dict(self.excel_metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VaultSession":
        return cls(
            session_id=data["session_id"],
            created_at=data["created_at"],
            mode=data["mode"],
            scale_factor=float(data["scale_factor"]),
            date_shift_days=int(data["date_shift_days"]),
            placeholder_to_orig=dict(data.get("placeholder_to_orig", {})),
            orig_to_placeholder=dict(data.get("orig_to_placeholder", {})),
            excel_metadata=dict(data.get("excel_metadata", {})),
        )


def _generate_scale_factor() -> float:
    """Pick a non-trivial random scaling factor in [0.23, 0.77], avoiding 0.5000."""
    rng = random.SystemRandom()
    while True:
        val = round(rng.uniform(0.23, 0.77), 4)
        if abs(val - 0.5) > 0.02 and val != 1.0:
            return val


def _generate_date_shift_days() -> int:
    rng = random.SystemRandom()
    return rng.randint(-180, -31)


class LocalVault:
    """Manages encrypted local sessions and zero-plaintext audit logs."""

    def __init__(self, vault_dir: str | Path | None = None):
        self.vault_dir = Path(vault_dir) if vault_dir else _default_vault_dir()
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self._key_path = self.vault_dir / ".local.key"
        self._audit_path = self.vault_dir / "audit.jsonl"
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        if self._key_path.exists():
            return self._key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self._key_path.write_bytes(key)
        return key

    def _session_path(self, session_id: str) -> Path:
        safe_id = "".join(ch for ch in session_id if ch.isalnum() or ch in ("-", "_"))
        if not safe_id:
            raise ValueError("Invalid session_id")
        return self.vault_dir / f"{safe_id}.vault"

    def new_session(
        self,
        mode: str,
        placeholder_to_orig: dict[str, str] | None = None,
        orig_to_placeholder: dict[str, str] | None = None,
        excel_metadata: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> VaultSession:
        sid = session_id or secrets.token_hex(6)
        now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        sess = VaultSession(
            session_id=sid,
            created_at=now,
            mode=mode,
            scale_factor=_generate_scale_factor(),
            date_shift_days=_generate_date_shift_days(),
            placeholder_to_orig=dict(placeholder_to_orig or {}),
            orig_to_placeholder=dict(orig_to_placeholder or {}),
            excel_metadata=dict(excel_metadata or {}),
        )
        self.save_session(sess)
        return sess

    def save_session(self, session: VaultSession) -> None:
        raw = json.dumps(session.to_dict(), ensure_ascii=False).encode("utf-8")
        token = self._fernet.encrypt(raw)
        self._session_path(session.session_id).write_bytes(token)

    def load_session(self, session_id: str) -> VaultSession:
        path = self._session_path(session_id)
        if not path.exists():
            raise FileNotFoundError(f"Vault session not found: {session_id}")
        raw = self._fernet.decrypt(path.read_bytes())
        data = json.loads(raw.decode("utf-8"))
        return VaultSession.from_dict(data)

    def list_sessions(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for p in sorted(self.vault_dir.glob("*.vault"), key=lambda x: x.stat().st_mtime, reverse=True):
            sid = p.stem
            try:
                sess = self.load_session(sid)
                items.append({
                    "session_id": sess.session_id,
                    "created_at": sess.created_at,
                    "mode": sess.mode,
                    "entity_count": len(sess.placeholder_to_orig),
                    "scaled_cells_count": len(sess.excel_metadata.get("scaled_cells", [])),
                    "shifted_dates_count": len(sess.excel_metadata.get("shifted_dates", [])),
                })
            except Exception:
                continue
        return items

    def burn_with_certificate(self, session_id: str) -> dict[str, Any] | None:
        """Overwrite vault bytes with zeros, unlink, and return a zero-plaintext destruction certificate."""
        path = self._session_path(session_id)
        if not path.exists():
            return None
        size = path.stat().st_size
        if size > 0:
            with path.open("r+b") as f:
                f.write(b"\x00" * size)
                f.flush()
                os.fsync(f.fileno())
        path.unlink()
        cert = {
            "session_id": session_id,
            "burned_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "overwritten_bytes": size,
            "method": "ZERO_OVERWRITE_FSYNC_UNLINK",
            "status": "DESTROYED",
        }
        # Record destruction event in zero-plaintext audit log as well
        self.append_audit(
            AuditRecord(
                session_id=session_id,
                timestamp=cert["burned_at"],
                mode="vault_burn",
                input_type="vault",
                entity_counts={},
                processing_nature="destroyed",
            )
        )
        return cert

    def burn(self, session_id: str) -> bool:
        """Overwrite vault bytes with zeros before unlinking (一键阅后即焚)."""
        return self.burn_with_certificate(session_id) is not None

    def append_audit(self, record: AuditRecord) -> None:
        """Append metadata-only audit entry (strictly zero plaintext)."""
        line = json.dumps(record.to_dict(), ensure_ascii=False)
        with self._audit_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        if not self._audit_path.exists():
            return []
        lines = self._audit_path.read_text(encoding="utf-8").splitlines()
        out: list[dict[str, Any]] = []
        for line in reversed(lines[-limit:]):
            if line.strip():
                out.append(json.loads(line))
        return out
