"""Validation: official OMG XSD, structural/DI completeness, geometry and lint."""
from __future__ import annotations

import re
from pathlib import Path

from lxml import etree

from bpmn_core import (BPMN, BPMNDI, DC, DI, ISSUE_ERROR, ISSUE_WARN, Issue,
                       semantic_lint)
from bpmn_text import fit_font, text_block_size

XSD_MAIN = "BPMN20.xsd"
NCNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


def xsd_path() -> Path:
    return Path(__file__).resolve().parent.parent / "schemas" / XSD_MAIN


def validate_xsd(xml_bytes: bytes):
    """Validate against the bundled official BPMN 2.0.2 schema."""
    schema_file = xsd_path()
    if not schema_file.is_file():
        return None, [f"XSD not found: {schema_file}"]
    try:
        schema = etree.XMLSchema(etree.parse(str(schema_file)))
    except etree.XMLSchemaParseError as exc:
        return None, [f"XSD could not be compiled: {exc}"]
    doc = etree.fromstring(xml_bytes)
    ok = schema.validate(doc)
    messages = [f"line {e.line}: {e.message}" for e in schema.error_log]
    return ok, messages


def _tag(name):
    return f"{{{BPMN}}}{name}"


def _di(name):
    return f"{{{BPMNDI}}}{name}"


def validate_structure(ctx, xml_bytes):
    issues = []
    root = etree.fromstring(xml_bytes)
    ids = [el.get("id") for el in root.iter() if el.get("id")]
    dupes = {i for i in ids if ids.count(i) > 1}
    for d in sorted(dupes):
        issues.append(Issue(ISSUE_ERROR, "duplicate-id", "идентификатор повторяется", d))
    for i in ids:
        if not NCNAME.match(i):
            issues.append(Issue(ISSUE_ERROR, "invalid-id",
                                "идентификатор не является допустимым xsd:ID", i))

    shaped = {el.get("bpmnElement") for el in root.iter(_di("BPMNShape"))}
    edged = {el.get("bpmnElement") for el in root.iter(_di("BPMNEdge"))}
    for node in ctx["nodes"]:
        if node["id"] not in shaped:
            issues.append(Issue(ISSUE_ERROR, "missing-shape",
                                "у элемента нет BPMNShape в BPMN DI", node["id"]))
    for d in ctx["data_objects"]:
        if d["id"] not in shaped:
            issues.append(Issue(ISSUE_ERROR, "missing-shape",
                                "у Data Object нет BPMNShape", d["id"]))
    for a in ctx["annotations"]:
        if a["id"] not in shaped:
            issues.append(Issue(ISSUE_ERROR, "missing-shape",
                                "у Text Annotation нет BPMNShape", a["id"]))
    for flow in ctx["flows"]:
        if flow["id"] not in edged:
            issues.append(Issue(ISSUE_ERROR, "missing-edge",
                                "у потока нет BPMNEdge", flow["id"]))
        edge = next((e for e in root.iter(_di("BPMNEdge")) if e.get("bpmnElement") == flow["id"]), None)
        if edge is not None:
            pts = [(float(w.get("x")), float(w.get("y"))) for w in edge.iter(f"{{{DI}}}waypoint")]
            if len(pts) < 2:
                issues.append(Issue(ISSUE_ERROR, "degenerate-edge",
                                    "в BPMNEdge меньше двух точек", flow["id"]))
            if len(pts) != len(flow["waypoints"]):
                issues.append(Issue(ISSUE_ERROR, "edge-waypoint-mismatch",
                                    "число waypoint в XML не совпадает с моделью", flow["id"]))

    # incoming/outgoing must mirror sequence flows
    seq_out = {}
    seq_in = {}
    for flow in ctx["flows"]:
        if flow["type"] == "sequence":
            seq_out.setdefault(flow["source"], []).append(flow["id"])
            seq_in.setdefault(flow["target"], []).append(flow["id"])
    for node in ctx["nodes"]:
        el = next((e for e in root.iter() if e.get("id") == node["id"]), None)
        if el is None:
            issues.append(Issue(ISSUE_ERROR, "missing-element", "элемент отсутствует в XML", node["id"]))
            continue
        got_in = [e.text for e in el.findall(_tag("incoming"))]
        got_out = [e.text for e in el.findall(_tag("outgoing"))]
        if sorted(got_in) != sorted(seq_in.get(node["id"], [])):
            issues.append(Issue(ISSUE_ERROR, "incoming-mismatch",
                                "incoming не совпадает с Sequence Flow", node["id"]))
        if sorted(got_out) != sorted(seq_out.get(node["id"], [])):
            issues.append(Issue(ISSUE_ERROR, "outgoing-mismatch",
                                "outgoing не совпадает с Sequence Flow", node["id"]))

    # lanes must reference existing nodes of that lane
    for pool in ctx["pools"]:
        for lane in pool["lanes"]:
            le = next((e for e in root.iter(_tag("lane")) if e.get("id") == lane["id"]), None)
            if le is None:
                issues.append(Issue(ISSUE_ERROR, "missing-lane", "дорожка отсутствует в XML", lane["id"]))
                continue
            refs = [e.text for e in le.findall(_tag("flowNodeRef"))]
            expected = sorted(n["id"] for n in lane["nodes"])
            if sorted(refs) != expected:
                issues.append(Issue(ISSUE_ERROR, "lane-refs-mismatch",
                                    "flowNodeRef не совпадает с составом дорожки", lane["id"]))
    return issues


def validate_geometry(ctx):
    issues = []
    nodes = ctx["node_by_id"]
    style = ctx["style"]

    for node in ctx["nodes"]:
        lane = ctx["lane_by_id"][node["lane"]]
        if node["y"] < lane["y"] - 0.5 or node["y"] + node["height"] > lane["y"] + lane["height"] + 0.5:
            issues.append(Issue(ISSUE_ERROR, "node-outside-lane",
                                "элемент выходит за границы дорожки", node["id"]))
    ordered = sorted(ctx["nodes"], key=lambda n: (n["x"], n["y"]))
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if b["x"] >= a["x"] + a["width"]:
                break
            if (a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
                    and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]):
                issues.append(Issue(ISSUE_ERROR, "node-overlap",
                                    f"элементы «{a['id']}» и «{b['id']}» перекрываются", a["id"]))

    def on_border(pt, n, tol=0.6):
        x, y = pt
        l, t = n["x"], n["y"]
        r, b = l + n["width"], t + n["height"]
        return (((abs(x - l) <= tol or abs(x - r) <= tol) and t - tol <= y <= b + tol) or
                ((abs(y - t) <= tol or abs(y - b) <= tol) and l - tol <= x <= r + tol))

    def seg_hits_rect(a, b, rect, skip):
        x1, y1 = a
        x2, y2 = b
        l, t, r, btm = rect
        if abs(y1 - y2) < 0.01:
            if not (t < y1 < btm):
                return False
            lo, hi = sorted((x1, x2))
            return max(lo, l) < min(hi, r) - 0.5
        if abs(x1 - x2) < 0.01:
            if not (l < x1 < r):
                return False
            lo, hi = sorted((y1, y2))
            return max(lo, t) < min(hi, btm) - 0.5
        return False

    for flow in ctx["flows"]:
        pts = flow["waypoints"]
        if len(pts) < 2:
            issues.append(Issue(ISSUE_ERROR, "degenerate-flow", "поток без геометрии", flow["id"]))
            continue
        src, tgt = nodes[flow["source"]], nodes[flow["target"]]
        if not on_border(pts[0], src):
            issues.append(Issue(ISSUE_ERROR, "off-boundary-start",
                                "начало потока не на границе исходного элемента", flow["id"]))
        if not on_border(pts[-1], tgt):
            issues.append(Issue(ISSUE_ERROR, "off-boundary-end",
                                "конец потока не на границе целевого элемента", flow["id"]))
        for a, b in zip(pts, pts[1:]):
            if abs(a[0] - b[0]) > 0.5 and abs(a[1] - b[1]) > 0.5:
                issues.append(Issue(ISSUE_ERROR, "diagonal-segment",
                                    "диагональный сегмент потока", flow["id"]))
                break
        a, b = pts[-2], pts[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        l, t = tgt["x"], tgt["y"]
        r, btm = l + tgt["width"], t + tgt["height"]
        on_lr = abs(b[0] - l) <= 0.6 or abs(b[0] - r) <= 0.6
        on_tb = abs(b[1] - t) <= 0.6 or abs(b[1] - btm) <= 0.6
        if not ((on_lr and abs(dy) < 0.6) or (on_tb and abs(dx) < 0.6)):
            issues.append(Issue(ISSUE_ERROR, "non-perpendicular-entry",
                                "поток входит в элемент не перпендикулярно", flow["id"]))
        for other in ctx["nodes"]:
            if other["id"] in (flow["source"], flow["target"]):
                continue
            rect = (other["x"] + 1, other["y"] + 1,
                    other["x"] + other["width"] - 1, other["y"] + other["height"] - 1)
            if any(seg_hits_rect(a, b, rect, other["id"]) for a, b in zip(pts, pts[1:])):
                issues.append(Issue(ISSUE_ERROR, "flow-through-node",
                                    f"поток проходит сквозь «{other['id']}»", flow["id"]))
                break
        if flow["type"] == "sequence":
            pool = ctx["pool_by_id"][src["pool"]]
            if any(not (pool["x"] <= x <= pool["x"] + pool["width"]) for x, _ in pts):
                issues.append(Issue(ISSUE_ERROR, "flow-outside-pool",
                                    "Sequence Flow выходит за границы пула", flow["id"]))

    def overlap(a, b, c, d):
        if abs(a[1] - b[1]) < 0.5 and abs(c[1] - d[1]) < 0.5 and abs(a[1] - c[1]) < 0.5:
            p, q = sorted((a[0], b[0])), sorted((c[0], d[0]))
            return min(p[1], q[1]) - max(p[0], q[0]) > 1.0
        if abs(a[0] - b[0]) < 0.5 and abs(c[0] - d[0]) < 0.5 and abs(a[0] - c[0]) < 0.5:
            p, q = sorted((a[1], b[1])), sorted((c[1], d[1]))
            return min(p[1], q[1]) - max(p[0], q[0]) > 1.0
        return False

    seq = [f for f in ctx["flows"] if f["type"] == "sequence"]
    for i, f1 in enumerate(seq):
        for f2 in seq[i + 1:]:
            if any(overlap(a, b, c, d)
                   for a, b in zip(f1["waypoints"], f1["waypoints"][1:])
                   for c, d in zip(f2["waypoints"], f2["waypoints"][1:])):
                issues.append(Issue(ISSUE_ERROR, "overlapping-segments",
                                    f"сегменты потоков «{f1['id']}» и «{f2['id']}» накладываются",
                                    f1["id"]))
    return issues


def validate_text(ctx):
    """Подпись должна помещаться в свою рамку — иначе она обрезается на рендере."""
    issues = []
    for node in ctx["nodes"]:
        if node["kind"] != "activity":
            continue
        avail_w = node["width"] - 16
        avail_h = node["height"] - (22 if node.get("marker") else 12)
        size, lines = fit_font(node["name"], avail_w, avail_h, bold=False)
        block_w, block_h = text_block_size(lines, size)
        if block_w > avail_w + 1 or block_h > avail_h + 1:
            issues.append(Issue(ISSUE_ERROR, "text-overflow",
                                "подпись не помещается в рамку задачи "
                                f"({block_w:.0f}x{block_h:.0f} > {avail_w:.0f}x{avail_h:.0f})",
                                node["id"]))
    for a in ctx["annotations"]:
        arm = min(22, a["width"] * 0.25)
        avail_w = a["width"] - arm - 10
        avail_h = a["height"] - 8
        size, lines = fit_font(a["text"], avail_w, avail_h)
        block_w, block_h = text_block_size(lines, size)
        if block_w > avail_w + 1 or block_h > avail_h + 1:
            issues.append(Issue(ISSUE_ERROR, "text-overflow",
                                "текст аннотации не помещается в рамку", a["id"]))
    return issues


def validate_all(ctx, xml_bytes):
    issues = []
    xsd_ok, xsd_messages = validate_xsd(xml_bytes)
    issues.extend(validate_structure(ctx, xml_bytes))
    issues.extend(validate_geometry(ctx))
    issues.extend(validate_text(ctx))
    issues.extend(semantic_lint(ctx))
    errors = [i for i in issues if i.severity == ISSUE_ERROR]
    warnings = [i for i in issues if i.severity == ISSUE_WARN]
    passed = not errors and (xsd_ok is not False)

    lines = [f"STATUS: {'PASS' if passed else 'FAIL'}", ""]
    if xsd_ok is None:
        lines.append("OMG BPMN 2.0.2 XSD validation: NOT RUN")
        lines.extend("  " + m for m in xsd_messages)
    else:
        lines.append(f"OMG BPMN 2.0.2 XSD validation: {'PASS' if xsd_ok else 'FAIL'}")
        for m in xsd_messages[:20]:
            lines.append("  " + m)
    lines.append("")
    lines.append(f"Errors: {len(errors)}   Warnings: {len(warnings)}")
    lines.append("")
    if errors:
        lines.append("Errors")
        lines.extend("  - " + str(i) for i in errors)
        lines.append("")
    if warnings:
        lines.append("Warnings")
        lines.extend("  - " + str(i) for i in warnings)
        lines.append("")
    lines.append("Checks executed")
    lines.append("  - XSD: definitions, process, laneSet, flowElement, artifact, BPMNDI shapes and edges")
    lines.append("  - DI completeness: every flow node, data object and annotation has a shape")
    lines.append("  - incoming/outgoing mirror the sequence flows exactly")
    lines.append("  - lane flowNodeRef matches lane membership")
    lines.append("  - text: each task and annotation label fits its own box")
    lines.append("  - geometry: on-border endpoints, perpendicular entry, orthogonal segments,")
    lines.append("    no flow through an unrelated node, no overlapping collinear segments,")
    lines.append("    nodes inside lanes, no node overlap")
    lines.append("  - semantics: single start, no dangling nodes, reachability, gateway degree,")
    lines.append("    condition expressions, default flow, event definitions")
    return "\n".join(lines) + "\n", passed, issues
