"""BPMN 2.0 XML emitter with strict XSD element ordering.

Element order follows the official OMG BPMN 2.0.2 schema (BPMN20.xsd +
Semantic.xsd). Editors such as bpmn-js, Camunda Modeler and Visio reject or
silently reorder documents whose children are out of sequence, so ordering is
enforced here instead of relying on dictionary order at call sites.
"""
from __future__ import annotations

from lxml import etree

from bpmn_core import (BPMN, BPMNDI, DC, DI, NSMAP, XSI, GATEWAYS,
                       default_flow, gateway_direction, incoming_outgoing)

EXPORTER = "Hermes BPMN Skill"
EXPORTER_VERSION = "2.0.0"

EVENT_DEFINITION = {
    "message": "messageEventDefinition",
    "timer": "timerEventDefinition",
    "signal": "signalEventDefinition",
    "error": "errorEventDefinition",
    "terminate": "terminateEventDefinition",
    "conditional": "conditionalEventDefinition",
    "escalation": "escalationEventDefinition",
}


def q(ns, tag):
    return etree.QName(ns, tag)


def _sub(parent, ns, tag, **attrs):
    el = etree.SubElement(parent, q(ns, tag))
    for key, value in attrs.items():
        if value is not None:
            el.set(key, str(value))
    return el


def build_bpmn_xml(ctx) -> etree._Element:
    style = ctx["style"]
    nodes = ctx["nodes"]
    io = incoming_outgoing(ctx)

    defs = etree.Element(q(BPMN, "definitions"), nsmap=NSMAP)
    defs.set("id", "Definitions_" + ctx["process"]["id"])
    defs.set("targetNamespace", "https://hermes.local/bpmn/" + ctx["process"]["id"])
    defs.set("exporter", EXPORTER)
    defs.set("exporterVersion", EXPORTER_VERSION)

    processes = {}
    for pool in ctx["pools"]:
        pe = _sub(defs, BPMN, "process",
                  id="Process_" + pool["id"],
                  name=pool["name"],
                  processType=pool.get("process_type", "Private"),
                  isExecutable="false")
        processes[pool["id"]] = pe
        lane_set = _sub(pe, BPMN, "laneSet", id="LaneSet_" + pool["id"])
        for lane in pool["lanes"]:
            le = _sub(lane_set, BPMN, "lane", id=lane["id"], name=lane["name"])
            for node in lane["nodes"]:
                _sub(le, BPMN, "flowNodeRef").text = node["id"]

        for node in [n for n in nodes if n["pool"] == pool["id"]]:
            _emit_node(pe, ctx, node, io)

        _emit_flows(pe, ctx, pool)
        _emit_artifacts(pe, ctx, pool)

    collab = _sub(defs, BPMN, "collaboration", id="Collaboration_" + ctx["process"]["id"])
    for pool in ctx["pools"]:
        _sub(collab, BPMN, "participant",
             id="Participant_" + pool["id"],
             name=pool["name"],
             processRef="Process_" + pool["id"])
    for flow in ctx["flows"]:
        if flow["type"] != "message":
            continue
        mf = _sub(collab, BPMN, "messageFlow",
                  id=flow["id"],
                  name=flow["name"] or None,
                  sourceRef=flow["source"],
                  targetRef=flow["target"])

    _emit_diagram(defs, ctx)
    return defs


def _emit_node(parent, ctx, node, io):
    attrs = {"id": node["id"], "name": node["name"]}
    if node["type"] in GATEWAYS:
        attrs["gatewayDirection"] = gateway_direction(ctx, node["id"])
        if node["type"] in ("exclusiveGateway", "inclusiveGateway", "complexGateway"):
            flow = default_flow(ctx, node["id"])
            if flow is not None:
                attrs["default"] = flow["id"]
    el = _sub(parent, BPMN, node["element"], **attrs)

    if node.get("notes"):
        _sub(el, BPMN, "documentation").text = node["notes"]
    for fid in io[node["id"]][0]:
        _sub(el, BPMN, "incoming").text = fid
    for fid in io[node["id"]][1]:
        _sub(el, BPMN, "outgoing").text = fid

    if node["kind"] == "activity" and node["loop"]:
        _sub(el, BPMN, "standardLoopCharacteristics")
    if node["kind"] == "event" and node["event"] != "none":
        _sub(el, BPMN, EVENT_DEFINITION[node["event"]])
    return el


def _emit_flows(parent, ctx, pool):
    """Sequence Flows of one Pool, with their condition expressions.

    tProcess order requires every flowElement (tasks, gateways, events,
    sequence flows, data objects) before any artifact.
    """
    for flow in ctx["flows"]:
        if flow["type"] != "sequence":
            continue
        if ctx["node_by_id"][flow["source"]]["pool"] != pool["id"]:
            continue
        sf = _sub(parent, BPMN, "sequenceFlow",
                  id=flow["id"],
                  name=flow["name"] or None,
                  sourceRef=flow["source"],
                  targetRef=flow["target"])
        condition = (flow.get("condition") or "").strip()
        if condition:
            ce = _sub(sf, BPMN, "conditionExpression")
            ce.set(etree.QName(XSI, "type"), "bpmn:tFormalExpression")
            ce.text = condition


def _emit_artifacts(parent, ctx, pool):
    """Data objects, text annotations and their associations, in XSD order.

    tProcess is a strict sequence: flowElement* (dataObject, dataObjectReference)
    then artifact* (textAnnotation, association). Interleaving them makes the
    document invalid, which editors reject without a useful message.
    """
    objects = [d for d in ctx["data_objects"] if d["pool"] == pool["id"]]
    notes = [a for a in ctx["annotations"] if a["pool"] == pool["id"]]

    for d in objects:
        obj_id = d["id"] + "_obj"
        _sub(parent, BPMN, "dataObject", id=obj_id, name=d["name"])
        _sub(parent, BPMN, "dataObjectReference", id=d["id"], name=d["name"], dataObjectRef=obj_id)
    for a in notes:
        an = _sub(parent, BPMN, "textAnnotation", id=a["id"])
        _sub(an, BPMN, "text").text = a["text"]
    for d in objects:
        if d["attach_to"]:
            _sub(parent, BPMN, "association",
                 id="Assoc_" + d["id"],
                 sourceRef=d["attach_to"],
                 targetRef=d["id"],
                 associationDirection="None")
    for a in notes:
        if a["target"]:
            _sub(parent, BPMN, "association",
                 id="Assoc_" + a["id"],
                 sourceRef=a["target"],
                 targetRef=a["id"],
                 associationDirection="None")
    return None


def _emit_diagram(defs, ctx):
    style = ctx["style"]
    nodes = ctx["node_by_id"]
    dia = _sub(defs, BPMNDI, "BPMNDiagram", id="BPMNDiagram_" + ctx["process"]["id"])
    plane = _sub(dia, BPMNDI, "BPMNPlane",
                 id="BPMNPlane_" + ctx["process"]["id"],
                 bpmnElement="Collaboration_" + ctx["process"]["id"])

    def shape(element_id, x, y, w, h, **extra):
        sh = _sub(plane, BPMNDI, "BPMNShape", id=element_id + "_di",
                  bpmnElement=element_id, **extra)
        bounds = _sub(sh, DC, "Bounds", x=round(x, 2), y=round(y, 2),
                      width=round(w, 2), height=round(h, 2))
        return sh

    for pool in ctx["pools"]:
        shape("Participant_" + pool["id"], pool["x"], pool["y"],
              pool["width"], pool["height"], isHorizontal="true")
        for lane in pool["lanes"]:
            shape(lane["id"], lane["x"], lane["y"], lane["width"], lane["height"],
                  isHorizontal="true")
    for node in ctx["nodes"]:
        extra = {}
        if node["type"] == "subProcess":
            extra["isExpanded"] = "true"
        if node["kind"] == "event":
            extra["isHorizontal"] = "true"
        shape(node["id"], node["x"], node["y"], node["width"], node["height"], **extra)
    for d in ctx["data_objects"]:
        shape(d["id"], d["x"], d["y"], d["width"], d["height"], isHorizontal="true")
    for a in ctx["annotations"]:
        shape(a["id"], a["x"], a["y"], a["width"], a["height"])

    for flow in ctx["flows"]:
        edge = _sub(plane, BPMNDI, "BPMNEdge", id=flow["id"] + "_di", bpmnElement=flow["id"])
        for x, y in flow["waypoints"]:
            _sub(edge, DI, "waypoint", x=round(x, 2), y=round(y, 2))
    return dia


def serialize(defs) -> bytes:
    return etree.tostring(defs, pretty_print=True, xml_declaration=True,
                          encoding="UTF-8", standalone=True)
