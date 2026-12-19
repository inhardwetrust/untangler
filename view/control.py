# control.py
#
# The window's control channel: Claude (or a script) asks the open window
# what it shows; the user sees the same. Protocol and lock rules as
# customcst / myCad (their view/control.py), so the same kind of client works:
#   control.json beside the app settings (UNTANGLER_CONTROL overrides):
#     {"port": 51234, "token": "<random hex>", "pid": 1234}
#   request:  one JSON line {"token": ..., "command": "status", "args": {...}}
#   answer:   one JSON line {"ok": true, "result": ...} | {"ok": false, "error": "..."}
# 127.0.0.1 only; a wrong token is refused. The last window opened owns the
# file; closing removes it only if it is still its own.
#
# Reading needs nothing: status, state (settings, classes, pairs), routes
# (every line point by point, segment by segment, in numbers), selection
# (what the user picked: "here"), net, pads, copper (KiCad's in a box),
# crossings, screenshot. `pull`, `fit`, `zoom`, `note`, `fold` (folders of
# the Nets / Import scope / Layers panels) and `beep` (a soft ding: Claude is
# done) change only what the window shows.
# Edits (select, set_route, edit, net_width_class, add_nets, pref, undo,
# redo) only while the toolbar's "Claude edits" is on; each is one undo step
# (Ctrl+Z takes it back), saved to session.toml like the user's own, shown
# in the status bar; refused while the user drags.

import hmac
import json
import math
import os
import secrets
import struct

from PySide6.QtCore import QObject, QUrl
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtNetwork import QHostAddress, QTcpServer

from app_settings import settings_path
from model.session import CORNER_RADIUS_MAX, VIA_PARAMS, corner_norm, tune_error, tune_norm
from model.tuning import params, single_entry

MAX_LINE = 1 << 20
APP = "untangler"
PROTOCOL = 1


def control_path():
    return os.environ.get("UNTANGLER_CONTROL") or os.path.join(os.path.dirname(settings_path()), "control.json")


class CommandError(Exception):
    """A command that cannot be done now: its text is the answer."""


class ControlServer(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.token = secrets.token_hex(16)
        self.path = control_path()
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._connected)
        self.error = ""
        if not self.server.listen(QHostAddress.LocalHost, 0):
            self.error = self.server.errorString()
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".part", "w", encoding="utf-8") as f:
                json.dump({"port": self.server.serverPort(), "token": self.token, "pid": os.getpid()}, f)
            os.replace(self.path + ".part", self.path)
        except OSError as error:
            self.error = str(error)

    def close(self):
        self.server.close()
        try:
            with open(self.path, encoding="utf-8") as f:
                mine = json.load(f).get("token") == self.token
        except (OSError, ValueError):
            return
        if mine:
            try:
                os.remove(self.path)
            except OSError:
                pass

    def _connected(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.buffer = b""
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)

    def _read(self, socket):
        socket.buffer += bytes(socket.readAll())
        while b"\n" in socket.buffer:
            line, socket.buffer = socket.buffer.split(b"\n", 1)
            socket.write((json.dumps(self.answer(line), ensure_ascii=False) + "\n").encode("utf-8"))
            socket.flush()
        if len(socket.buffer) > MAX_LINE:
            socket.abort()

    def answer(self, line):
        try:
            request = json.loads(line)
            token, command = str(request.get("token", "")), str(request["command"])
            args = request.get("args") or {}
            if not isinstance(args, dict):
                raise TypeError
        except (ValueError, KeyError, AttributeError, TypeError):
            return {"ok": False, "error": "not a request: one JSON line with token, command, args"}
        if not hmac.compare_digest(token, self.token):
            return {"ok": False, "error": "wrong token"}
        handler = COMMANDS.get(command)
        if handler is None:
            return {"ok": False, "error": f"unknown command {command!r}; known: {', '.join(COMMANDS)}"}
        function, changes = handler
        if changes and not self.window.claude_edits():
            return {"ok": False, "error": "edits are off: the user turns on \"Claude edits\" in the toolbar"}
        try:
            result = function(self.window, **args)
            if changes:                     # the user sees what was done
                self.window.statusBar().showMessage(f"Claude: {command} " + _brief(args), 15000)
            return {"ok": True, "result": result}
        except CommandError as error:
            return {"ok": False, "error": str(error)}
        except TypeError as error:
            return {"ok": False, "error": f"{command}: {error}"}


def _brief(args):
    t = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
    return t if len(t) <= 120 else t[:117] + "..."


# ---- commands: function(window, **args) -> JSON-able ----

def describe(window):
    """The app, the protocol version, each command with its help line."""
    return {"app": APP, "protocol": PROTOCOL,
            "commands": {n: {"changes": c, "help": (f.__doc__ or "").strip()} for n, (f, c) in COMMANDS.items()}}


def status(window):
    """Source, board counts, the sandbox (refs, eyes), hidden classes, the view box, crossings, the message."""
    b, s = window.board, window.session
    return {
        "app": APP, "project": window.project, "source": window.source, "error": window.error,
        "board": None if b is None else {"name": b.name, "source": b.source, "footprints": len(b.footprints),
                                         "tracks": len(b.tracks), "vias": len(b.vias)},
        "session": s.path, "sandbox": [{"ref": i.ref, "visible": i.visible} for i in s.sandbox],
        "nets": [{"name": i.ref, "visible": i.visible, "folder": i.folder} for i in s.nets],
        "layers": [{"name": l.ref, "visible": l.visible, "virtual": l.virtual, "color": l.color} for l in s.layers],
        "net_folders": [{"name": f.ref, "visible": f.visible} for f in s.net_folders],
        "folded": {p: _folded_names(window, p) for p in PANELS},
        "selected": sorted(window.view.selected),
        "objects": [list(o) for o in sorted(window.view.objects)],
        "swaps": [list(x) for x in window.session.swaps],
        "hidden_classes": s.hidden_classes, "margin": s.margin,
        "copper_shown": window.view.show_copper, "lines_shown": window.view.show_lines,
        "view_box": window.view.visible_box(), "lines": len(window.lines),
        "crossings": _table(window), "edits_allowed": window.claude_edits(),
        "message": window.statusBar().currentMessage(),
    }


def _table(window):
    t = window.table
    return {"total": t["total"], "by_class": [[a, b, n] for (a, b), n in t["by_class"].items()]}


def screenshot(window, path):
    """window.grab() into a PNG at path (absolute)."""
    path = os.path.abspath(path)
    if not window.grab().save(path):
        raise CommandError(f"cannot write {path}")
    return path


def pull(window):
    """Re-read the board (live KiCad if it has this project open, else the file); the answer is status."""
    err = window.pull()
    if err:
        raise CommandError(err)
    return status(window)


def fit(window):
    """Frame the sandbox."""
    window.view.fit()
    return window.view.visible_box()


def zoom(window, x0, y0, x1, y1):
    """Show the box (mm, board coordinates)."""
    window.view.zoom_box(float(x0), float(y0), float(x1), float(y1))
    return window.view.visible_box()


def lines(window, net=None, netclass=None):
    """The connection lines drawn (optionally one net or one netclass): net, class, ends, pads."""
    out = []
    for l in window.lines:
        if (net and l.net != net) or (netclass and l.netclass != netclass):
            continue
        out.append({"net": l.net, "class": l.netclass, "a": l.a, "b": l.b,
                    "xy": [round(l.x0, 4), round(l.y0, 4), round(l.x1, 4), round(l.y1, 4)]})
    return out


def crossings(window, net=None):
    """Crossing table; with net: the nets that cross it, with counts."""
    if not net:
        return _table(window)
    count = {}
    for i, j in window.pairs:
        a, b = window.lines[i], window.lines[j]
        if a.net == net:
            count[b.net] = count.get(b.net, 0) + 1
        elif b.net == net:
            count[a.net] = count.get(a.net, 0) + 1
    return {"net": net, "total": sum(count.values()), "with": dict(sorted(count.items(), key=lambda kv: -kv[1]))}


# ---- v1: the whole state, in numbers ----

def _r(v):
    return round(float(v), 4)


def _line_info(window, l, drawn=False):
    """A line in full: its points (kind, via class and size, a rounded corner's arc) and segments (layer,
    width, meander, length; drawn: also the polyline as drawn)."""
    v, pts, kinds = window.view, l.points(), l.point_kinds()
    layers, widths, vias, corners = l.seg_layers(), l.seg_widths(), l.pt_vias(), l.pt_corners()
    segs, total, straight = [], 0.0, 0.0
    for s in range(len(layers)):
        L, real, sh = window.seg_length(l, s)
        total, straight = total + real, straight + L
        tune = None
        if sh:
            a_, s_, c_, off, me, bi, orth = (tuple(sh.params or ()) + (0,) * 7)[:7]
            tune = {"kind": sh.kind, "meander": bool(me), "orientation": "orthogonal" if orth else "along",
                    "amplitude": a_, "spacing": s_, "corner": c_, "bias": bi, "suppressed": bool(off),
                    "added": _r(sh.added), "status": sh.status,
                    "box": {"along": sh.box["along"], "across": sh.box["across"],
                            "corners": [list(p) for p in sh.box["corners"]], "bounds": sh.box["bounds"]}
                    if sh.box else None}
            if sh.kind == "pair":
                tune.update({"link": sh.link, "partner": list(sh.partner) if sh.partner else None,
                             "skew": _r(sh.skew), "paired": True})
        segs.append({"index": s, "layer": layers[s], "width_class": widths[s],
                     "width_mm": _r(v.seg_width(l.net, widths[s])), "length": _r(real), "straight": _r(L),
                     "tune": tune})
        if drawn:                           # the copper's polyline as drawn: meander, rounded ends
            cut = v.drawn.get((l.key, s))
            segs[-1]["drawn"] = [[_r(x), _r(y)] for x, y in (cut or (sh.pts if sh and sh.meander else
                                                                       [pts[s], pts[s + 1]]))]
    points = []
    for i, ((x, y), kind) in enumerate(zip(pts, kinds)):
        p = {"index": i, "xy": [_r(x), _r(y)], "kind": kind, "via_class": vias[i] if i < len(vias) else ""}
        if kind.endswith("via"):
            d, h, cl = v.via_params(p["via_class"]) if v.via_params else (0, 0, 0)
            p["via"] = {"diameter": d, "drill": h, "clearance": cl}
        if corners[i]:                      # a rounded corner: its arc as KiCad stores one (start, mid, end)
            f = v.corner_info.get((l.key, i)) or {}
            p["corner"] = {"radius": corners[i], "applied": _r(f.get("applied", 0.0)),
                           "arc": [[_r(x), _r(y)] for x, y in f["arc"]] if f.get("arc") else None,
                           "status": f.get("status", "")}
        points.append(p)
    br = None
    if l.branch:
        trunk, j, side = l.branch
        br = {"trunk": trunk, "j": j, "at": [_r(v) for v in l.points()[j]], "shared_pad": l.a if side == "a" else l.b,
              "along": sorted(l.derived_segments())}
    return {"key": l.key, "net": l.net, "class": l.netclass, "a": l.a, "b": l.b,
            "branch": br, "junctions": [{"point": i, "branch": k} for i, k in l.junctions],
            "a_layers": list(l.a_layers), "b_layers": list(l.b_layers),
            "length": _r(total), "straight": _r(straight), "points": points, "segments": segs}


def routes(window, net=None, netclass=None, key=None, drawn=False):
    """The lines in full (optionally one net / netclass / line key): points (0 = pad a, last = pad b; kind,
    via class and size; a rounded corner: radius, applied, arc [start, mid, end], status) and segments
    (layer, width class and mm, length, meander and what it adds; drawn=true: each segment's polyline as
    drawn, meander and the halves of rounded corners included)."""
    return [_line_info(window, l, drawn) for l in window.lines
            if not (net and l.net != net) and not (netclass and l.netclass != netclass) and not (key and l.key != key)]


def selection(window):
    """What the user has picked: nets, segments / points (with their line's numbers), a picked pad."""
    v = window.view
    objs = []
    for kind, l, i in window._selected_objects():
        info = _line_info(window, l)
        o = {"kind": kind, "key": l.key, "index": i, "net": l.net}
        o.update(info["segments"][i] if kind == "seg" else info["points"][i])
        o["index"] = i
        objs.append(o)
    pad = v.picked_pad
    return {"nets": sorted(v.selected), "objects": objs,
            "pad": None if not pad else {"ref": pad.ref, "number": pad.number, "net": pad.net,
                                         "xy": [_r(pad.x), _r(pad.y)]}}


def state(window):
    """The project's settings: defaults, width / via classes, nets' width classes, diff pairs, layers."""
    s, b = window.session, window.board
    return {"track_width": s.track_width,
            "via_default": dict(zip(VIA_PARAMS, s.via_default)),
            "tune_default": dict(zip(("amplitude", "spacing", "corner"), s.tune_default)),
            "dp_tolerance": s.dp_tolerance,
            "corner_radius": s.corner_radius,
            "width_classes": {"Default": s.track_width, **s.width_classes},     # Default: the Project's
            "via_classes": {"Default": dict(zip(VIA_PARAMS, s.via_default)),
                            **{n: dict(zip(VIA_PARAMS, p)) for n, p in s.via_classes.items()}},
            "net_width_class": dict(s.net_width),
            "diff_pairs": [{"name": d[0], "p": d[1], "n": d[2], "gap": d[3]} for d in s.diff_pairs],
            "copper_layers": list(dict.fromkeys([L.name for L in (b.layers if b else []) if L.name.endswith(".Cu")]
                                                + [l.ref for l in s.layers if l.virtual])),   # + the virtual ones
            "sandbox_nets": [i.ref for i in s.nets]}


def net(window, name):
    """One net: length (meanders included), by layer, vias, width class, diff pair, its lines' keys."""
    total, by, vias = window.net_stats(name)
    return {"net": name, "length": _r(total), "by_layer": {k: _r(x) for k, x in by.items()}, "vias": vias,
            "width_class": window.session.width_class_of(name), "diff_pair": window.session.pair_of(name),
            "lines": [l.key for l in window.lines if l.net == name]}


def _in(x, y, box):
    return box is None or (box[0] <= x <= box[2] and box[1] <= y <= box[3])


def _box(x0, y0, x1, y1):
    if None in (x0, y0, x1, y1):
        return None
    return (min(float(x0), float(x1)), min(float(y0), float(y1)), max(float(x0), float(x1)), max(float(y0), float(y1)))


def pads(window, ref=None, net=None, x0=None, y0=None, x1=None, y1=None):
    """Pads (of a footprint / a net / in a box, mm): ref, number, net, xy, size, angle, layers, pin name,
    copper clearance (mm) and where it comes from: "pad" / "footprint" (a local override) or "class"."""
    b, box = window.board, _box(x0, y0, x1, y1)
    if b is None:
        raise CommandError("no board")
    out = []
    for fp in b.footprints.values():
        if ref and fp.ref != ref:
            continue
        for p in fp.pads:
            if (net and p.net != net) or not _in(p.x, p.y, box):
                continue
            cl, src = b.pad_clearance(p)
            out.append({"ref": p.ref, "number": p.number, "net": p.net, "xy": [_r(p.x), _r(p.y)],
                        "size": [_r(p.sx), _r(p.sy)], "angle": p.angle, "shape": p.shape,
                        "layers": list(p.layers), "function": p.function,
                        "clearance": _r(cl), "clearance_from": src})
    return out


def copper(window, x0, y0, x1, y1, net=None, layer=None):
    """KiCad's tracks and vias touching the box (mm): what is already on the board there."""
    b, box = window.board, _box(x0, y0, x1, y1)
    if b is None:
        raise CommandError("no board")
    tracks = [{"xy": [_r(t.x0), _r(t.y0), _r(t.x1), _r(t.y1)], "width": t.width, "layer": t.layer, "net": t.net}
              for t in b.tracks if not (net and t.net != net) and not (layer and t.layer != layer)
              and max(t.x0, t.x1) >= box[0] and min(t.x0, t.x1) <= box[2]
              and max(t.y0, t.y1) >= box[1] and min(t.y0, t.y1) <= box[3]]
    vias = [{"xy": [_r(x.x), _r(x.y)], "d": x.d, "net": x.net} for x in b.vias
            if not (net and x.net != net) and _in(x.x, x.y, box)]
    return {"tracks": tracks, "vias": vias}


# ---- v1: edits (the toolbar's "Claude edits" on; each one undo step, saved like the user's own) ----

def _busy(window):
    v = window.view
    if v._drag is not None or v._seg is not None:
        raise CommandError("busy: the user is dragging; try again in a moment")


def _line(window, key):
    k = window.view.index.get(key)
    if k is None:
        raise CommandError(f"no line {key!r} (see routes)")
    return window.view.lines[k]


def _objs(window, objects):
    out = []
    for o in objects or []:
        kind, key, i = (o["kind"], o["key"], o["index"]) if isinstance(o, dict) else (o[0], o[1], o[2])
        i = int(i)
        out.append((kind, key, i))
    return out


def select(window, nets=None, objects=None):
    """Pick nets and objects ([kind, key, index], kind seg | pt) as a click would; the answer is selection."""
    objs = []
    for kind, key, i in _objs(window, objects):
        l = _line(window, key)
        n = len(l.mid) + (1 if kind == "seg" else 2)
        if kind not in ("seg", "pt") or not 0 <= i < n:
            raise CommandError(f"no {kind} {i} on {key}")
        objs.append((kind, key, i))
    nets = list(nets or []) + [_line(window, k).net for _, k, _ in objs]
    window.view.set_selection(list(dict.fromkeys(nets)), objs)
    window.update_props()
    return selection(window)


def set_route(window, a, b, points, layers=None, widths=None, vias=None, tunes=None, corners=None):
    """A line's whole route, listed from pad a: points [[x, y], ...] between the pads; per segment
    (len(points) + 1) layers, width classes ("" = the net's), tunes (null, [amplitude, spacing, corner
    (, off (, bias % (, orthogonal)))], or a pair meander's link id such as "PM1", as `routes` gives it:
    the segment stays that pair's half). A branch line: only its part after J is taken (its part
    from the shared pad to J is its trunk's: `routes` branch);
    per point incl. the pads (len(points) + 2) via classes and corner radii (mm, 0 = square; the pads'
    are ignored). Left out: kept while the count fits."""
    _busy(window)
    key = "|".join(sorted((a, b)))
    _line(window, key)
    pts = [(float(x), float(y)) for x, y in points]
    n = len(pts) + 1
    if layers is None:
        old = window.session.paths.get(key)
        layers = (old[2] if old and old[0] == a else list(reversed(old[2])) if old else [])
        layers = layers if len(layers) == n else []
    known = set(state(window)["copper_layers"]) | {""}
    bad = [x for x in layers if x not in known]
    if bad:
        raise CommandError(f"unknown layers {bad}")
    if tunes is not None:
        if len(tunes) != n:
            raise CommandError(f"tunes: {len(tunes)} for {n} segments")
        links = window.session.pair_tunes
        bad = [t for t in tunes if isinstance(t, str) and t not in links]
        if bad:
            raise CommandError(f"unknown pair meander links {bad} (known: {sorted(links)})")
        tunes = [t if isinstance(t, str) else tuple(t) if t else None for t in tunes]
    if corners is not None:
        if len(corners) != n + 1:
            raise CommandError(f"corners: {len(corners)} for {n + 1} points (the pads included)")
        corners = [0.0, *[corner_norm(c) for c in corners[1:-1]], 0.0]
    window.change_paths([(a, b, pts, list(layers), widths, vias, tunes, corners)])
    return _line_info(window, _line(window, key))


def branch(window, line, trunk, x, y):
    """Line `line` (a key) becomes a branch of line `trunk` (they share a pad) at J = (x, y), a point of the
    trunk: its part from the shared pad to J is the trunk's from then on (one copy of that copper), its own
    part is what it had after J. One undo step."""
    _busy(window)
    _line(window, line); _line(window, trunk)
    err = window.do_branch(line, trunk, (float(x), float(y)))
    if err:
        raise CommandError(err)
    return _line_info(window, _line(window, line))


def unbranch(window, line):
    """A branch line a plain line again (its route as it is). One undo step."""
    _busy(window)
    if line not in window.session.branches:
        raise CommandError(f"{line} is no branch")
    window.unbranch(line)
    return _line_info(window, _line(window, line))


def branch_overlaps(window):
    """Every line that runs from a pad over the same points as another line of its net becomes that line's
    branch (the longer one: the trunk; J: the last shared point). One undo step. [[branch, trunk, J]]."""
    _busy(window)
    return [[k, t, list(at)] for k, t, at in window.branch_overlaps()]


def edit(window, objects, layer=None, width=None, via=None, tune=None, tune_off=None, paired=None,
         x=None, y=None, pair_mode=None, orientation=None, corner=None):
    """Set properties of objects ([kind, key, index]) in one undo step. Segments: layer ("" none), width
    (a width class, "" = the net's), paired (true: the two given segments, one of each net of a diff
    pair, become a pair: aligned, they move together in the view, their own meanders go; false:
    unpaired, the pair's meander goes; pair_mode: the same, the old name), tune (false: none; true: a
    meander, the Project's default (a paired segment: the pair's, on both); "pair": paired + the pair's
    meander at once; [amplitude, spacing, corner % (, bias %)]: the parameters, of its own meander or of
    its pair's link (a meander turned on); bias: the wave's middle off the segment, % of A/2, + to the
    first leg's side; left out: kept), tune_off (true: suppressed, drawn straight; false: shown),
    orientation ("along": along the segment; "orthogonal": along the horizontal or the vertical, the
    larger of |dx|, |dy|; does not fit while the ends are farther apart across than the amplitude).
    Points: via (a via class, "" Default), x / y (not the pads), corner (true: rounded with the Project's
    corner_radius; a number: that radius, mm; false / 0: square; not the pads). paired, tune true / false / "pair" and
    tune_off are steps of their own. A point of a pair moved here does not take its twin along: use
    set_route for both lines."""
    _busy(window)
    s = window.session
    if width is not None and width not in s.width_class_names() and width != "":
        raise CommandError(f"no width class {width!r}: {s.width_class_names()}")
    if corner is not None and not isinstance(corner, bool) and not 0 <= float(corner) <= CORNER_RADIUS_MAX:
        raise CommandError(f"corner: true / false or a radius 0..{CORNER_RADIUS_MAX} mm")
    if via is not None and via != "" and via not in s.via_class_names():
        raise CommandError(f"no via class {via!r}: {s.via_class_names()}")
    if layer is not None and layer not in set(state(window)["copper_layers"]) | {""}:
        raise CommandError(f"unknown layer {layer!r}")
    segs = [(_line(window, k), i) for kind, k, i in _objs(window, objects) if kind == "seg"]
    if paired is None:
        paired = pair_mode
    if paired is not None:
        if paired and not window._pairable([("seg", l, i) for l, i in segs]):
            raise CommandError("a pair takes two segments, one of each net of a diff pair")
        window.edit_tunes(segs, "paired", "on" if paired else "")
        segs = [(_line(window, l.key), i) for l, i in segs]
    if tune is True or tune is False or tune in ("on", "", "pair"):
        if tune == "pair" and not window._pairable([("seg", l, i) for l, i in segs]):
            raise CommandError("a pair takes two segments, one of each net of a diff pair")
        window.edit_tunes(segs, "tune", "on" if tune is True else "" if tune is False else tune)
        tune = None
    if tune_off is not None:
        window.edit_tunes(segs, "tune_off", "off" if tune_off else "")
    if orientation is not None:
        if orientation not in ("along", "orthogonal"):
            raise CommandError(f"orientation: along or orthogonal, not {orientation!r}")
        window.edit_tunes([(_line(window, l.key), i) for l, i in segs], "tune_orient",
                          "orthogonal" if orientation == "orthogonal" else "")
    table = None
    bias = None
    if isinstance(tune, list):
        t = tuple(float(c) for c in tune)
        bias = t[3] if len(t) > 3 else None
        err = tune_error(t[:3] + ((0.0, bias) if bias is not None else ()))
        if err:
            raise CommandError(err)
        tune = tune_norm(t[:3])
        table = dict(s.pair_tunes)
    work = {}
    for kind, key, i in _objs(window, objects):
        l = _line(window, key)
        w = work.setdefault(key, [l, list(l.mid), l.seg_layers(), l.seg_widths(), l.pt_vias(), l.seg_tunes(),
                                  l.pt_corners()])
        if kind == "seg" and 0 <= i <= len(l.mid):
            if layer is not None:
                w[2][i] = layer
            if width is not None:
                w[3][i] = width
            if table is not None:
                cur = w[5][i]
                old = params(cur, table) or (0.0,) * 6     # suppressed kept; bias unless given; meander on
                p = tune[:3] + (old[3], 1.0) + ((bias,) if bias is not None else old[5:6]) + old[6:7]
                if isinstance(cur, str):            # a pair's half: the link's parameters
                    table[cur] = p
                else:
                    w[5][i] = tune_norm(single_entry(p))
        elif kind == "pt" and 0 <= i <= len(l.mid) + 1:
            if via is not None:
                w[4][i] = via
            if corner is not None and 1 <= i <= len(l.mid):
                w[6][i] = s.corner_radius if corner is True else 0.0 if corner is False else corner_norm(corner)
            if (x is not None or y is not None) and 1 <= i <= len(l.mid):
                px, py = w[1][i - 1]
                w[1][i - 1] = (float(x) if x is not None else px, float(y) if y is not None else py)
        else:
            raise CommandError(f"no {kind} {i} on {key}")
    edits = [(l.a, l.b, mid, lay, wid, vs, tn, cr) for l, mid, lay, wid, vs, tn, cr in work.values()
             if mid != list(l.mid) or lay != l.seg_layers() or wid != l.seg_widths() or vs != l.pt_vias()
             or tn != l.seg_tunes() or cr != l.pt_corners()]
    if edits or (table is not None and table != s.pair_tunes):
        window.change_paths(edits, pair_tunes=table)
    return [_line_info(window, _line(window, k)) for k in work]


def net_width_class(window, nets, name):
    """Give nets a width class (Default, or one of the Defines tab's)."""
    _busy(window)
    if name not in window.session.width_class_names():
        raise CommandError(f"no width class {name!r}")
    window.set_nets_width_class(list(nets), name)
    return {n: window.session.width_class_of(n) for n in nets}


def add_nets(window, names):
    """Bring nets into the sandbox (their lines drawn)."""
    _busy(window)
    window.add_nets(list(names))
    return [i.ref for i in window.session.nets]


def move_nets(window, nets, folder):
    """Put nets into a Nets subfolder ("" = the Sandbox itself); a new folder name is created,
    nets not in the sandbox yet are brought in. Folders are not undo steps (as in the Nets panel)."""
    _busy(window)
    nets, folder = list(nets), folder.strip()
    s = window.session
    fps = window.board.footprints if window.board else {}
    known = {p.net for f in fps.values() for p in f.pads} | {n.ref for n in s.nets}
    unknown = [n for n in nets if n not in known]
    if unknown:
        raise CommandError(f"no such nets: {unknown}")
    if folder and folder not in s.folder_names():
        err = s.add_net_folder(folder)
        if err:
            raise CommandError(f"no folder: {err}")
    s.net_folder.add(nets, folder)
    s.net_folder.move(nets, folder)
    window._changed()
    return _folders(window)


def delete_net_folder(window, name):
    """Delete a Nets subfolder; its nets stay in the Sandbox itself."""
    _busy(window)
    if name not in window.session.folder_names():
        raise CommandError(f"no folder {name!r}")
    window.delete_folder(name)
    return _folders(window)


def _folders(window):
    s = window.session
    return {f.ref: [n.ref for n in s.nets if n.folder == f.ref] for f in s.net_folders} | \
        {"": [n.ref for n in s.nets if not n.folder]}


PANELS = ("nets", "scope", "layers")


def _picker(window, panel):
    if panel not in PANELS:
        raise CommandError(f"no panel {panel!r}: one of {', '.join(PANELS)}")
    return {"nets": window.netpick, "scope": window.scope, "layers": window.layerpick}[panel]


def _fold_key(picker, name):
    roots = {picker.roots[0]: "sandbox", picker.roots[1]: "others"}
    if name in roots:
        return roots[name]
    if name not in picker.folders:
        raise CommandError(f"no folder {name!r}; there are: {', '.join(list(picker.roots) + list(picker.folders))}")
    return "folder:" + name


def _folded_names(window, panel):
    p = _picker(window, panel)
    names = {"sandbox": p.roots[0], "others": p.roots[1]}
    return [names.get(k, k[len("folder:"):]) for k in p.folded()]


def fold(window, folders, panel="nets", folded=True):
    """Fold (folded=true) or unfold (false) folders of a panel: nets (default), scope or layers;
    folders: subfolder names or the two roots' titles ("Sandbox", "Others"; Layers: "Work layers").
    Saved with the window's look (ui.json); returns the panel's folded folders."""
    p = _picker(window, panel)
    keys = {_fold_key(p, n) for n in ([folders] if isinstance(folders, str) else folders)}
    now = set(p.folded())
    p.set_folded(sorted(now | keys if folded else now - keys))
    return _folded_names(window, panel)


def ding_path():
    return os.path.join(os.path.dirname(settings_path()), "ding.wav")


def _ding_wav():
    """A soft short bell (two decaying partials, quiet), written once beside the app settings."""
    rate, n = 22050, int(22050 * 0.45)
    frames = bytearray()
    for i in range(n):
        x = i / rate
        env = min(1.0, x / 0.004) * math.exp(-x * 9.0)
        v = 0.22 * env * (math.sin(2 * math.pi * 1318.5 * x) + 0.35 * math.sin(2 * math.pi * 2637.0 * x))
        frames += struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
    head = b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt " + \
        struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(frames))
    return head + bytes(frames)


def beep(window, text=""):
    """A soft ding in the window (Claude has finished); text: a status bar line too."""
    ding = getattr(window, "_ding", None)
    if ding is None:
        path = ding_path()
        try:
            if not os.path.isfile(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(_ding_wav())
        except OSError as error:
            raise CommandError(f"no sound: {error}")
        ding = window._ding = QSoundEffect(window)
        ding.statusChanged.connect(lambda: ding.status() == QSoundEffect.Ready and ding.play())   # the first one
        ding.setVolume(0.5)
        ding.setSource(QUrl.fromLocalFile(path))
    elif ding.status() == QSoundEffect.Ready:
        ding.play()
    if text:
        window.statusBar().showMessage(f"Claude: {text}")
    return True


def pref(window, name, value):
    """A Project setting: track_width, via_diameter / via_drill / via_clearance, dp_tolerance,
    tune_amplitude / tune_spacing / tune_corner, corner_radius (a corner rounded gets it)."""
    _busy(window)
    window.set_pref(name, value)
    return state(window)


def round_meander_joints(window):
    """Edit > Round meander joints: every point where a single meander meets the next segment (no via,
    no pair, not rounded yet) gets the Project's corner_radius; the picked nets' (select first), else all
    lines'. One undo step. Returns the rounded points [key, index]."""
    _busy(window)
    before = {(l.key, i) for l in window.lines for i, r in enumerate(l.pt_corners()) if r}
    window.round_meander_joints()
    return sorted([l.key, i] for l in window.lines for i, r in enumerate(l.pt_corners())
                  if r and (l.key, i) not in before)


def undo(window):
    """Undo the last change (the user's or Claude's)."""
    _busy(window)
    window.undo()
    return len(window.undo_stack)


def redo(window):
    """Redo."""
    _busy(window)
    window.redo()
    return len(window.redo_stack)


def note(window, text):
    """A line in the window's status bar, for the user."""
    window.statusBar().showMessage(f"Claude: {text}")
    return True


COMMANDS = {
    "describe": (describe, False),
    "status": (status, False),
    "screenshot": (screenshot, False),
    "pull": (pull, False),
    "fit": (fit, False),
    "zoom": (zoom, False),
    "lines": (lines, False),
    "crossings": (crossings, False),
    "routes": (routes, False),
    "selection": (selection, False),
    "state": (state, False),
    "net": (net, False),
    "pads": (pads, False),
    "copper": (copper, False),
    "note": (note, False),
    "fold": (fold, False),
    "beep": (beep, False),
    "select": (select, True),
    "set_route": (set_route, True),
    "branch": (branch, True),
    "unbranch": (unbranch, True),
    "branch_overlaps": (branch_overlaps, True),
    "edit": (edit, True),
    "round_meander_joints": (round_meander_joints, True),
    "net_width_class": (net_width_class, True),
    "add_nets": (add_nets, True),
    "move_nets": (move_nets, True),
    "delete_net_folder": (delete_net_folder, True),
    "pref": (pref, True),
    "undo": (undo, True),
    "redo": (redo, True),
}
