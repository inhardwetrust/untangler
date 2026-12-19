# pcbfile.py
#
# A Board from a .kicad_pcb file (KiCad 7..9 s-expressions) and the netclasses
# from the .kicad_pro beside it. No KiCad needed: the checks use this.
#
# Pad positions in the file are relative to the footprint; the pad's angle in
# the file is absolute. A footprint on the back already has its pads mirrored
# in the file, so the same rotation applies on both sides.

import fnmatch
import json
import math
import os
import re

from model.board import (Board, Footprint, Layer, NetClass, Pad, Track, Via, arc_points, circle_points, layer_order,
                         rect_points)

_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))')


def parse_sexpr(text):
    """Nested lists; strings stay str (quoted ones unescaped), atoms stay str."""
    stack = [[]]
    pos, n = 0, len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                break
            raise ValueError(f"bad s-expression at {pos}")
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            done = stack.pop()
            stack[-1].append(done)
        elif m.group(3) is not None:
            stack[-1].append(m.group(3).replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(m.group(4))
    return stack[0][0] if stack[0] else []


def _kids(node, name):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == name]


def _kid(node, name):
    for c in node[1:]:
        if isinstance(c, list) and c and c[0] == name:
            return c
    return None


def _xy(node, name):
    k = _kid(node, name)
    return (float(k[1]), float(k[2])) if k else None


def _net_name(node, numbered):
    """(net 12 "name") | (net 12) | (net "name") -> the name."""
    k = _kid(node, "net")
    if not k or len(k) < 2:
        return ""
    if len(k) >= 3:
        return k[2]
    v = k[1]
    return numbered.get(v, v) if re.fullmatch(r"\d+", v) else v


def _layers(node):
    k = _kid(node, "layers")
    return [x for x in k[1:] if isinstance(x, str)] if k else []


def _copper(names, copper_layers):
    out = []
    for n in names:
        if n in ("*.Cu", "F&B.Cu"):
            out += copper_layers if n == "*.Cu" else ["F.Cu", "B.Cu"]
        elif n.endswith(".Cu"):
            out.append(n)
    return tuple(dict.fromkeys(out))


def _rgb(text):
    """'rgb(40, 170, 60)' / 'rgba(r, g, b, a)' -> (r, g, b) or None (alpha 0 = no color)."""
    m = re.match(r"rgba?\(([^)]*)\)", text or "")
    if not m:
        return None
    v = [float(x) for x in m.group(1).split(",")]
    if len(v) == 4 and v[3] == 0:
        return None
    return tuple(int(round(c)) for c in v[:3])


def read_min_clearance(pro_path):
    """mm: Board Setup > Constraints > minimum clearance from a .kicad_pro; 0 if unknown."""
    try:
        with open(pro_path, encoding="utf-8") as f:
            v = json.load(f)["board"]["design_settings"]["rules"].get("min_clearance", 0.0)
        return float(v) if isinstance(v, (int, float)) else 0.0
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def read_netclasses(pro_path, nets):
    """(netclasses, net -> class) from a .kicad_pro; first matching pattern wins."""
    classes, assign = {"Default": NetClass("Default")}, {}
    try:
        with open(pro_path, encoding="utf-8") as f:
            ns = json.load(f).get("net_settings", {})
    except (OSError, ValueError):
        return classes, assign
    for c in ns.get("classes", []):
        cl = c.get("clearance")
        classes[c["name"]] = NetClass(c["name"], _rgb(c.get("pcb_color")),
                                      float(cl) if isinstance(cl, (int, float)) else None)
    explicit = ns.get("netclass_assignments") or {}
    patterns = ns.get("netclass_patterns") or []
    for net in nets:
        if net in explicit:
            v = explicit[net]
            assign[net] = v[0] if isinstance(v, list) else v
            continue
        for p in patterns:
            if fnmatch.fnmatchcase(net, p["pattern"]):
                assign[net] = p["netclass"]
                break
    return classes, assign


def _local_clearance(node):
    """mm: a footprint's or a pad's (clearance x); None when absent or 0 (KiCad: 0 = not set)."""
    k = _kid(node, "clearance")
    try:
        v = float(k[1]) if k else 0.0
    except (ValueError, IndexError):
        v = 0.0
    return v if v > 0 else None


def _outline(root):
    """The board's own Edge.Cuts shapes (gr_line / gr_arc / gr_rect / gr_circle / gr_poly) as polylines."""
    out = []
    for kind in ("gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly"):
        for n in _kids(root, kind):
            if (_kid(n, "layer") or ["", ""])[1] != "Edge.Cuts":
                continue
            if kind == "gr_line":
                out.append([_xy(n, "start"), _xy(n, "end")])
            elif kind == "gr_arc":
                out.append(arc_points(_xy(n, "start"), _xy(n, "mid"), _xy(n, "end"), 16))
            elif kind == "gr_rect":
                out.append(rect_points(*_xy(n, "start"), *_xy(n, "end")))
            elif kind == "gr_circle":
                (cx, cy), (ex, ey) = _xy(n, "center"), _xy(n, "end")
                out.append(circle_points(cx, cy, math.hypot(ex - cx, ey - cy)))
            else:
                pts = []
                for k in (_kid(n, "pts") or [])[1:]:
                    if isinstance(k, list) and k[0] == "xy":
                        pts.append((float(k[1]), float(k[2])))
                    elif isinstance(k, list) and k[0] == "arc":
                        pts += arc_points(_xy(k, "start"), _xy(k, "mid"), _xy(k, "end"), 16)
                if pts:
                    out.append(pts + [pts[0]])
    return out


def load_pcb(path, pro_path=None):
    with open(path, encoding="utf-8") as f:
        root = parse_sexpr(f.read())
    board = Board(source=os.path.abspath(path), project_dir=os.path.dirname(os.path.abspath(path)),
                  name=os.path.splitext(os.path.basename(path))[0])
    numbered = {k[1]: k[2] for k in _kids(root, "net") if len(k) >= 3}
    layers_node = _kid(root, "layers")
    copper_layers = [l[1] for l in layers_node[1:] if isinstance(l, list) and len(l) > 1
                     and isinstance(l[1], str) and l[1].endswith(".Cu")] if layers_node else ["F.Cu", "B.Cu"]
    for fpn in _kids(root, "footprint"):
        at = _kid(fpn, "at")
        fx, fy = float(at[1]), float(at[2])
        fa = float(at[3]) if len(at) > 3 else 0.0
        ref = value = ""
        for p in _kids(fpn, "property"):
            if p[1] == "Reference":
                ref = p[2]
            elif p[1] == "Value":
                value = p[2]
        for t in _kids(fpn, "fp_text"):
            if t[1] == "reference" and not ref:
                ref = t[2]
            elif t[1] == "value" and not value:
                value = t[2]
        side = "B" if (_kid(fpn, "layer") or ["", "F.Cu"])[1].startswith("B.") else "F"
        fp = Footprint(ref, value, fx, fy, fa, side)
        fcl = _local_clearance(fpn)                 # the footprint's own clearance override
        c, s = math.cos(math.radians(fa)), math.sin(math.radians(fa))
        for pn in _kids(fpn, "pad"):
            pat = _kid(pn, "at")
            px, py = float(pat[1]), float(pat[2])
            pa = float(pat[3]) if len(pat) > 3 else 0.0
            size = _kid(pn, "size")
            sx, sy = (float(size[1]), float(size[2])) if size else (0.0, 0.0)
            pcl = _local_clearance(pn)
            rr = _kid(pn, "roundrect_rratio")
            fp.pads.append(Pad(ref, pn[1], fx + px * c + py * s, fy - px * s + py * c, sx, sy, pa,
                               pn[3] if len(pn) > 3 and isinstance(pn[3], str) else "rect",
                               _copper(_layers(pn), copper_layers), _net_name(pn, numbered),
                               str(_kid(pn, "pinfunction")[1]) if _kid(pn, "pinfunction") else "",
                               rratio=float(rr[1]) if rr else 0.25,
                               clearance=pcl if pcl is not None else fcl,
                               clearance_from="pad" if pcl is not None else "footprint" if fcl is not None else ""))
        if ref:
            board.footprints[ref] = fp
    for sn in _kids(root, "segment"):
        (x0, y0), (x1, y1) = _xy(sn, "start"), _xy(sn, "end")
        board.tracks.append(Track(x0, y0, x1, y1, float(_kid(sn, "width")[1]), _kid(sn, "layer")[1],
                                  _net_name(sn, numbered)))
    for an in _kids(root, "arc"):
        pts = arc_points(_xy(an, "start"), _xy(an, "mid"), _xy(an, "end"))
        w, L, net = float(_kid(an, "width")[1]), _kid(an, "layer")[1], _net_name(an, numbered)
        board.tracks += [Track(*pts[i], *pts[i + 1], w, L, net) for i in range(len(pts) - 1)]
    for vn in _kids(root, "via"):
        x, y = _xy(vn, "at")
        board.vias.append(Via(x, y, float(_kid(vn, "size")[1]), _net_name(vn, numbered)))
    board.outline = _outline(root)
    if layers_node:
        for l in layers_node[1:]:
            if isinstance(l, list) and len(l) >= 3 and isinstance(l[1], str):
                user = l[3] if len(l) > 3 and isinstance(l[3], str) else ""
                board.layers.append(Layer(l[1], user, "copper" if l[1].endswith(".Cu") else "tech"))
        board.layers.sort(key=lambda L: layer_order(L.name))
    nets = {p.net for fp in board.footprints.values() for p in fp.pads} | {t.net for t in board.tracks}
    pro = pro_path or os.path.splitext(path)[0] + ".kicad_pro"
    board.netclasses, board.net_class = read_netclasses(pro, sorted(n for n in nets if n))
    board.min_clearance = read_min_clearance(pro)
    return board
