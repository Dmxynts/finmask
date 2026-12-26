# -*- coding: utf-8 -*-
"""100% offline FastAPI server for FinMask local Web preview."""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from finmask.engine import FinMaskEngine
from finmask.models import EntityGroup, ExcelColumnPlan, MaskMode, MaskPlan
from finmask.processors import (
    analyze_docx,
    analyze_excel,
    mask_docx,
    mask_excel,
    restore_docx,
    restore_excel,
)
from finmask.samples import DEMO_TEXT, generate_all_samples

STATIC_DIR = Path(__file__).parent / "static"


class AnalyzeTextReq(BaseModel):
    text: str
    mode: str = "research"
    custom_terms: list[str] = Field(default_factory=list)
    whitelist_terms: list[str] = Field(default_factory=list)


class MaskTextReq(BaseModel):
    text: str
    mode: str = "research"
    entities: list[dict[str, Any]]
    date_shift_enabled: bool = False
    irreversible: bool = False


class RestoreTextReq(BaseModel):
    masked_text: str
    session_id: str


class MaskFileReq(BaseModel):
    file_token: str
    mode: str = "research"
    entities: list[dict[str, Any]]
    column_plans: list[dict[str, Any]] = Field(default_factory=list)
    date_shift_enabled: bool = False
    irreversible: bool = False


def create_app(vault_dir: str | Path | None = None, work_dir: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="FinMask Local Studio", version="0.1.0")
    resolved_vault = vault_dir or os.environ.get("FINMASK_VAULT_DIR")
    engine = FinMaskEngine(vault_dir=resolved_vault)

    temp_root = Path(work_dir) if work_dir else Path(tempfile.gettempdir()) / "finmask_web"
    temp_root.mkdir(parents=True, exist_ok=True)
    file_tokens: dict[str, Path] = {}
    upload_tokens: dict[str, Path] = {}

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))

    @app.get("/api/sample-text")
    def get_sample_text() -> dict[str, str]:
        return {"text": DEMO_TEXT}

    @app.post("/api/demo-files")
    def build_demo_files() -> dict[str, Any]:
        demo_dir = temp_root / "samples"
        paths = generate_all_samples(demo_dir)
        out: dict[str, Any] = {}
        for kind in ("xlsx", "docx"):
            p = paths[kind]
            tok = secrets.token_hex(8)
            upload_tokens[tok] = p
            out[kind] = {"file_token": tok, "filename": p.name}
        return out

    @app.post("/api/analyze/text")
    def api_analyze_text(req: AnalyzeTextReq) -> dict[str, Any]:
        mode = MaskMode(req.mode)
        plan = engine.analyze_text(
            req.text,
            mode=mode,
            custom_terms=req.custom_terms,
            whitelist_terms=req.whitelist_terms,
        )
        return plan.to_dict()

    @app.post("/api/mask/text")
    def api_mask_text(req: MaskTextReq) -> dict[str, Any]:
        mode = MaskMode(req.mode)
        groups = [EntityGroup.from_dict(g) for g in req.entities]
        plan = MaskPlan(
            mode=mode,
            entities=groups,
            date_shift_enabled=req.date_shift_enabled,
            irreversible=req.irreversible,
        )
        masked_text, sess, audit = engine.apply_text(req.text, plan, irreversible=req.irreversible)
        return {
            "masked_text": masked_text,
            "session_id": sess.session_id if sess else audit.session_id,
            "reversible": sess is not None,
            "date_shift_days": (sess.date_shift_days if (sess and req.date_shift_enabled) else 0),
            "compliance_summary": plan.compliance_summary,
            "audit": audit.to_dict(),
        }

    @app.post("/api/restore/text")
    def api_restore_text(req: RestoreTextReq) -> dict[str, Any]:
        try:
            restored = engine.restore_text(req.masked_text, req.session_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"restored_text": restored, "session_id": req.session_id}

    def _run_file_analysis(
        file_path: Path,
        mode: MaskMode,
        custom_terms: list[str],
        whitelist_terms: list[str],
        tok: str,
    ) -> dict[str, Any]:
        ext = file_path.suffix.lower()
        if ext in (".xlsx", ".csv"):
            plan, previews = analyze_excel(
                engine,
                file_path,
                mode=mode,
                custom_terms=custom_terms,
                whitelist_terms=whitelist_terms,
            )
            return {
                "file_token": tok,
                "filename": file_path.name,
                "file_kind": ext.lstrip("."),
                "plan": plan.to_dict(),
                "previews": previews,
            }
        if ext == ".docx":
            plan, preview_text = analyze_docx(
                engine,
                file_path,
                mode=mode,
                custom_terms=custom_terms,
                whitelist_terms=whitelist_terms,
            )
            return {
                "file_token": tok,
                "filename": file_path.name,
                "file_kind": "docx",
                "plan": plan.to_dict(),
                "preview_text": preview_text,
            }
        raise HTTPException(status_code=400, detail=f"Unsupported file extension: {ext}")

    @app.post("/api/analyze/file")
    async def api_analyze_file(
        file: UploadFile | None = File(default=None),
        file_token: str = Form(default=""),
        mode: str = Form(default="research"),
        custom_terms: str = Form(default=""),
        whitelist_terms: str = Form(default=""),
    ) -> dict[str, Any]:
        m = MaskMode(mode)
        custom = [x.strip() for x in custom_terms.split(",") if x.strip()]
        wl = [x.strip() for x in whitelist_terms.split(",") if x.strip()]

        if file is not None:
            orig_name = Path(file.filename or "upload.xlsx").name
            tok = secrets.token_hex(8)
            dest = temp_root / f"{tok}_{orig_name}"
            dest.write_bytes(await file.read())
            upload_tokens[tok] = dest
            return _run_file_analysis(dest, m, custom, wl, tok)

        if file_token and file_token in upload_tokens:
            return _run_file_analysis(upload_tokens[file_token], m, custom, wl, file_token)

        raise HTTPException(status_code=400, detail="Provide either file upload or valid file_token")

    @app.post("/api/mask/file")
    def api_mask_file(req: MaskFileReq) -> dict[str, Any]:
        src = upload_tokens.get(req.file_token)
        if not src or not src.exists():
            raise HTTPException(status_code=404, detail="Uploaded file token not found")

        mode = MaskMode(req.mode)
        groups = [EntityGroup.from_dict(g) for g in req.entities]
        col_plans = [ExcelColumnPlan.from_dict(c) for c in req.column_plans]
        plan = MaskPlan(
            mode=mode,
            entities=groups,
            column_plans=col_plans,
            date_shift_enabled=req.date_shift_enabled,
            irreversible=req.irreversible,
        )

        out_tok = secrets.token_hex(8)
        out_name = f"{src.stem}.masked{src.suffix}"
        out_path = temp_root / f"{out_tok}_{out_name}"
        ext = src.suffix.lower()

        if ext in (".xlsx", ".csv"):
            sess, audit, details = mask_excel(engine, src, out_path, plan, irreversible=req.irreversible)
            file_tokens[out_tok] = out_path
            return {
                "session_id": sess.session_id if sess else audit.session_id,
                "reversible": sess is not None,
                "download_token": out_tok,
                "filename": out_name,
                "compliance_summary": plan.compliance_summary,
                "audit": audit.to_dict(),
                "details": details,
            }
        if ext == ".docx":
            sess, audit, masked_preview = mask_docx(engine, src, out_path, plan, irreversible=req.irreversible)
            file_tokens[out_tok] = out_path
            return {
                "session_id": sess.session_id if sess else audit.session_id,
                "reversible": sess is not None,
                "download_token": out_tok,
                "filename": out_name,
                "compliance_summary": plan.compliance_summary,
                "audit": audit.to_dict(),
                "masked_preview": masked_preview,
            }
        raise HTTPException(status_code=400, detail=f"Unsupported file extension: {ext}")

    @app.post("/api/restore/file")
    async def api_restore_file(
        file: UploadFile = File(...),
        session_id: str = Form(...),
    ) -> dict[str, Any]:
        orig_name = Path(file.filename or "masked.xlsx").name
        tok = secrets.token_hex(8)
        src = temp_root / f"in_{tok}_{orig_name}"
        src.write_bytes(await file.read())

        out_tok = secrets.token_hex(8)
        out_name = f"{src.stem.replace('.masked', '')}.restored{src.suffix}"
        out_path = temp_root / f"{out_tok}_{out_name}"
        ext = src.suffix.lower()
        try:
            if ext in (".xlsx", ".csv"):
                restore_excel(engine, src, out_path, session_id)
            elif ext == ".docx":
                restore_docx(engine, src, out_path, session_id)
            else:
                raise HTTPException(status_code=400, detail=f"Unsupported extension: {ext}")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        file_tokens[out_tok] = out_path
        return {
            "download_token": out_tok,
            "filename": out_name,
            "session_id": session_id,
        }

    @app.get("/api/download/{token}")
    def api_download(token: str) -> FileResponse:
        path = file_tokens.get(token)
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Download token expired or missing")
        # Strip random prefix for clean filename
        parts = path.name.split("_", 1)
        dl_name = parts[1] if len(parts) == 2 else path.name
        return FileResponse(path=str(path), filename=dl_name)

    @app.get("/api/vaults")
    def api_vaults() -> dict[str, Any]:
        return {"sessions": engine.vault.list_sessions()}

    @app.delete("/api/vaults/{session_id}")
    def api_burn_vault(session_id: str) -> dict[str, Any]:
        cert = engine.vault.burn_with_certificate(session_id)
        if cert is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"burned": True, "session_id": session_id, "certificate": cert}

    @app.get("/api/audit")
    def api_audit() -> dict[str, Any]:
        return {"records": engine.vault.read_audit(limit=100)}

    return app


app = create_app()
