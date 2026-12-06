#!/usr/bin/env python3
"""Build a BPMN 2.0 deliverable pack from a Hermes process-model.json.

Pipeline: load -> normalize (ID hygiene, reference checks) -> layered layout ->
orthogonal routing -> BPMN 2.0 XML + BPMN DI -> SVG -> raster/PDF -> validation.

Exit codes: 0 = PASS, 1 = validation FAIL, 2 = model or environment error.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from lxml import etree  # noqa: F401
except Exception as exc:  # pragma: no cover
    print("Missing dependency: lxml.", file=sys.stderr)
    print("Install: python -m pip install lxml", file=sys.stderr)
    raise SystemExit(2)

from bpmn_core import ModelError, load_model, normalize  # noqa: E402
from bpmn_layout import layout, place_artifacts, route_flows  # noqa: E402
from bpmn_render import render_svg  # noqa: E402
from bpmn_validate import validate_all  # noqa: E402
from bpmn_xml import build_bpmn_xml, serialize  # noqa: E402


def build_brief(ctx) -> str:
    brief = ctx["brief"] or {}
    name = ctx["process"]["name"]
    goal = brief.get("goal") or ctx["process"].get("goal") or "описывает последовательность работ процесса"
    starts = [n["name"] for n in ctx["nodes"] if n["type"] == "startEvent"]
    ends = [n["name"] for n in ctx["nodes"] if n["type"] == "endEvent"]
    gates = [n["name"] for n in ctx["nodes"] if n["kind"] == "gateway"]
    checkpoints = brief.get("checkpoints") or gates
    loops = brief.get("loops") or []

    lines = [f"# Краткое описание — {name}", ""]
    lines.append(f"Схема {goal}.")
    if starts:
        lines.append(f"Процесс начинается событием «{starts[0]}».")
    if checkpoints:
        lines.append("Ключевые точки принятия решений: " + ", ".join(checkpoints) + ".")
    if loops:
        lines.append("Возвраты и доработки: " + "; ".join(loops) + ".")
    if ends:
        lines.append(f"Процесс завершается событием «{ends[0]}».")
    return "\n\n".join(lines) + "\n"


def convert_rasters(svg_path: Path, outdir: Path, max_px: int = 20000) -> dict:
    status = {}
    try:
        import fitz  # PyMuPDF
    except Exception:
        return {"pdf": "SKIPPED (PyMuPDF missing)", "png": "SKIPPED (PyMuPDF missing)"}
    try:
        svg_doc = fitz.open(stream=svg_path.read_bytes(), filetype="svg")
        pdf_bytes = svg_doc.convert_to_pdf()
        (outdir / "process.pdf").write_bytes(pdf_bytes)
        status["pdf"] = "OK"
        page = svg_doc[0]
        scale = min(2.0, max_px / max(page.rect.width, 1))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        pix.save(str(outdir / "process.png"))
        status["png"] = f"OK {pix.width}x{pix.height}"
    except Exception as exc:
        status["pdf"] = status.get("pdf", f"FAILED: {exc}")
        status["png"] = status.get("png", f"FAILED: {exc}")
        return status
    try:
        from PIL import Image
        img = Image.open(outdir / "process.png").convert("RGB")
        img.save(outdir / "process.jpg", quality=94, optimize=True)
        img.save(outdir / "process.webp", quality=92, method=6)
        img.save(outdir / "process.tiff", compression="tiff_lzw")
        status.update(jpg="OK", webp="OK", tiff="OK")
    except Exception as exc:
        status["raster-extra"] = f"FAILED: {exc}"
    return status


def convert_eps(svg_path: Path, outdir: Path) -> str:
    exe = shutil.which("inkscape")
    if not exe:
        return "SKIPPED (Inkscape not installed)"
    target = outdir / "process.eps"
    proc = subprocess.run([exe, str(svg_path), "--export-filename=" + str(target)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return "OK" if proc.returncode == 0 and target.exists() else "FAILED"


def build(model_path, outdir: Path, rasters=True, eps=True) -> int:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    ctx = normalize(load_model(model_path))
    layout(ctx)
    route_flows(ctx)
    place_artifacts(ctx)

    defs = build_bpmn_xml(ctx)
    xml_bytes = serialize(defs)
    (outdir / "process.bpmn").write_bytes(xml_bytes)
    (outdir / "process.xml").write_bytes(xml_bytes)
    (outdir / "process-model.json").write_text(
        json.dumps(ctx["model"], ensure_ascii=False, indent=2), encoding="utf-8")

    svg = render_svg(ctx)
    svg_path = outdir / "process.svg"
    svg_path.write_text(svg, encoding="utf-8")
    (outdir / "process.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>' + ctx["process"]["name"] + '</title>'
        '<style>html,body{margin:0;background:#eef2f6}img{max-width:none;display:block}</style>'
        '<img src="process.svg" alt="BPMN diagram">', encoding="utf-8")

    (outdir / "brief-description.md").write_text(build_brief(ctx), encoding="utf-8")

    raster_status = convert_rasters(svg_path, outdir) if rasters else {"pdf": "SKIPPED", "png": "SKIPPED"}
    eps_status = convert_eps(svg_path, outdir) if eps else "SKIPPED"

    report, passed, issues = validate_all(ctx, xml_bytes)
    extra = ["", "Rendering"]
    for key in ("pdf", "png", "jpg", "webp", "tiff"):
        if key in raster_status:
            extra.append(f"  - {key.upper()}: {raster_status[key]}")
    extra.append(f"  - EPS: {eps_status}")
    report = report.rstrip() + "\n" + "\n".join(extra) + "\n"
    (outdir / "validation-report.txt").write_text(report, encoding="utf-8")

    with zipfile.ZipFile(outdir / "all-formats.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(outdir.iterdir()):
            if p.is_file() and p.name != "all-formats.zip":
                z.write(p, arcname=p.name)
    return 0 if passed else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Build a BPMN 2.0 pack (bpmn/xml/svg/pdf/png/jpg/webp/tiff/eps/html/zip)")
    ap.add_argument("model", help="path to process-model.json")
    ap.add_argument("--out", default="./bpmn-output", help="output directory")
    ap.add_argument("--no-raster", action="store_true", help="skip PDF/PNG/JPG/WEBP/TIFF")
    ap.add_argument("--no-eps", action="store_true", help="skip EPS even if Inkscape exists")
    ap.add_argument("--quiet", action="store_true", help="only print the status line")
    args = ap.parse_args(argv)
    try:
        code = build(args.model, Path(args.out), not args.no_raster, not args.no_eps)
    except ModelError as exc:
        print(f"MODEL ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    report = (Path(args.out) / "validation-report.txt").read_text(encoding="utf-8")
    status = report.splitlines()[0].split(":", 1)[1].strip()
    if not args.quiet:
        print(report)
    print(f"STATUS: {status}")
    print(str(Path(args.out).resolve()))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
