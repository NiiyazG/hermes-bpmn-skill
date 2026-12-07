"""SVG renderer.

Draws the same model that the BPMN XML emitter serializes, so the picture and
the machine-readable diagram never drift apart. Only BPMN notation shapes are
used: pools with a label band, lanes, tasks with type markers, gateways with
their control-flow marker, events with their event-definition marker, data
objects and text annotations.
"""
from __future__ import annotations

from xml.sax.saxutils import escape

from bpmn_text import fit_font, text_width, wrap as text_wrap

INK = "#1f2d3a"
RULE = "#8fa6b6"
POOL_FILL = "#f4f8fb"
LANE_FILL = "#ffffff"
BAND_FILL = "#e8f0f6"
TASK_FILL = "#ffffff"
TASK_STROKE = "#2b5f7e"
GATE_STROKE = "#8a6420"
START_STROKE = "#2f7a3a"
END_STROKE = "#a83232"
SEQ = "#2b5f7e"
MSG = "#6b7f8c"
DATA_FILL = "#fffdf2"
DATA_STROKE = "#a08a3c"
NOTE_FILL = "#fdfdf4"
NOTE_STROKE = "#b9b28c"

CHAR_W = 0.545  # Arial average advance, good enough for wrapping decisions


def _wrap(text, width, size, bold=False):
    return text_wrap(text, width, size, bold)


class Svg:
    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.parts = []

    def add(self, chunk):
        self.parts.append(chunk)

    def rect(self, x, y, w, h, fill="none", stroke=INK, sw=1.2, rx=0, dash=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                 f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{extra}/>')

    def line(self, x1, y1, x2, y2, stroke=INK, sw=1.2, dash=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{extra}/>')

    def path(self, d, stroke=INK, sw=1.4, fill="none", dash=None, marker=None):
        extra = ""
        if dash:
            extra += f' stroke-dasharray="{dash}"'
        if marker:
            extra += f' marker-end="url(#{marker})"'
        self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
                 f'stroke-linejoin="round"{extra}/>')

    def circle(self, cx, cy, r, fill="none", stroke=INK, sw=1.4):
        self.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"/>')

    def polygon(self, points, fill="none", stroke=INK, sw=1.4):
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self.add(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(self, x, y, lines, size=12, weight=500, anchor="middle", fill=INK, rotate=None):
        if isinstance(lines, str):
            lines = [lines]
        # A rotation applied directly to <text> is dropped by some SVG
        # rasterisers (PyMuPDF among them); a wrapping <g> is handled correctly.
        open_tag = f'<g transform="rotate({rotate} {x:.1f} {y:.1f})">' if rotate is not None else ""
        close_tag = "</g>" if rotate is not None else ""
        if len(lines) == 1:
            self.add(f'{open_tag}<text x="{x:.1f}" y="{y:.1f}" '
                     f'font-family="Arial,DejaVu Sans,sans-serif" '
                     f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" '
                     f'fill="{fill}">{escape(str(lines[0]))}</text>{close_tag}')
            return
        spans = "".join(
            f'<tspan x="{x:.1f}" dy="{0 if i == 0 else size * 1.22:.1f}">{escape(str(line))}</tspan>'
            for i, line in enumerate(lines))
        self.add(f'{open_tag}<text x="{x:.1f}" y="{y:.1f}" '
                 f'font-family="Arial,DejaVu Sans,sans-serif" '
                 f'font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" '
                 f'fill="{fill}">{spans}</text>{close_tag}')

    def block(self, cx, cy, text, width, size=12, weight=500, fill=INK,
              anchor="middle", height=None):
        if height is not None:
            size, lines = fit_font(text, width, height, bold=weight >= 600)
        else:
            lines = _wrap(text, width, size, weight >= 600)
        total = (len(lines) - 1) * size * 1.22
        top = cy - total / 2
        self.text(cx, top + size * 0.36, lines, size, weight, anchor, fill)

    def render(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width:.0f}" '
                f'height="{self.height:.0f}" viewBox="0 0 {self.width:.0f} {self.height:.0f}">'
                + "".join(self.parts) + "</svg>")


def render_svg(ctx) -> str:
    style = ctx["style"]
    width, height = ctx["canvas"]
    s = Svg(width, height)
    s.rect(0, 0, width, height, fill="#ffffff", stroke="none", sw=0)

    title = ctx["process"]["name"]
    s.text(style["margin_x"], 34, title, 18, 700, "start", INK)

    # pools and lanes
    for pool in ctx["pools"]:
        s.rect(pool["x"], pool["y"], pool["width"], pool["height"],
               POOL_FILL, RULE, 1.4)
        band = style["pool_label_band"]
        s.rect(pool["x"], pool["y"], band, pool["height"], BAND_FILL, RULE, 1.2)
        cx = pool["x"] + band / 2
        s.text(cx, pool["y"] + pool["height"] / 2, pool["name"], 12, 700, "middle", INK, rotate=-90)
        for lane in pool["lanes"]:
            s.rect(lane["x"] + band, lane["y"], lane["width"] - band, lane["height"],
                   LANE_FILL, RULE, 1.0)
            lb = style["lane_label_band"]
            s.rect(lane["x"] + band, lane["y"], lb, lane["height"], "#fafcfe", RULE, 1.0)
            s.text(lane["x"] + band + lb / 2, lane["y"] + lane["height"] / 2,
                   lane["name"], 11.5, 600, "middle", "#39566b", rotate=-90)

    # associations behind everything
    for d in ctx["data_objects"]:
        if d.get("attach_to"):
            node = ctx["node_by_id"][d["attach_to"]]
            s.line(node["x"] + node["width"], node["y"] + node["height"] / 2,
                   d["x"], d["y"] + d["height"] / 2, "#8d8459", 1.2, "6 4")
    for a in ctx["annotations"]:
        if a.get("target"):
            node = ctx["node_by_id"][a["target"]]
            anchor = a.get("anchor", "below")
            if anchor == "right":
                x1, y1 = node["x"] + node["width"], node["y"] + node["height"] / 2
                x2, y2 = a["x"] - 3, a["y"] + a["height"] / 2
            elif anchor == "left":
                x1, y1 = node["x"], node["y"] + node["height"] / 2
                x2, y2 = a["x"] + a["width"] + 3, a["y"] + a["height"] / 2
            else:
                x1, y1 = node["x"] + node["width"] / 2, node["y"] + node["height"]
                x2, y2 = a["x"] + a["width"] / 2, a["y"] - 3
            s.line(x1, y1, x2, y2, "#9d8f5e", 1.3, "5 3")

    obstacles = _obstacles(ctx)

    # flows
    for flow in ctx["flows"]:
        pts = flow["waypoints"]
        if len(pts) < 2:
            continue
        d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        if flow["type"] == "sequence":
            s.path(d, SEQ, 1.5, "none", None, None)
            _arrowhead(s, pts[-2], pts[-1], SEQ, filled=True)
        else:
            s.path(d, MSG, 1.4, "none", "7 5", None)
            _arrowhead(s, pts[-2], pts[-1], MSG, filled=False)
        if flow["name"]:
            _flow_label(s, flow, obstacles)

    # nodes
    for node in ctx["nodes"]:
        _draw_node(s, node, style)

    # artifacts
    for d in ctx["data_objects"]:
        _draw_data_object(s, d)
    for a in ctx["annotations"]:
        _draw_annotation(s, a)
    return s.render()


def _arrowhead(s, a, b, colour, filled=True, length=9.5, width=4.4):
    """Draw an explicit arrowhead so every renderer shows it (markers do not survive all SVG engines)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    norm = (dx * dx + dy * dy) ** 0.5
    if norm < 0.01:
        return
    ux, uy = dx / norm, dy / norm
    px, py = -uy, ux
    bx, by = b[0] - ux * length, b[1] - uy * length
    if filled:
        s.polygon([(b[0], b[1]),
                   (bx + px * width, by + py * width),
                   (bx - px * width, by - py * width)], colour, colour, 1.0)
    else:
        s.line(b[0], b[1], bx + px * width, by + py * width, colour, 1.3)
        s.line(b[0], b[1], bx - px * width, by - py * width, colour, 1.3)


def _flow_label(s, flow, obstacles=()):
    pts = flow["waypoints"]
    w = max(30, text_width(flow["name"], 10.5, True) + 14)
    candidates = sorted(zip(pts, pts[1:]),
                        key=lambda ab: -(abs(ab[0][0] - ab[1][0]) + abs(ab[0][1] - ab[1][1])))
    mx = my = None
    for a, b in candidates:
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 40:
            continue
        cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if abs(a[1] - b[1]) < 0.5:
            cy -= 12          # above a horizontal run
        else:
            cx += w / 2 + 8   # beside a vertical run
        box = (cx - w / 2 - 2, cy - 11, cx + w / 2 + 2, cy + 11)
        if any(_hits(box, ob) for ob in obstacles):
            continue
        mx, my = cx, cy
        break
    if mx is None:
        a, b = candidates[0]
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    s.rect(mx - w / 2, my - 9, w, 18, "#ffffff", "#c8d6e0", 0.8, rx=4)
    s.text(mx, my + 4, flow["name"], 10.5, 600, "middle", "#25455c")


def _hits(box, other):
    return not (box[2] <= other[0] or other[2] <= box[0] or box[3] <= other[1] or other[3] <= box[1])


def _obstacles(ctx):
    out = [(n["x"], n["y"], n["x"] + n["width"], n["y"] + n["height"]) for n in ctx["nodes"]]
    out += [(d["x"], d["y"], d["x"] + d["width"], d["y"] + d["height"]) for d in ctx["data_objects"]]
    out += [(a["x"], a["y"], a["x"] + a["width"], a["y"] + a["height"]) for a in ctx["annotations"]]
    return out


def _draw_node(s, node, style):
    x, y, w, h = node["x"], node["y"], node["width"], node["height"]
    if node["kind"] == "event":
        _draw_event(s, node)
        return
    if node["kind"] == "gateway":
        _draw_gateway(s, node)
        return
    stroke = TASK_STROKE
    sw = 1.6
    if node["type"] == "callActivity":
        sw = 3.0
    s.rect(x, y, w, h, TASK_FILL, stroke, sw, rx=8)
    marker = node.get("marker")
    if marker:
        _activity_marker(s, marker, x + 13, y + 14)
    avail_h = h - (22 if marker else 12)
    s.block(x + w / 2, y + (16 if marker else 0) + avail_h / 2, node["name"],
            w - 16, 11.5, 500, height=avail_h)
    if node["loop"]:
        s.path(f"M {x + w - 16},{y + h - 12} a 6,6 0 1 1 8,-4", "#5b7c92", 1.1, marker=None)
    if node["type"] == "subProcess":
        s.rect(x + w / 2 - 9, y + h - 17, 18, 13, "#ffffff", stroke, 1.2, rx=2)
        s.line(x + w / 2, y + h - 10.5, x + w / 2 + 0.01, y + h - 10.5, stroke, 1.6)
        s.line(x + w / 2 - 4, y + h - 10.5, x + w / 2 + 4, y + h - 10.5, stroke, 1.4)
        s.line(x + w / 2, y + h - 14.5, x + w / 2, y + h - 6.5, stroke, 1.4)


def _activity_marker(s, marker, x, y):
    c = "#5b7c92"
    if marker == "user":
        s.circle(x + 5, y - 1, 3.4, "none", c, 1.1)
        s.path(f"M {x - 0.5},{y + 8} a 5.5,5.5 0 0 1 11,0", c, 1.1)
    elif marker == "service":
        s.circle(x + 5, y + 3, 3.2, "none", c, 1.1)
        for dx, dy in ((0, -6), (0, 6), (-6, 0), (6, 0)):
            s.line(x + 5 + dx * 0.55, y + 3 + dy * 0.55, x + 5 + dx, y + 3 + dy, c, 1.1)
    elif marker == "manual":
        s.path(f"M {x},{y + 7} l 0,-5 q 0,-2 2,-2 l 7,0 q 2,0 2,2 l 0,5", c, 1.1)
        s.line(x, y + 7, x + 11, y + 7, c, 1.1)
    elif marker == "script":
        s.rect(x - 1, y - 4, 11, 13, "none", c, 1.0, rx=1)
        for i in range(3):
            s.line(x + 1.5, y - 1 + i * 3.5, x + 7.5, y - 1 + i * 3.5, c, 0.9)
    elif marker == "rule":
        s.rect(x - 1, y - 4, 11, 13, "none", c, 1.0, rx=1)
        s.line(x - 1, y + 0.5, x + 10, y + 0.5, c, 0.9)
        s.line(x + 3.5, y + 0.5, x + 3.5, y + 9, c, 0.9)
    elif marker in ("send", "receive"):
        s.rect(x - 1, y - 3, 12, 9, "#ffffff" if marker == "receive" else c, c, 1.0)
        s.path(f"M {x - 1},{y - 3} l 6,5 l 6,-5", c if marker == "receive" else "#ffffff", 0.9)
    elif marker == "call":
        s.rect(x - 1, y - 4, 11, 12, "none", c, 2.0, rx=1)


def _draw_gateway(s, node):
    x, y, w, h = node["x"], node["y"], node["width"], node["height"]
    cx, cy = x + w / 2, y + h / 2
    s.polygon([(cx, y), (x + w, cy), (cx, y + h), (x, cy)], "#ffffff", GATE_STROKE, 1.8)
    r = min(w, h) * 0.22
    marker = node["marker"]
    if marker == "x":
        s.line(cx - r, cy - r, cx + r, cy + r, GATE_STROKE, 2.0)
        s.line(cx + r, cy - r, cx - r, cy + r, GATE_STROKE, 2.0)
    elif marker == "+":
        s.line(cx - r, cy, cx + r, cy, GATE_STROKE, 2.2)
        s.line(cx, cy - r, cx, cy + r, GATE_STROKE, 2.2)
    elif marker == "o":
        s.circle(cx, cy, r, "none", GATE_STROKE, 2.0)
    elif marker == "pentagon":
        s.circle(cx, cy, r, "none", GATE_STROKE, 1.8)
        s.polygon([(cx, cy - r), (cx + r, cy - r * 0.3), (cx + r * 0.6, cy + r),
                   (cx - r * 0.6, cy + r), (cx - r, cy - r * 0.3)], "none", GATE_STROKE, 1.2)
    elif marker == "asterisk":
        s.line(cx - r, cy, cx + r, cy, GATE_STROKE, 1.8)
        s.line(cx, cy - r, cx, cy + r, GATE_STROKE, 1.8)
        s.line(cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7, GATE_STROKE, 1.6)
        s.line(cx + r * 0.7, cy - r * 0.7, cx - r * 0.7, cy + r * 0.7, GATE_STROKE, 1.6)
    if node["name"]:
        s.block(cx, y + h + 14, node["name"], max(w * 2.4, 150), 10.5, 600)


def _draw_event(s, node):
    x, y, w, h = node["x"], node["y"], node["width"], node["height"]
    cx, cy = x + w / 2, y + h / 2
    r = min(w, h) / 2
    is_start = node["type"] == "startEvent"
    is_end = node["type"] == "endEvent"
    stroke = START_STROKE if is_start else END_STROKE if is_end else GATE_STROKE
    sw = 3.0 if is_end else 1.8
    s.circle(cx, cy, r, "#ffffff", stroke, sw)
    if node["type"] == "intermediateCatchEvent":
        s.circle(cx, cy, r - 3.5, "none", stroke, 1.4)
    if node["type"] == "intermediateThrowEvent":
        s.circle(cx, cy, r - 3.5, "none", stroke, 1.4)
    _event_marker(s, node["event"], cx, cy, r * 0.52, stroke)
    if node["name"]:
        s.block(cx, y + h + 15, node["name"], 150, 10.5, 600, stroke)


def _event_marker(s, event, cx, cy, r, stroke):
    if event == "none":
        return
    if event == "message":
        s.rect(cx - r, cy - r * 0.7, r * 2, r * 1.4, "#ffffff", stroke, 1.1)
        s.path(f"M {cx - r},{cy - r * 0.7} l {r},{r * 0.8} l {r},{-r * 0.8}", stroke, 1.0)
    elif event == "timer":
        s.circle(cx, cy, r, "none", stroke, 1.1)
        s.line(cx, cy, cx, cy - r * 0.62, stroke, 1.0)
        s.line(cx, cy, cx + r * 0.5, cy + r * 0.28, stroke, 1.0)
    elif event == "signal":
        s.polygon([(cx, cy - r), (cx + r, cy + r * 0.75), (cx - r, cy + r * 0.75)], "#ffffff", stroke, 1.1)
    elif event == "error":
        s.path(f"M {cx - r * 0.7},{cy - r} l {r * 0.75},{r * 0.95} l {-r * 0.45},0 "
               f"l {r * 0.8},{r * 1.05} l {-r * 0.35},{-r * 0.95} l {r * 0.45},0 z",
               stroke, 1.0, "#ffffff")
    elif event == "terminate":
        s.circle(cx, cy, r, stroke, stroke, 1.0)
    elif event == "conditional":
        s.rect(cx - r * 0.85, cy - r * 0.9, r * 1.7, r * 1.8, "#ffffff", stroke, 1.0)
        for i in range(3):
            s.line(cx - r * 0.55, cy - r * 0.45 + i * r * 0.45,
                   cx + r * 0.55, cy - r * 0.45 + i * r * 0.45, stroke, 0.9)
    elif event == "escalation":
        s.path(f"M {cx},{cy - r} l {r * 0.85},{r * 0.9} l {-r * 0.45},0 l 0,{r * 0.55} "
               f"l {-r * 0.8},0 l 0,{-r * 0.55} l {-r * 0.45},0 z", stroke, 1.0, "#ffffff")


def _draw_data_object(s, d):
    x, y, w, h = d["x"], d["y"], d["width"], d["height"]
    fold = 10
    s.add(f'<path d="M {x:.1f},{y:.1f} h {w - fold:.1f} l {fold},{fold} v {h - fold:.1f} '
          f'h {-w:.1f} z" fill="{DATA_FILL}" stroke="{DATA_STROKE}" stroke-width="1.1"/>')
    s.line(x + w - fold, y, x + w - fold, y + fold, DATA_STROKE, 1.0)
    s.line(x + w - fold, y + fold, x + w, y + fold, DATA_STROKE, 1.0)
    if d["name"]:
        s.text(x + w / 2, y + h + 12, _wrap(d["name"], 150, 9.5), 9.5, 500, "middle", "#5b6b3f")


def _draw_annotation(s, a):
    """BPMN Text Annotation: an open left bracket, not a closed box."""
    x, y, w, h = a["x"], a["y"], a["width"], a["height"]
    arm = min(22, w * 0.25)
    s.path(f"M {x + arm:.1f},{y:.1f} L {x:.1f},{y:.1f} L {x:.1f},{y + h:.1f} "
           f"L {x + arm:.1f},{y + h:.1f}", NOTE_STROKE, 1.2)
    s.block(x + arm + (w - arm) / 2, y + h / 2, a["text"], w - arm - 10, 10.5, 400,
            "#3b3b26", height=h - 8)
