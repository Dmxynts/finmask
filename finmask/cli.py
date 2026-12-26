# -*- coding: utf-8 -*-
"""Command-line interface and benchmark runner for finmask."""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

import openpyxl
from docx import Document

from finmask.engine import FinMaskEngine
from finmask.models import MaskMode
from finmask.processors import (
    analyze_docx,
    analyze_excel,
    mask_docx,
    mask_excel,
    restore_docx,
    restore_excel,
)
from finmask.samples import (
    DEMO_TEXT,
    FICTIONAL_CARD_1,
    FICTIONAL_CARD_2,
    FICTIONAL_ID_1,
    FICTIONAL_ID_2,
    generate_all_samples,
)
from finmask.whitelist import PUBLIC_WHITELIST


def _cmd_demo_data(args: argparse.Namespace) -> int:
    res = generate_all_samples(args.out_dir)
    for k, p in res.items():
        print(f"Generated {k}: {p.resolve()}")
    return 0


def _cmd_mask(args: argparse.Namespace) -> int:
    import json

    engine = FinMaskEngine()
    mode = MaskMode(args.mode)
    inp = Path(args.input)
    ext = inp.suffix.lower()
    out = Path(args.output) if args.output else inp.with_name(f"{inp.stem}.masked{inp.suffix}")
    custom = [x.strip() for x in args.custom.split(",") if x.strip()] if args.custom else None
    irrev = bool(getattr(args, "irreversible", False))

    if ext in (".xlsx", ".csv"):
        plan, _ = analyze_excel(engine, inp, mode=mode, custom_terms=custom, backend=args.backend)
        sess, audit, details = mask_excel(engine, inp, out, plan, irreversible=irrev)
        sid_label = sess.session_id if sess else f"{audit.session_id} (NO_VAULT)"
        k_label = sess.scale_factor if sess else "UNSTORED"
        print(f"Masked {ext}: {out} | session_id={sid_label} | scale_factor={k_label} | max_level={audit.max_jrt0197_level} | nature={audit.processing_nature}")
        print(f"Scaled cells: {audit.scaled_cells_count} | Shifted dates: {audit.shifted_dates_count} | Duration: {audit.duration_ms}ms")
        for rp in details.get("ratio_proofs", []):
            print(f"  Ratio proof [{rp['sheet']}::{rp['header']}]: max_error={rp['max_ratio_error']:.2e}")
    elif ext == ".docx":
        plan, _ = analyze_docx(engine, inp, mode=mode, custom_terms=custom, backend=args.backend)
        sess, audit, _ = mask_docx(engine, inp, out, plan, irreversible=irrev)
        sid_label = sess.session_id if sess else f"{audit.session_id} (NO_VAULT)"
        print(f"Masked .docx: {out} | session_id={sid_label} | max_level={audit.max_jrt0197_level} | nature={audit.processing_nature} | Duration: {audit.duration_ms}ms")
    else:
        text = inp.read_text(encoding="utf-8")
        plan = engine.analyze_text(text, mode=mode, custom_terms=custom, backend=args.backend)
        masked, sess, audit = engine.apply_text(text, plan, irreversible=irrev)
        out.write_text(masked, encoding="utf-8")
        sid_label = sess.session_id if sess else f"{audit.session_id} (NO_VAULT)"
        print(f"Masked text: {out} | session_id={sid_label} | max_level={audit.max_jrt0197_level} | nature={audit.processing_nature} | Duration: {audit.duration_ms}ms")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    engine = FinMaskEngine()
    inp = Path(args.input)
    ext = inp.suffix.lower()
    out = Path(args.output) if args.output else inp.with_name(f"{inp.stem}.restored{inp.suffix}")

    if ext in (".xlsx", ".csv"):
        restore_excel(engine, inp, out, args.session)
    elif ext == ".docx":
        restore_docx(engine, inp, out, args.session)
    else:
        text = inp.read_text(encoding="utf-8")
        restored = engine.restore_text(text, args.session)
        out.write_text(restored, encoding="utf-8")
    print(f"Restored: {out} (session_id={args.session})")
    return 0


def _cmd_vault(args: argparse.Namespace) -> int:
    engine = FinMaskEngine()
    if args.vault_action == "list":
        sessions = engine.vault.list_sessions()
        if not sessions:
            print("No active vault sessions.")
            return 0
        for s in sessions:
            print(
                f"{s['session_id']} | mode={s['mode']} | entities={s['entity_count']} | "
                f"scaled={s['scaled_cells_count']} | dates={s['shifted_dates_count']} | {s['created_at']}"
            )
    elif args.vault_action == "burn":
        import json

        cert = engine.vault.burn_with_certificate(args.session_id)
        if cert is None:
            print("Not found:", args.session_id)
            return 1
        print(json.dumps(cert, ensure_ascii=False, indent=2))
        return 0
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        engine = FinMaskEngine(vault_dir=tmp_path / ".vault")
        samples = generate_all_samples(tmp_path / "samples")

        expected_sensitive = [
            "星澜稳盈1号集合资产管理计划",
            "晨曦证券股份有限公司",
            "晨曦证券",
            "陈志远",
            "13800138001",
            "chen.zy@chenxisec-demo.cn",
            "海川商业银行股份有限公司深圳分行",
            "海川银行",
            "林书瑶",
            "13900139002",
            "星河城市建设投资集团有限公司",
            "星河城投",
            "91320100MA1X88990K",
            "周明轩",
            FICTIONAL_ID_1,
            FICTIONAL_CARD_1,
            "云帆资产管理有限公司",
            "HT-2026-XF09",
            "苏婉晴",
            "10.24.18.66:8080",
            "赵启明",
            FICTIONAL_ID_2,
            FICTIONAL_CARD_2,
            "ZX88201944",
        ]
        public_terms_in_demo = ["中债估值", "LPR", "SHIBOR", "沪深300", "证监会", "上交所", "113050.SH"]

        print("=== FinMask Stage-0 Benchmark ===")
        for mode in (MaskMode.RESEARCH, MaskMode.DILIGENCE):
            plan = engine.analyze_text(DEMO_TEXT, mode=mode)
            masked, sess, audit = engine.apply_text(DEMO_TEXT, plan)
            restored = engine.restore_text(masked, sess.session_id)

            hits = sum(1 for item in expected_sensitive if item not in masked)
            recall = hits / len(expected_sensitive)
            # In RESEARCH mode, public terms + 113050.SH must remain unmasked (0 false positives)
            check_pub = public_terms_in_demo if mode == MaskMode.RESEARCH else [t for t in public_terms_in_demo if t != "113050.SH"]
            fp_pub = [t for t in check_pub if t not in masked]
            exact_roundtrip = restored == DEMO_TEXT

            print(
                f"[TEXT/{mode.value}] recall={hits}/{len(expected_sensitive)} ({recall:.1%}) | "
                f"public_FP={len(fp_pub)} {fp_pub} | roundtrip_exact={exact_roundtrip} | "
                f"latency={audit.duration_ms:.2f}ms"
            )

        # Excel benchmark
        for mode in (MaskMode.RESEARCH, MaskMode.DILIGENCE):
            xl_out = tmp_path / f"masked_{mode.value}.xlsx"
            xl_rest = tmp_path / f"restored_{mode.value}.xlsx"
            xl_plan, _ = analyze_excel(engine, samples["xlsx"], mode=mode)
            sess, audit, details = mask_excel(engine, samples["xlsx"], xl_out, xl_plan)
            restore_excel(engine, xl_out, xl_rest, sess.session_id)

            max_err = max((rp["max_ratio_error"] for rp in details["ratio_proofs"]), default=0.0)
            wb_orig = openpyxl.load_workbook(samples["xlsx"], data_only=False)
            wb_rest = openpyxl.load_workbook(xl_rest, data_only=False)
            wb_mask = openpyxl.load_workbook(xl_out, data_only=False)
            formula_ok = (
                wb_mask["持仓明细"]["E7"].value == "=SUM(E2:E6)"
                and wb_mask["持仓明细"]["F2"].value == "=E2/$E$7"
            )
            e2_orig = wb_orig["持仓明细"]["E2"].value
            e2_rest = wb_rest["持仓明细"]["E2"].value
            print(
                f"[XLSX/{mode.value}] max_ratio_err={max_err:.2e} | formula_intact={formula_ok} | "
                f"E2_roundtrip={e2_orig}->{e2_rest} | scaled_cells={audit.scaled_cells_count} | "
                f"latency={audit.duration_ms:.2f}ms"
            )

        # Word benchmark
        doc_out = tmp_path / "masked.docx"
        doc_rest = tmp_path / "restored.docx"
        doc_plan, _ = analyze_docx(engine, samples["docx"], mode=MaskMode.DILIGENCE)
        sess, audit, _ = mask_docx(engine, samples["docx"], doc_out, doc_plan)
        restore_docx(engine, doc_out, doc_rest, sess.session_id)

        d_orig = Document(str(samples["docx"]))
        d_mask = Document(str(doc_out))
        d_rest = Document(str(doc_rest))
        orig_paras = [p.text for p in d_orig.paragraphs]
        rest_paras = [p.text for p in d_rest.paragraphs]
        hdr_masked = "晨曦证券" not in d_mask.sections[0].header.paragraphs[0].text
        hdr_restored = d_rest.sections[0].header.paragraphs[0].text == d_orig.sections[0].header.paragraphs[0].text
        print(
            f"[DOCX/diligence] header_masked={hdr_masked} | header_restored={hdr_restored} | "
            f"body_roundtrip_exact={orig_paras == rest_paras} | latency={audit.duration_ms:.2f}ms"
        )
    return 0


def _is_port_free(host: str, port: int) -> bool:
    """Return True if `port` on `host` is unbound and not actively listening."""
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.2)
        if probe.connect_ex((probe_host, port)) == 0:
            return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def _pick_free_port(host: str, preferred_port: int, max_tries: int = 50) -> int:
    """Return `preferred_port` if free, otherwise scan sequentially then fall back to ephemeral port."""
    for candidate in range(preferred_port, preferred_port + max_tries):
        if _is_port_free(host, candidate):
            return candidate
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    port = _pick_free_port(args.host, args.port)
    if port != args.port:
        print(f"Port {args.port} is occupied, switching to free port {port}.")
    display_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    print(f"FinMask Web UI running at: http://{display_host}:{port}", flush=True)
    uvicorn.run("finmask.web.app:app", host=args.host, port=port, reload=False)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finmask", description="Offline Chinese financial AI desensitization CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo-data", help="Generate 100% fictional .xlsx/.docx/.txt demo files")
    p_demo.add_argument("--out-dir", default="samples", help="Target directory for generated demo files")
    p_demo.set_defaults(func=_cmd_demo_data)

    p_mask = sub.add_parser("mask", help="Mask text, .xlsx, .csv, or .docx file")
    p_mask.add_argument("input", help="Path to input file")
    p_mask.add_argument("-o", "--output", help="Output path")
    p_mask.add_argument("--mode", choices=["research", "diligence"], default="research")
    p_mask.add_argument("--custom", default="", help="Comma-separated custom sensitive terms")
    p_mask.add_argument("--backend", choices=["default", "gliner", "ollama"], default="default")
    p_mask.add_argument("--irreversible", action="store_true", help="Irreversible anonymization (no Vault written; PIPL Art. 4/73)")
    p_mask.set_defaults(func=_cmd_mask)

    p_rest = sub.add_parser("restore", help="Restore a masked file using session ID")
    p_rest.add_argument("input", help="Path to masked file")
    p_rest.add_argument("-s", "--session", required=True, help="Vault session ID")
    p_rest.add_argument("-o", "--output", help="Restored output path")
    p_rest.set_defaults(func=_cmd_restore)

    p_vault = sub.add_parser("vault", help="Manage local encrypted vaults")
    v_sub = p_vault.add_subparsers(dest="vault_action", required=True)
    v_list = v_sub.add_parser("list", help="List vault sessions")
    v_list.set_defaults(func=_cmd_vault)
    v_burn = v_sub.add_parser("burn", help="Securely burn a vault session")
    v_burn.add_argument("session_id", help="Session ID to destroy")
    v_burn.set_defaults(func=_cmd_vault)

    p_bench = sub.add_parser("bench", help="Run Stage-0 benchmark on fictional datasets")
    p_bench.set_defaults(func=_cmd_bench)

    p_serve = sub.add_parser("serve", help="Start local offline Web UI server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
