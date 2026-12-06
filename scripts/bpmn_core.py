"""Model loading, ID hygiene, geometry context and semantic checks.

This module is the single source of truth for what a process model may contain
and how its identifiers map onto BPMN 2.0 xsd:ID values.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

BPMN = "http://www.omg.org/spec/BPMN/20100524/MODEL"
BPMNDI = "http://www.omg.org/spec/BPMN/20100524/DI"
DC = "http://www.omg.org/spec/DD/20100524/DC"
DI = "http://www.omg.org/spec/DD/20100524/DI"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
NSMAP = {"bpmn": BPMN, "bpmndi": BPMNDI, "dc": DC, "di": DI, "xsi": XSI}

STYLE_DEFAULTS = {
    "lane_height": 200,
    "lane_label_band": 30,
    "pool_label_band": 36,
    "pool_gap": 90,
    "margin_x": 80,
    "margin_y": 90,
    "column_gap": 90,
    "row_gap": 26,
    "task_width": 210,
    "task_height": 74,
    "gateway_size": 52,
    "event_size": 38,
    "font_size": 12,
    "label_width": 0,
    "auto_layout": True,
    "theme": "print",
}

# kind: event | activity | gateway
# catch/throw: which event definitions are legal
NODE_SPEC = {
    "startEvent": {"kind": "event", "element": "startEvent", "catch": True,
                   "events": ["none", "message", "timer", "signal", "conditional", "escalation"]},
    "endEvent": {"kind": "event", "element": "endEvent", "throw": True,
                 "events": ["none", "message", "signal", "error", "terminate", "escalation"]},
    "intermediateCatchEvent": {"kind": "event", "element": "intermediateCatchEvent", "catch": True,
                               "events": ["message", "timer", "signal", "conditional", "escalation"]},
    "intermediateThrowEvent": {"kind": "event", "element": "intermediateThrowEvent", "throw": True,
                               "events": ["none", "message", "signal", "escalation"]},
    "task": {"kind": "activity", "element": "task", "marker": None},
    "userTask": {"kind": "activity", "element": "userTask", "marker": "user"},
    "serviceTask": {"kind": "activity", "element": "serviceTask", "marker": "service"},
    "manualTask": {"kind": "activity", "element": "manualTask", "marker": "manual"},
    "scriptTask": {"kind": "activity", "element": "scriptTask", "marker": "script"},
    "businessRuleTask": {"kind": "activity", "element": "businessRuleTask", "marker": "rule"},
    "sendTask": {"kind": "activity", "element": "sendTask", "marker": "send"},
    "receiveTask": {"kind": "activity", "element": "receiveTask", "marker": "receive"},
    "callActivity": {"kind": "activity", "element": "callActivity", "marker": "call"},
    "subProcess": {"kind": "activity", "element": "subProcess", "marker": "subprocess"},
    "exclusiveGateway": {"kind": "gateway", "element": "exclusiveGateway", "marker": "x"},
    "inclusiveGateway": {"kind": "gateway", "element": "inclusiveGateway", "marker": "o"},
    "parallelGateway": {"kind": "gateway", "element": "parallelGateway", "marker": "+"},
    "eventBasedGateway": {"kind": "gateway", "element": "eventBasedGateway", "marker": "pentagon"},
    "complexGateway": {"kind": "gateway", "element": "complexGateway", "marker": "asterisk"},
}

GATEWAYS = {t for t, s in NODE_SPEC.items() if s["kind"] == "gateway"}
ACTIVITIES = {t for t, s in NODE_SPEC.items() if s["kind"] == "activity"}
EVENTS = {t for t, s in NODE_SPEC.items() if s["kind"] == "event"}

FLOW_TYPES = {"sequence", "message"}

_NCNAME_BAD = re.compile(r"[^A-Za-z0-9_.\-]")

ISSUE_ERROR = "error"
ISSUE_WARN = "warning"


class ModelError(Exception):
    """Raised when the model cannot be turned into a diagram at all."""


class Issue:
    __slots__ = ("severity", "code", "message", "ref")

    def __init__(self, severity: str, code: str, message: str, ref: str = ""):
        self.severity = severity
        self.code = code
        self.message = message
        self.ref = ref

    def __str__(self) -> str:
        tail = f" [{self.ref}]" if self.ref else ""
        return f"{self.severity.upper()} {self.code}: {self.message}{tail}"


def sanitize_id(raw, used: set) -> str:
    """Return a unique NCName usable as xsd:ID."""
    s = _NCNAME_BAD.sub("_", str(raw).strip())
    if not s:
        s = "_id"
    if not (s[0].isalpha() or s[0] == "_"):
        s = "_" + s
    if s.startswith("xml"):
        s = "_" + s
    base = s
    n = 2
    while s in used:
        s = f"{base}_{n}"
        n += 1
    used.add(s)
    return s


def _require(cond, msg):
    if not cond:
        raise ModelError(msg)


def load_model(path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise ModelError(f"model file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ModelError(f"invalid JSON in {p.name}: {exc}") from exc
    _require(isinstance(data, dict), "model root must be an object")
    for key in ("process", "pools", "nodes", "flows"):
        _require(key in data, f"missing required key: {key}")
    _require(isinstance(data["pools"], list) and data["pools"], "pools must be a non-empty array")
    _require(isinstance(data["nodes"], list) and data["nodes"], "nodes must be a non-empty array")
    _require(isinstance(data["flows"], list), "flows must be an array")
    return data


def normalize(model: dict) -> dict:
    """Sanitize identifiers, validate references and attach geometry defaults."""
    style = dict(STYLE_DEFAULTS)
    style.update(model.get("style") or {})
    used: set = set()

    pools = []
    pool_ids = {}
    lane_owner = {}
    for raw_pool in model["pools"]:
        pid = sanitize_id(raw_pool.get("id") or raw_pool.get("name"), used)
        pool_ids[raw_pool.get("id")] = pid
        lanes = []
        for raw_lane in raw_pool.get("lanes") or []:
            lid = sanitize_id(raw_lane.get("id") or raw_lane.get("name"), used)
            lane_owner[raw_lane.get("id")] = (pid, lid)
            lanes.append({"id": lid, "raw_id": raw_lane.get("id"),
                          "name": str(raw_lane.get("name") or raw_lane.get("id") or lid),
                          "nodes": []})
        pools.append({"id": pid, "raw_id": raw_pool.get("id"),
                      "name": str(raw_pool.get("name") or raw_pool.get("id") or pid),
                      "lanes": lanes,
                      "process_type": raw_pool.get("process_type", "Private"),
                      "blackbox": bool(raw_pool.get("blackbox", False))})
    pool_by_id = {p["id"]: p for p in pools}
    lane_by_id = {l["id"]: l for p in pools for l in p["lanes"]}

    nodes = []
    node_ids = {}
    for raw in model["nodes"]:
        ntype = raw.get("type")
        _require(ntype in NODE_SPEC, f"node {raw.get('id')!r}: unsupported type {ntype!r}")
        nid = sanitize_id(raw.get("id") or raw.get("name"), used)
        node_ids[raw.get("id")] = nid
        lane_raw = raw.get("lane")
        _require(lane_raw in lane_owner, f"node {raw.get('id')!r}: unknown lane {lane_raw!r}")
        pid, lid = lane_owner[lane_raw]
        spec = NODE_SPEC[ntype]
        ev = raw.get("event") or "none"
        if spec["kind"] == "event":
            allowed = spec["events"]
            _require(ev in allowed,
                     f"node {raw.get('id')!r}: event {ev!r} is not allowed on {ntype} "
                     f"(allowed: {', '.join(allowed)})")
        else:
            ev = "none"
        node = {
            "id": nid,
            "raw_id": raw.get("id"),
            "type": ntype,
            "kind": spec["kind"],
            "element": spec["element"],
            "marker": spec.get("marker"),
            "event": ev,
            "name": str(raw.get("name") or raw.get("id") or nid),
            "notes": raw.get("notes"),
            "pool": pid,
            "lane": lid,
            "condition": raw.get("condition"),
            "loop": bool(raw.get("loop", False)),
        }
        for key in ("x", "y", "width", "height"):
            if raw.get(key) is not None:
                node[key] = float(raw[key])
        nodes.append(node)
        lane_by_id[lid]["nodes"].append(node)

    flows = []
    flow_ids = {}
    for raw in model["flows"]:
        ftype = raw.get("type", "sequence")
        _require(ftype in FLOW_TYPES, f"flow {raw.get('id')!r}: unsupported type {ftype!r}")
        _require(raw.get("source") in node_ids, f"flow {raw.get('id')!r}: unknown source {raw.get('source')!r}")
        _require(raw.get("target") in node_ids, f"flow {raw.get('id')!r}: unknown target {raw.get('target')!r}")
        fid = sanitize_id(raw.get("id"), used)
        flow_ids[raw.get("id")] = fid
        flows.append({
            "id": fid,
            "raw_id": raw.get("id"),
            "type": ftype,
            "source": node_ids[raw["source"]],
            "target": node_ids[raw["target"]],
            "name": str(raw.get("name") or ""),
            "condition": raw.get("condition"),
            "is_default": bool(raw.get("is_default", False)),
            "waypoints": [tuple(map(float, pt)) for pt in raw.get("waypoints") or []],
        })

    data_objects = []
    for raw in model.get("data_objects") or []:
        did = sanitize_id(raw.get("id") or raw.get("name"), used)
        owner = raw.get("pool")
        _require(owner in pool_ids, f"data object {raw.get('id')!r}: unknown pool {owner!r}")
        data_objects.append({
            "id": did,
            "raw_id": raw.get("id"),
            "name": str(raw.get("name") or raw.get("id") or did),
            "pool": pool_ids[owner],
            "attach_to": node_ids.get(raw.get("attach_to")),
            "state": raw.get("state"),
        })

    annotations = []
    for raw in model.get("annotations") or []:
        aid = sanitize_id(raw.get("id") or "annotation", used)
        owner = raw.get("pool")
        _require(owner in pool_ids, f"annotation {raw.get('id')!r}: unknown pool {owner!r}")
        annotations.append({
            "id": aid,
            "raw_id": raw.get("id"),
            "text": str(raw.get("text") or ""),
            "pool": pool_ids[owner],
            "target": node_ids.get(raw.get("target")),
        })

    ctx = {
        "process": {
            "id": sanitize_id(model["process"].get("id") or "process", used),
            "name": str(model["process"].get("name") or "Бизнес-процесс"),
            "goal": model["process"].get("goal"),
            "language": model["process"].get("language", "ru"),
        },
        "pools": pools,
        "pool_by_id": pool_by_id,
        "lane_by_id": lane_by_id,
        "nodes": nodes,
        "node_by_id": {n["id"]: n for n in nodes},
        "flows": flows,
        "flow_by_id": {f["id"]: f for f in flows},
        "data_objects": data_objects,
        "annotations": annotations,
        "style": style,
        "brief": model.get("brief") or {},
        "model": model,
    }
    _check_structure(ctx)
    return ctx


def _check_structure(ctx) -> None:
    nodes = ctx["node_by_id"]
    pools = ctx["pool_by_id"]
    for n in nodes.values():
        if n["pool"] not in pools:
            raise ModelError(f"node {n['id']}: pool {n['pool']} does not exist")
    seen = set()
    for f in ctx["flows"]:
        if f["id"] in seen:
            raise ModelError(f"duplicate flow id {f['id']}")
        seen.add(f["id"])
        src, tgt = nodes[f["source"]], nodes[f["target"]]
        if f["type"] == "sequence" and src["pool"] != tgt["pool"]:
            raise ModelError(
                f"flow {f['id']}: Sequence Flow cannot cross a Pool boundary "
                f"({src['pool']} -> {tgt['pool']}); use type 'message'")
        if f["type"] == "message" and src["pool"] == tgt["pool"]:
            raise ModelError(
                f"flow {f['id']}: Message Flow must connect different Pools, "
                f"both ends are in {src['pool']}")
        if f["type"] == "message" and src["id"] == tgt["id"]:
            raise ModelError(f"flow {f['id']}: Message Flow cannot loop to itself")


def incoming_outgoing(ctx) -> dict:
    """Map node id -> (incoming sequence flow ids, outgoing sequence flow ids)."""
    data = {n["id"]: ([], []) for n in ctx["nodes"]}
    for f in ctx["flows"]:
        if f["type"] != "sequence":
            continue
        data[f["source"]][1].append(f["id"])
        data[f["target"]][0].append(f["id"])
    return data


def semantic_lint(ctx) -> list:
    """BPMN 2.0 semantic rules that the XSD cannot express."""
    issues: list = []
    nodes = ctx["node_by_id"]
    io = incoming_outgoing(ctx)

    starts = [n for n in ctx["nodes"] if n["type"] == "startEvent"]
    ends = [n for n in ctx["nodes"] if n["type"] == "endEvent"]
    if not starts:
        issues.append(Issue(ISSUE_ERROR, "no-start-event", "модель не содержит ни одного Start Event"))
    if not ends:
        issues.append(Issue(ISSUE_ERROR, "no-end-event", "модель не содержит ни одного End Event"))

    for n in ctx["nodes"]:
        inc, out = io[n["id"]]
        if n["type"] == "startEvent" and inc:
            issues.append(Issue(ISSUE_ERROR, "start-has-incoming",
                                "Start Event не может иметь входящих Sequence Flow", n["id"]))
        if n["type"] == "endEvent" and out:
            issues.append(Issue(ISSUE_ERROR, "end-has-outgoing",
                                "End Event не может иметь исходящих Sequence Flow", n["id"]))
        if n["type"] not in ("startEvent", "endEvent") and not inc and not out:
            issues.append(Issue(ISSUE_ERROR, "orphan-node",
                                "элемент не связан ни одним Sequence Flow", n["id"]))
        if n["kind"] == "activity" and not out and n["type"] != "endEvent":
            issues.append(Issue(ISSUE_WARN, "dead-end-task",
                                "у задачи нет исходящего потока", n["id"]))
        if n["kind"] == "gateway":
            if len(inc) == 1 and len(out) == 1:
                issues.append(Issue(ISSUE_WARN, "pass-through-gateway",
                                    "шлюз имеет 1 вход и 1 выход — вероятно, лишний элемент", n["id"]))
            if n["type"] in ("exclusiveGateway", "inclusiveGateway") and len(out) > 1:
                defaults = [f for f in ctx["flows"] if f["type"] == "sequence"
                            and f["source"] == n["id"] and f["is_default"]]
                if len(defaults) > 1:
                    issues.append(Issue(ISSUE_ERROR, "multiple-default-flows",
                                        "у шлюза больше одного потока по умолчанию", n["id"]))
                for fid in out:
                    f = ctx["flow_by_id"][fid]
                    if f["is_default"]:
                        continue
                    if not (f["condition"] or "").strip():
                        issues.append(Issue(ISSUE_ERROR, "missing-condition",
                                            f"ветка «{f['name'] or fid}» расходящегося шлюза "
                                            f"не имеет условия (condition)", fid))
            if n["type"] == "parallelGateway":
                if len(inc) > 1 and len(out) > 1:
                    issues.append(Issue(ISSUE_WARN, "parallel-mixed",
                                        "параллельный шлюз одновременно сводит и расходится", n["id"]))
        if n["kind"] == "activity" and n["loop"] and len(out) > 1:
            issues.append(Issue(ISSUE_WARN, "loop-and-split",
                                "задача с циклом имеет несколько исходящих потоков", n["id"]))

    # reachability from start events
    fwd: dict = {n["id"]: [] for n in ctx["nodes"]}
    bwd: dict = {n["id"]: [] for n in ctx["nodes"]}
    for f in ctx["flows"]:
        if f["type"] == "sequence":
            fwd[f["source"]].append(f["target"])
            bwd[f["target"]].append(f["source"])

    def walk(graph, seeds):
        seen, stack = set(seeds), list(seeds)
        while stack:
            cur = stack.pop()
            for nxt in graph[cur]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    reachable = walk(fwd, [n["id"] for n in starts])
    can_finish = walk(bwd, [n["id"] for n in ends])
    for n in ctx["nodes"]:
        if starts and n["id"] not in reachable:
            issues.append(Issue(ISSUE_ERROR, "unreachable-node",
                                "элемент недостижим ни из одного Start Event", n["id"]))
        elif ends and n["id"] not in can_finish:
            issues.append(Issue(ISSUE_ERROR, "no-path-to-end",
                                "из элемента нет пути ни к одному End Event", n["id"]))

    for d in ctx["data_objects"]:
        if not d["attach_to"]:
            issues.append(Issue(ISSUE_WARN, "data-object-unattached",
                                "Data Object не привязан к задаче (attach_to)", d["id"]))
    for a in ctx["annotations"]:
        if not a["target"]:
            issues.append(Issue(ISSUE_WARN, "annotation-unattached",
                                "Text Annotation не привязана к элементу (target)", a["id"]))
    return issues


def gateway_direction(ctx, node_id: str) -> str:
    inc, out = incoming_outgoing(ctx)[node_id]
    if inc and out:
        return "Mixed"
    if inc:
        return "Converging"
    if out:
        return "Diverging"
    return "Unspecified"


def default_flow(ctx, node_id: str):
    for f in ctx["flows"]:
        if f["type"] == "sequence" and f["source"] == node_id and f["is_default"]:
            return f
    return None
