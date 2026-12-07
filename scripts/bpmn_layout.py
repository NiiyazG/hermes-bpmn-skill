"""Deterministic layered layout plus orthogonal obstacle-avoiding routing.

Layout: columns come from the longest path inside each Pool, rows from the Lane
a node belongs to. Routing: A* over a sparse orthogonal grid built from node
edges and lane borders, with turn penalties so the result reads as a diagram
rather than a staircase.
"""
from __future__ import annotations

import heapq

from bpmn_text import longest_word, text_width, wrap as text_wrap

PAD = 14          # clearance between a route and a node rectangle
TURN_COST = 34    # cost of a 90 degree bend
LANE_CROSS_COST = 6
POOL_CROSS_COST = 40


def _rank_nodes(ctx):
    """Longest-path rank per node; back edges found by DFS are ignored."""
    nodes = ctx["node_by_id"]
    seq = [f for f in ctx["flows"] if f["type"] == "sequence"]
    out = {n: [] for n in nodes}
    for f in seq:
        out[f["source"]].append(f["target"])

    back = set()
    state = {n: 0 for n in nodes}  # 0 new, 1 open, 2 done
    for root in [n for n in nodes if nodes[n]["type"] == "startEvent"] or list(nodes):
        if state[root]:
            continue
        stack = [(root, iter(out[root]))]
        state[root] = 1
        while stack:
            cur, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[cur] = 2
                stack.pop()
                continue
            if state[nxt] == 1:
                back.add((cur, nxt))
            elif state[nxt] == 0:
                state[nxt] = 1
                stack.append((nxt, iter(out[nxt])))

    preds = {n: [] for n in nodes}
    for f in seq:
        if (f["source"], f["target"]) in back:
            continue
        preds[f["target"]].append(f["source"])

    rank = {n: 0 for n in nodes}
    indeg = {n: len(preds[n]) for n in nodes}
    queue = [n for n in nodes if indeg[n] == 0]
    order = []
    while queue:
        cur = queue.pop(0)
        order.append(cur)
        for f in seq:
            if f["source"] == cur and (cur, f["target"]) not in back:
                rank[f["target"]] = max(rank[f["target"]], rank[cur] + 1)
                indeg[f["target"]] -= 1
                if indeg[f["target"]] == 0:
                    queue.append(f["target"])
    # nodes trapped in a cycle keep the rank they reached
    return rank


def _fit_task_width(node, style, size=11.5, max_lines=3, cap=330):
    base = style["task_width"]
    name = node["name"]
    widest_word = longest_word(name, size)
    width = max(base, widest_word + 22)
    while width <= cap:
        lines = text_wrap(name, width - 16, size)
        if len(lines) <= max_lines:
            return width
        width += 10
    return cap


def layout(ctx):
    """Attach x/y/width/height to every node and geometry to pools and lanes."""
    style = ctx["style"]
    nodes = ctx["nodes"]
    rank = _rank_nodes(ctx)

    if style.get("auto_layout", True):
        for n in nodes:
            n.pop("x", None)
            n.pop("y", None)
        for f in ctx["flows"]:
            f["waypoints"] = []

    for n in nodes:
        if n["kind"] == "gateway":
            n.setdefault("width", style["gateway_size"])
            n.setdefault("height", style["gateway_size"])
        elif n["kind"] == "event":
            n.setdefault("width", style["event_size"])
            n.setdefault("height", style["event_size"])
        else:
            # ширина задачи считается по реальной метрике текста: подпись не
            # должна упираться в рамку и обрезаться
            n["width"] = _fit_task_width(n, style)
            n.setdefault("height", style["task_height"])

    # column geometry
    columns = {}
    for n in nodes:
        columns.setdefault(rank[n["id"]], []).append(n)
    col_w = {r: max(n["width"] for n in group) for r, group in columns.items()}
    col_x = {}
    x = style["margin_x"] + style["pool_label_band"] + style["lane_label_band"] + 80
    for r in sorted(col_w):
        col_x[r] = x
        x += col_w[r] + style["column_gap"]
    content_right = x - style["column_gap"]
    total_w = content_right + style["margin_x"] - style["margin_x"]

    # lane height: fit the tallest lane stack
    lane_heights = {}
    for pool in ctx["pools"]:
        for lane in pool["lanes"]:
            stack = 0.0
            for n in lane["nodes"]:
                stack += n["height"] + style["row_gap"]
            need = stack + style["row_gap"] + 8
            lane_heights[lane["id"]] = max(style["lane_height"], need)

    y = style["margin_y"]
    for pool in ctx["pools"]:
        pool_h = sum(lane_heights[l["id"]] for l in pool["lanes"]) or style["lane_height"]
        pool["x"] = style["margin_x"]
        pool["y"] = y
        pool["width"] = total_w
        pool["height"] = pool_h
        lane_y = y
        for lane in pool["lanes"]:
            lane["x"] = style["margin_x"]
            lane["y"] = lane_y
            lane["width"] = total_w
            lane["height"] = lane_heights[lane["id"]]
            lane_y += lane["height"]
        y += pool_h + style["pool_gap"]

    canvas_w = style["margin_x"] * 2 + total_w
    canvas_h = y - style["pool_gap"] + style["margin_y"]

    # place nodes
    for pool in ctx["pools"]:
        for lane in pool["lanes"]:
            group = sorted(lane["nodes"], key=lambda n: (rank[n["id"]], n["name"]))
            if not group:
                continue
            free_top = lane["y"] + 10
            free_bottom = lane["y"] + lane["height"] - 10
            heights = sum(n["height"] for n in group)
            gap = (free_bottom - free_top - heights) / max(1, len(group) - 1) if len(group) > 1 else 0
            gap = max(style["row_gap"], gap) if len(group) > 1 else 0
            cy = free_top
            for n in group:
                if "x" not in n:
                    n["x"] = col_x[rank[n["id"]]] + (col_w[rank[n["id"]]] - n["width"]) / 2
                if "y" not in n:
                    n["y"] = cy
                    cy += n["height"] + gap

    ctx["rank"] = rank
    ctx["canvas"] = (canvas_w, canvas_h)
    return ctx


def _inflate(node, pad=PAD):
    return (node["x"] - pad, node["y"] - pad,
            node["x"] + node["width"] + pad, node["y"] + node["height"] + pad)


def _seg_hits(a, b, rect):
    x1, y1 = a
    x2, y2 = b
    l, t, r, btm = rect
    if abs(y1 - y2) < 0.01:
        if not (t < y1 < btm):
            return False
        lo, hi = sorted((x1, x2))
        return max(lo, l) < min(hi, r) - 0.01
    if abs(x1 - x2) < 0.01:
        if not (l < x1 < r):
            return False
        lo, hi = sorted((y1, y2))
        return max(lo, t) < min(hi, btm) - 0.01
    return True


def _port(node, side, offset=0.0):
    # clamp the offset to the side length, otherwise a small event gets a port
    # outside its own shape and the arrow ends off-boundary
    if side in ("L", "R"):
        limit = max(0.0, node["height"] / 2 - 6)
        offset = max(-limit, min(limit, offset))
        x = node["x"] if side == "L" else node["x"] + node["width"]
        return (x, node["y"] + node["height"] / 2 + offset)
    limit = max(0.0, node["width"] / 2 - 6)
    offset = max(-limit, min(limit, offset))
    y = node["y"] if side == "T" else node["y"] + node["height"]
    return (node["x"] + node["width"] / 2 + offset, y)


def _preferred_sides(src, tgt, flow):
    """Ordered candidate (source side, target side) pairs for a flow."""
    if flow["type"] == "message":
        if tgt["y"] >= src["y"] + src["height"]:
            return [("B", "T"), ("R", "L"), ("L", "R")]
        if tgt["y"] + tgt["height"] <= src["y"]:
            return [("T", "B"), ("R", "L"), ("L", "R")]
        return ([("R", "L"), ("L", "R")] if tgt["x"] >= src["x"]
                else [("L", "R"), ("R", "L")])
    if tgt["x"] >= src["x"] + src["width"] + 4:
        return [("R", "L"), ("B", "T"), ("T", "B")]
    if tgt["y"] + tgt["height"] <= src["y"]:
        return [("T", "B"), ("L", "R"), ("R", "L")]
    if tgt["y"] >= src["y"] + src["height"]:
        return [("B", "T"), ("L", "R"), ("R", "L")]
    return [("L", "R"), ("T", "B"), ("B", "T")]


def _grid_coords(ctx, src, tgt, flow):
    style = ctx["style"]
    nodes = ctx["nodes"]
    pool = ctx["pool_by_id"][src["pool"]]
    xs, ys = set(), set()

    def add_box(n):
        xs.update((n["x"] - PAD, n["x"] + n["width"] + PAD, n["x"] + n["width"] / 2))
        ys.update((n["y"] - PAD, n["y"] + n["height"] + PAD, n["y"] + n["height"] / 2))

    add_box(src)
    add_box(tgt)
    for n in nodes:
        if n["pool"] != src["pool"] and flow["type"] == "sequence":
            continue
        add_box(n)
    for p in ctx["pools"]:
        xs.update((p["x"] + style["pool_label_band"] + style["lane_label_band"] + 16,
                   p["x"] + p["width"] - 16))
        ys.update((p["y"] + 16, p["y"] + p["height"] - 16,
                   p["y"] - style["pool_gap"] / 2, p["y"] + p["height"] + style["pool_gap"] / 2))
        for lane in p["lanes"]:
            ys.update((lane["y"] + 16, lane["y"] + lane["height"] - 16,
                       lane["y"] + lane["height"] / 2))
    lo_x = min(src["x"], tgt["x"]) - 220
    hi_x = max(src["x"] + src["width"], tgt["x"] + tgt["width"]) + 220
    lo_y = min(src["y"], tgt["y"]) - 140
    hi_y = max(src["y"] + src["height"], tgt["y"] + tgt["height"]) + 140
    xs = sorted(v for v in xs if lo_x <= v <= hi_x)
    ys = sorted(v for v in ys if lo_y <= v <= hi_y)
    if not xs:
        xs = [lo_x, hi_x]
    if not ys:
        ys = [lo_y, hi_y]
    return xs, ys


def _offset_candidates():
    return [0.0, 16.0, -16.0, 30.0, -30.0]


def _seg(p1, p2):
    if abs(p1[1] - p2[1]) < 0.01:
        lo, hi = sorted((p1[0], p2[0]))
        return ("h", p1[1], lo, hi)
    lo, hi = sorted((p1[1], p2[1]))
    return ("v", p1[0], lo, hi)


def _conflict(used, p1, p2):
    """(exact overlap, near-parallel crowding) against already routed segments."""
    orient, fixed, lo, hi = _seg(p1, p2)
    exact = near = 0.0
    for o2, f2, lo2, hi2 in used:
        if o2 != orient:
            continue
        overlap = min(hi, hi2) - max(lo, lo2)
        if overlap <= 0:
            continue
        delta = abs(fixed - f2)
        if delta < 0.6:
            exact += overlap
        elif delta < 16:
            near += overlap * (16 - delta) / 16
    return exact, near


def _overlap_len(used, p1, p2):
    return _conflict(used, p1, p2)[0]


def _commit(used, port_use, pts, src_id, side_a, tgt_id, side_b):
    for a, b in zip(pts, pts[1:]):
        used.append(_seg(a, b))
    port_use[(src_id, side_a)] = port_use.get((src_id, side_a), 0) + 1
    port_use[(tgt_id, side_b)] = port_use.get((tgt_id, side_b), 0) + 1


def _route(ctx, flow, src, tgt, used, port_use):
    """Try candidate port pairs and keep the route that shares the least geometry.

    Port usage alone is not enough: two flows may legitimately use different
    sides yet still overlap along a corridor, so each candidate route is
    measured against the segments already drawn.
    """
    candidates = []
    for order, (side_a, side_b) in enumerate(_preferred_sides(src, tgt, flow)):
        penalty = (port_use.get((src["id"], side_a), 0) * 40
                   + port_use.get((tgt["id"], side_b), 0) * 40 + order)
        for off_a in _offset_candidates():
            for off_b in _offset_candidates():
                candidates.append((penalty + (abs(off_a) + abs(off_b)) / 8,
                                   side_a, side_b, off_a, off_b))
    candidates.sort(key=lambda c: c[0])

    best = None
    for rank, (_, side_a, side_b, off_a, off_b) in enumerate(candidates[:40]):
        pts = _route_once(ctx, flow, src, tgt, side_a, side_b, off_a, off_b, used)
        if not pts:
            continue
        overlap = sum(_overlap_len(used, a, b) for a, b in zip(pts, pts[1:]))
        score = (round(overlap, 1), rank)
        if best is None or score < best[0]:
            best = (score, pts, side_a, side_b)
        if overlap < 0.5:
            break
    if best is None:
        # Last resort: an L-shaped route that still enters the target
        # perpendicular to the chosen side (a bent entry is a notation error).
        side_a, side_b = _preferred_sides(src, tgt, flow)[0]
        a = _port(src, side_a)
        b = _port(tgt, side_b)
        if side_b in ("L", "R"):
            mid_x = b[0] - 30 if side_b == "L" else b[0] + 30
            return [a, (mid_x, a[1]), (mid_x, b[1]), b]
        mid_y = b[1] - 30 if side_b == "T" else b[1] + 30
        return [a, (a[0], mid_y), (b[0], mid_y), b]
    _, pts, side_a, side_b = best
    _commit(used, port_use, pts, src["id"], side_a, tgt["id"], side_b)
    return pts


def _route_once(ctx, flow, src, tgt, side_a, side_b, off_a, off_b, used):
    style = ctx["style"]
    a = _port(src, side_a, off_a)
    b = _port(tgt, side_b, off_b)
    xs, ys = _grid_coords(ctx, src, tgt, flow)
    for value in (a[0], b[0]):
        if value not in xs:
            xs.append(value)
    for value in (a[1], b[1]):
        if value not in ys:
            ys.append(value)
    xs = sorted(set(xs))
    ys = sorted(set(ys))
    xi = {v: i for i, v in enumerate(xs)}
    yi = {v: i for i, v in enumerate(ys)}

    obstacles = []
    for n in ctx["nodes"]:
        if n["id"] in (src["id"], tgt["id"]):
            continue
        obstacles.append(_inflate(n))
    pool = ctx["pool_by_id"][src["pool"]]
    lane_borders = {round(l["y"], 2) for p in ctx["pools"] for l in p["lanes"]}
    lane_borders |= {round(l["y"] + l["height"], 2) for p in ctx["pools"] for l in p["lanes"]}
    pool_edges = set()
    for p in ctx["pools"]:
        pool_edges |= {round(p["y"], 2), round(p["y"] + p["height"], 2)}

    def inside_pool(pt, p):
        x, y = pt
        return p["x"] + style["pool_label_band"] <= x <= p["x"] + p["width"] and p["y"] <= y <= p["y"] + p["height"]

    def step_ok(p1, p2, first, last):
        for rect in obstacles:
            if _seg_hits(p1, p2, rect):
                return None
        horizontal = abs(p1[1] - p2[1]) < 0.01
        key = round(p1[1] if horizontal else p1[0], 2)
        if key in lane_borders:
            return None
        cost = abs(p1[0] - p2[0]) + abs(p1[1] - p2[1])
        if flow["type"] == "sequence":
            if not inside_pool(p1, pool) or not inside_pool(p2, pool):
                return None
            if horizontal:
                mid = ((p1[0] + p2[0]) / 2, p1[1])
            else:
                mid = (p1[0], (p1[1] + p2[1]) / 2)
            if not inside_pool(mid, pool):
                return None
        else:
            if horizontal and key in pool_edges:
                return None
            # prefer short vertical hops between pools
            for p in ctx["pools"]:
                if p["id"] in (src["pool"], tgt["pool"]):
                    continue
                if inside_pool(((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2), p):
                    cost += POOL_CROSS_COST
        for lane_y in lane_borders:
            if (p1[1] - lane_y) * (p2[1] - lane_y) < 0:
                cost += LANE_CROSS_COST
        if horizontal:
            near = min((abs(p1[1] - ly) for ly in lane_borders), default=99)
            if near < 10:
                cost += 140  # do not let a corridor hug a lane border
        shared, near = _conflict(used, p1, p2)
        if shared:
            cost += 4.0 * shared
        if near:
            cost += 2.2 * near
        return cost

    start = (xi[a[0]], yi[a[1]])
    goal = (xi[b[0]], yi[b[1]])
    # first move must leave the source outward, last move must enter the target
    # perpendicular to the chosen side; anything else draws a bent arrow tip.
    first_dir = {"L": (-1, 0), "R": (1, 0), "T": (0, -1), "B": (0, 1)}[side_a]
    last_dir = {"L": (1, 0), "R": (-1, 0), "T": (0, 1), "B": (0, -1)}[side_b]
    out_dir = 0 if first_dir[1] == 0 else 1
    heap = [(0.0, 0.0, start[0], start[1], out_dir, None)]
    best = {}
    parent = {}
    found = None
    guard = 0
    while heap and guard < 400000:
        guard += 1
        f, g, cx, cy, cdir, prev = heapq.heappop(heap)
        state = (cx, cy, cdir)
        if state in best and best[state] <= g:
            continue
        best[state] = g
        parent[state] = prev
        if (cx, cy) == goal:
            found = state
            break
        for dxi, dyi, ndir in ((1, 0, 0), (-1, 0, 0), (0, 1, 1), (0, -1, 1)):
            nx, ny = cx + dxi, cy + dyi
            if not (0 <= nx < len(xs) and 0 <= ny < len(ys)):
                continue
            if (cx, cy) == start and (dxi, dyi) != first_dir:
                continue
            if (nx, ny) == goal and (dxi, dyi) != last_dir:
                continue
            p1 = (xs[cx], ys[cy])
            p2 = (xs[nx], ys[ny])
            step = step_ok(p1, p2, (cx, cy) == start, (nx, ny) == goal)
            if step is None:
                continue
            extra = 0 if ndir == cdir else TURN_COST
            ng = g + step + extra
            h = abs(xs[nx] - xs[goal[0]]) + abs(ys[ny] - ys[goal[1]])
            key = (nx, ny, ndir)
            if key in best and best[key] <= ng:
                continue
            heapq.heappush(heap, (ng + h, ng, nx, ny, ndir, state))

    if found is None:
        return None

    pts = []
    state = found
    while state is not None:
        pts.append((xs[state[0]], ys[state[1]]))
        state = parent.get(state)
    pts.reverse()
    # force exact ports
    pts[0] = a
    pts[-1] = b
    return _simplify(pts)


def _simplify(pts):
    out = []
    for p in pts:
        if out and abs(out[-1][0] - p[0]) < 0.01 and abs(out[-1][1] - p[1]) < 0.01:
            continue
        out.append(p)
    changed = True
    while changed and len(out) > 2:
        changed = False
        res = [out[0]]
        for i in range(1, len(out) - 1):
            a, b, c = res[-1], out[i], out[i + 1]
            if (abs(a[0] - b[0]) < 0.01 and abs(b[0] - c[0]) < 0.01) or \
               (abs(a[1] - b[1]) < 0.01 and abs(b[1] - c[1]) < 0.01):
                changed = True
                continue
            res.append(b)
        res.append(out[-1])
        out = res
    return out


def route_flows(ctx):
    nodes = ctx["node_by_id"]
    used = []
    port_use = {}
    for f in ctx["flows"]:
        if f["waypoints"]:
            continue
        f["waypoints"] = _route(ctx, f, nodes[f["source"]], nodes[f["target"]], used, port_use)
    return ctx


def place_artifacts(ctx):
    """Attach data objects and annotations to the right of their anchor node."""
    style = ctx["style"]
    nodes = ctx["node_by_id"]
    for d in ctx["data_objects"]:
        anchor = nodes.get(d["attach_to"]) if d["attach_to"] else None
        d["width"], d["height"] = 40, 50
        if anchor:
            d["x"] = anchor["x"] + anchor["width"] + 34
            d["y"] = anchor["y"] + anchor["height"] - d["height"] - 6
        else:
            pool = ctx["pool_by_id"][d["pool"]]
            d["x"] = pool["x"] + pool["width"] - 120
            d["y"] = pool["y"] + pool["height"] - 90
    for a in ctx["annotations"]:
        target = nodes.get(a["target"]) if a["target"] else None
        a["width"] = max(150, min(300, text_width(a["text"], 10.5) + 44))
        a["height"] = 46
        pool = ctx["pool_by_id"][a["pool"]]
        pad = 14
        if target:
            right_x = target["x"] + target["width"] + 34
            fits_right = right_x + a["width"] <= pool["x"] + pool["width"] - pad
            below_y = target["y"] + target["height"] + 14
            fits_below = below_y + a["height"] <= pool["y"] + pool["height"] - pad
            if fits_right:
                a["x"], a["y"] = right_x, target["y"] + target["height"] / 2 - a["height"] / 2
                a["anchor"] = "right"
            elif fits_below:
                a["x"], a["y"] = target["x"], below_y
                a["anchor"] = "below"
            else:
                a["x"] = max(pool["x"] + pad, target["x"] - a["width"] - 34)
                a["y"] = target["y"] + target["height"] / 2 - a["height"] / 2
                a["anchor"] = "left"
        else:
            pool = ctx["pool_by_id"][a["pool"]]
            a["x"] = pool["x"] + 60
            a["y"] = pool["y"] + pool["height"] - 70
    return ctx
