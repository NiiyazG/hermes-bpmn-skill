"""Self-contained checks for the BPMN skill. Run: python tests/test_bpmn.py

No pytest dependency: this is stdlib unittest so the skill stays installable
with only lxml + Pillow + PyMuPDF.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from lxml import etree  # noqa: E402

from bpmn_core import load_model, normalize, sanitize_id  # noqa: E402
from bpmn_layout import layout, place_artifacts, route_flows  # noqa: E402
from bpmn_validate import validate_all, validate_xsd  # noqa: E402
from bpmn_xml import build_bpmn_xml, serialize  # noqa: E402

BPMN = "http://www.omg.org/spec/BPMN/20100524/MODEL"
BPMNDI = "http://www.omg.org/spec/BPMN/20100524/DI"
DI = "http://www.omg.org/spec/DD/20100524/DI"
EXAMPLES = sorted((ROOT / "examples").glob("*.json"))


def pipeline(path):
    ctx = normalize(load_model(path))
    layout(ctx)
    route_flows(ctx)
    place_artifacts(ctx)
    return ctx, serialize(build_bpmn_xml(ctx))


class TestIdHygiene(unittest.TestCase):
    def test_sanitize_makes_ncname(self):
        used = set()
        self.assertEqual(sanitize_id("1 заявка", used), "_1_______")
        self.assertEqual(sanitize_id("ok-id", used), "ok-id")

    def test_duplicates_get_suffix(self):
        used = set()
        self.assertEqual(sanitize_id("a", used), "a")
        self.assertEqual(sanitize_id("a", used), "a_2")

    def test_xml_ids_are_ncname(self):
        import re
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            for el in etree.fromstring(xml).iter():
                value = el.get("id")
                if value:
                    self.assertRegex(value, r"^[A-Za-z_][A-Za-z0-9_.\-]*$",
                                     f"{path.name}: bad id {value}")


class TestXsd(unittest.TestCase):
    def test_examples_validate(self):
        for path in EXAMPLES:
            _, xml = pipeline(path)
            ok, messages = validate_xsd(xml)
            self.assertTrue(ok, f"{path.name}: {messages[:3]}")

    def test_artifact_order_is_legal(self):
        # dataObject must precede association inside tProcess
        for path in EXAMPLES:
            _, xml = pipeline(path)
            root = etree.fromstring(xml)
            for process in root.iter(f"{{{BPMN}}}process"):
                tags = [etree.QName(child).localname for child in process]
                first_artifact = min((tags.index(t) for t in ("association", "textAnnotation")
                                      if t in tags), default=len(tags))
                for flow_el in ("dataObject", "dataObjectReference"):
                    if flow_el in tags:
                        self.assertLess(tags.index(flow_el), first_artifact, path.name)


class TestDi(unittest.TestCase):
    def test_every_element_has_shape(self):
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            root = etree.fromstring(xml)
            shaped = {e.get("bpmnElement") for e in root.iter(f"{{{BPMNDI}}}BPMNShape")}
            edged = {e.get("bpmnElement") for e in root.iter(f"{{{BPMNDI}}}BPMNEdge")}
            for node in ctx["nodes"]:
                self.assertIn(node["id"], shaped, f"{path.name}: {node['id']} without shape")
            for obj in ctx["data_objects"] + ctx["annotations"]:
                self.assertIn(obj["id"], shaped, f"{path.name}: {obj['id']} without shape")
            for flow in ctx["flows"]:
                self.assertIn(flow["id"], edged, f"{path.name}: {flow['id']} without edge")

    def test_waypoints_match_model(self):
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            root = etree.fromstring(xml)
            for edge in root.iter(f"{{{BPMNDI}}}BPMNEdge"):
                pts = list(edge.iter(f"{{{DI}}}waypoint"))
                model = ctx["flow_by_id"][edge.get("bpmnElement")]
                self.assertEqual(len(pts), len(model["waypoints"]), path.name)


class TestSemantics(unittest.TestCase):
    def test_gateway_default_and_conditions(self):
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            root = etree.fromstring(xml)
            for gw in root.iter(f"{{{BPMN}}}exclusiveGateway"):
                outgoing = [f for f in ctx["flows"]
                            if f["type"] == "sequence" and f["source"] == gw.get("id")]
                if len(outgoing) < 2:
                    continue
                self.assertIsNotNone(gw.get("default"),
                                     f"{path.name}: {gw.get('id')} has no default flow")
            conditions = len(list(root.iter(f"{{{BPMN}}}conditionExpression")))
            self.assertGreater(conditions, 0, path.name)

    def test_incoming_outgoing_mirror_flows(self):
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            root = etree.fromstring(xml)
            for node in ctx["nodes"]:
                el = next(e for e in root.iter() if e.get("id") == node["id"])
                got = [e.text for e in el.findall(f"{{{BPMN}}}incoming")]
                want = [f["id"] for f in ctx["flows"]
                        if f["type"] == "sequence" and f["target"] == node["id"]]
                self.assertEqual(sorted(got), sorted(want), f"{path.name}: {node['id']}")


class TestTextFits(unittest.TestCase):
    def test_no_label_overflow(self):
        from bpmn_validate import validate_text
        for path in EXAMPLES:
            ctx, _ = pipeline(path)
            bad = [str(i) for i in validate_text(ctx)]
            self.assertEqual(bad, [], f"{path.name}: " + "; ".join(bad))


class TestValidationClean(unittest.TestCase):
    def test_no_errors_on_examples(self):
        for path in EXAMPLES:
            ctx, xml = pipeline(path)
            report, passed, issues = validate_all(ctx, xml)
            errors = [str(i) for i in issues if i.severity == "error"]
            self.assertTrue(passed, f"{path.name}:\n" + "\n".join(errors[:5]))


class TestCli(unittest.TestCase):
    def test_build_writes_all_formats(self):
        from build_bpmn import build
        with tempfile.TemporaryDirectory() as tmp:
            code = build(ROOT / "examples" / "simple-approval.json", Path(tmp))
            self.assertEqual(code, 0)
            produced = {p.name for p in Path(tmp).iterdir()}
            for name in ("process.bpmn", "process.svg", "process.pdf", "process.png",
                         "process-model.json", "brief-description.md",
                         "validation-report.txt", "all-formats.zip"):
                self.assertIn(name, produced)
            report = (Path(tmp) / "validation-report.txt").read_text(encoding="utf-8")
            self.assertIn("STATUS: PASS", report)
            self.assertIn("XSD validation: PASS", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
