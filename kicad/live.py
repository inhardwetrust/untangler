# live.py
#
# A Board from the running KiCad PCB editor through the IPC API (kipy).
# KiCad 9: Preferences -> Plugins -> Enable KiCad API. Read only here.

import os

from model.board import (Board, Footprint, Layer, NetClass, Pad, Track, Via, arc_points, circle_points, layer_order,
                         rect_points)
from kicad.pcbfile import read_min_clearance

SHAPES = {1: "circle", 2: "rect", 3: "oval", 4: "trapezoid", 5: "roundrect", 6: "chamferedrect", 7: "custom"}


class LiveError(Exception):
    """KiCad is not reachable or has no board open: the text says why."""


def _layer_name(lid):
    from kipy.proto.board.board_types_pb2 import BoardLayer
    try:
        n = BoardLayer.Name(lid)                  # "BL_F_Cu", "BL_In1_Cu"
    except ValueError:
        return str(lid)
    return n[3:].replace("_", ".", 1) if n.startswith("BL_") else n


def _mm(v):
    return v / 1e6


def connect():
    try:
        from kipy import KiCad
        k = KiCad()
        return k.get_board()
    except Exception as error:      # kipy raises its own connection / API errors
        raise LiveError(f"KiCad not reachable or no board open ({type(error).__name__}: {error}). "
                        "Is the PCB editor open and the API enabled (Preferences -> Plugins)?") from None


def same_dir(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def open_board_for(project_dir):
    """The live board if KiCad has this project's board open, else None (KiCad down, another project)."""
    try:
        b = connect()
        return b if same_dir(b.get_project().path, project_dir) else None
    except LiveError:
        return None
    except Exception:
        return None


def _pin_name(pad):
    """The symbol pin's name (KiCad 10 gives it; KiCad 9 not: "")."""
    try:
        return pad.symbol_pin.name or ""
    except Exception:                       # noqa: BLE001 - an older KiCad has no such field
        return ""


def _nm_or_none(v):
    """mm from a clearance in nm; None when not set or 0 (KiCad: 0 = no override)."""
    return _mm(v) if isinstance(v, (int, float)) and v > 0 else None


def _fp_clearance(f):
    """mm: a footprint's own copper clearance override, or None."""
    try:
        ov = f.proto.overrides
        return _nm_or_none(ov.copper_clearance.value_nm) if ov.HasField("copper_clearance") else None
    except Exception:                       # noqa: BLE001 - an older kipy has no overrides
        return None


def _outline(b, L):
    """The board's Edge.Cuts shapes as polylines; a shape kipy cannot describe is left out."""
    out = []
    try:
        shapes = b.get_shapes()
    except Exception:
        return out
    pt = lambda v: (_mm(v.x), _mm(v.y))
    for s in shapes:
        try:
            if L(s.layer) != "Edge.Cuts":
                continue
            kind = type(s).__name__
            if kind == "BoardSegment":
                out.append([pt(s.start), pt(s.end)])
            elif kind == "BoardArc":
                out.append(arc_points(pt(s.start), pt(s.mid), pt(s.end), 16))
            elif kind == "BoardRectangle":
                out.append(rect_points(*pt(s.top_left), *pt(s.bottom_right)))
            elif kind == "BoardCircle":
                (cx, cy), (ex, ey) = pt(s.center), pt(s.radius_point)
                out.append(circle_points(cx, cy, ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5))
            elif kind == "BoardPolygon":
                for poly in s.polygons:
                    pts = []
                    for node in poly.outline:
                        if node.has_point:
                            pts.append(pt(node.point))
                        elif node.has_arc:
                            pts += arc_points(pt(node.arc.start), pt(node.arc.mid), pt(node.arc.end), 16)
                    if pts:
                        out.append(pts + [pts[0]])
        except Exception:
            continue
    return out


def load_live(board=None):
    b = board or connect()
    try:
        proj = b.get_project()
        name = os.path.splitext(b.document.board_filename)[0]
        out = Board(source=f"live: {b.document.board_filename}", project_dir=proj.path, name=name)
        lname = {}

        def L(lid):
            if lid not in lname:
                lname[lid] = _layer_name(lid)
            return lname[lid]
        for f in b.get_footprints():
            ref = f.reference_field.text.value
            fp = Footprint(ref, f.value_field.text.value, _mm(f.position.x), _mm(f.position.y),
                           f.orientation.degrees, "B" if L(f.layer).startswith("B.") else "F")
            fcl = _fp_clearance(f)
            for p in f.definition.pads:
                ps = p.padstack
                cl = ps.copper_layers[0] if ps.copper_layers else None
                sx, sy = (_mm(cl.size.x), _mm(cl.size.y)) if cl else (0.0, 0.0)
                layers = tuple(n for n in (L(i) for i in ps.layers) if n.endswith(".Cu"))
                pcl = _nm_or_none(getattr(p, "copper_clearance_override", None))
                rr = getattr(cl, "corner_rounding_ratio", None) if cl else None
                fp.pads.append(Pad(ref, p.number, _mm(p.position.x), _mm(p.position.y), sx, sy,
                                   ps.angle.degrees, SHAPES.get(cl.shape if cl else 0, "rect"), layers, p.net.name,
                                   _pin_name(p), rratio=float(rr) if rr else 0.25,
                                   clearance=pcl if pcl is not None else fcl,
                                   clearance_from="pad" if pcl is not None else "footprint" if fcl is not None else ""))
            out.footprints[ref] = fp
        for t in b.get_tracks():
            net, w, lay = t.net.name, _mm(t.width), L(t.layer)
            if hasattr(t, "mid"):
                pts = arc_points((_mm(t.start.x), _mm(t.start.y)), (_mm(t.mid.x), _mm(t.mid.y)),
                                 (_mm(t.end.x), _mm(t.end.y)))
                out.tracks += [Track(*pts[i], *pts[i + 1], w, lay, net) for i in range(len(pts) - 1)]
            else:
                out.tracks.append(Track(_mm(t.start.x), _mm(t.start.y), _mm(t.end.x), _mm(t.end.y), w, lay, net))
        for v in b.get_vias():
            out.vias.append(Via(_mm(v.position.x), _mm(v.position.y), _mm(v.diameter), v.net.name))
        out.outline = _outline(b, L)
        for lid in b.get_enabled_layers():
            name = L(lid)
            try:
                user = b.get_layer_name(lid)
            except Exception:
                user = ""
            out.layers.append(Layer(name, "" if user == name else user, "copper" if name.endswith(".Cu") else "tech"))
        out.layers.sort(key=lambda x: layer_order(x.name))
        for c in proj.get_net_classes():
            col = c.board_color
            rgb = None if col is None or col.alpha == 0 else (round(col.red * 255), round(col.green * 255),
                                                               round(col.blue * 255))
            out.netclasses[c.name] = NetClass(c.name, rgb, _nm_or_none(getattr(c, "clearance", None)))
        out.netclasses.setdefault("Default", NetClass("Default"))
        nets = list(b.get_nets())
        for net, nc in b.get_netclass_for_nets(nets).items():
            key = net if isinstance(net, str) else net.name
            if nc is not None and nc.name != "Default":
                out.net_class[key] = nc.name
        out.min_clearance = read_min_clearance(os.path.join(proj.path, name + ".kicad_pro"))     # no API for it
    except LiveError:
        raise
    except Exception as error:
        raise LiveError(f"reading the live board failed ({type(error).__name__}: {error})") from None
    return out
