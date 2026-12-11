# schematic.py
#
# Swaps in a KiCad schematic: the nets of two pins of a symbol are exchanged by
# exchanging the texts of the labels their pins lead to.
#
# A pin's connection point: the symbol's lib pin `(at x y)` (y up), mirrored
# and turned as the instance says, placed at the instance's (at X Y) (y down).
# From there the wires are followed (end to end, an end on another wire's
# middle too) and every label (local, global, hierarchical) on that cluster
# is the pin's label. A swap needs exactly one label text on each side.
#
# Only flat schematics (one sheet): a schematic with sheets is refused.
# The file is edited as text: only the label texts change, nothing else moves.

import math
import re

from kicad.pcbfile import _kid, _kids, parse_sexpr

LABELS = ("label", "global_label", "hierarchical_label")
EPS = 0.005


class SchematicError(Exception):
    pass


def _lib_pins(lib_symbol):
    """{(unit, number): (x, y)} of a lib symbol; unit 0 = all units."""
    out = {}
    name = lib_symbol[1]
    for sub in _kids(lib_symbol, "symbol"):
        m = re.fullmatch(re.escape(name.split(":")[-1]) + r"_(\d+)_(\d+)", sub[1])
        unit = int(m.group(1)) if m else 0
        for pin in _kids(sub, "pin"):
            at, num = _kid(pin, "at"), _kid(pin, "number")
            if at and num:
                out[(unit, str(num[1]))] = (float(at[1]), float(at[2]))
    return out


def _place(px, py, at, mirror):
    """A lib point (y up) -> schematic (y down) for an instance at (X, Y, angle) with its mirror."""
    if mirror == "x":
        py = -py
    elif mirror == "y":
        px = -px
    a = math.radians(float(at[3]) if len(at) > 3 else 0.0)
    rx = px * math.cos(a) - py * math.sin(a)
    ry = px * math.sin(a) + py * math.cos(a)
    return float(at[1]) + rx, float(at[2]) - ry


def _on_segment(p, a, b):
    (x, y), (x0, y0), (x1, y1) = p, a, b
    if abs((x1 - x0) * (y - y0) - (y1 - y0) * (x - x0)) > EPS * max(1.0, math.hypot(x1 - x0, y1 - y0)):
        return False
    return min(x0, x1) - EPS <= x <= max(x0, x1) + EPS and min(y0, y1) - EPS <= y <= max(y0, y1) + EPS


class Schematic:
    def __init__(self, text):
        self.text = text
        root = parse_sexpr(text)
        if _kids(root, "sheet"):
            raise SchematicError("hierarchical schematic (sheets): not supported yet")
        libs = {s[1]: _lib_pins(s) for s in _kids(_kid(root, "lib_symbols") or ["lib_symbols"], "symbol")}
        self.pins = {}                  # "REF.NUMBER" -> (x, y)
        for sym in _kids(root, "symbol"):
            lib_id, at = _kid(sym, "lib_id"), _kid(sym, "at")
            ref = next((p[2] for p in _kids(sym, "property") if len(p) > 2 and p[1] == "Reference"), None)
            if not lib_id or not at or not ref:
                continue
            unit = int(_kid(sym, "unit")[1]) if _kid(sym, "unit") else 1
            mir = _kid(sym, "mirror")
            for (u, num), (px, py) in libs.get(lib_id[1], {}).items():
                if u in (0, unit):
                    self.pins[f"{ref}.{num}"] = _place(px, py, at, mir[1] if mir else None)
        self.wires = []
        for w in _kids(root, "wire"):
            pts = [(float(p[1]), float(p[2])) for p in _kids(_kid(w, "pts"), "xy")]
            if len(pts) == 2:
                self.wires.append(tuple(pts))
        self.labels = []                # (kind, text, x string, y string, (x, y))
        for kind in LABELS:
            for lab in _kids(root, kind):
                at = _kid(lab, "at")
                self.labels.append((kind, lab[1], at[1], at[2], (float(at[1]), float(at[2]))))

    def pin_labels(self, pad):
        """The labels on the wires a pin ("U6.B8") leads to."""
        if pad not in self.pins:
            raise SchematicError(f"{pad}: no such pin in the schematic")
        start = self.pins[pad]
        seen = set()
        changed = True
        while changed:                  # grow the cluster: a wire touching the pin or a wire already in it
            changed = False
            segs = [self.wires[i] for i in seen]
            for i, (a, b) in enumerate(self.wires):
                if i in seen:
                    continue
                if _on_segment(start, a, b) or any(_on_segment(a, c, d) or _on_segment(b, c, d) or
                                                   _on_segment(c, a, b) or _on_segment(d, a, b) for c, d in segs):
                    seen.add(i)
                    changed = True
        points = [start]
        segs = [self.wires[i] for i in seen]
        out = []
        for lab in self.labels:
            q = lab[4]
            if any(math.dist(q, p) < EPS for p in points) or any(_on_segment(q, a, b) for a, b in segs):
                out.append(lab)
        return out

    def label_text(self, pad):
        texts = sorted({lab[1] for lab in self.pin_labels(pad)})
        if len(texts) != 1:
            raise SchematicError(f"{pad}: {'no label' if not texts else 'several labels ' + ', '.join(texts)} on its pin")
        return texts[0]

    def _set_text(self, lab, new):
        kind, old, xs, ys, _ = lab
        esc = lambda t: t.replace("\\", "\\\\").replace('"', '\\"')
        pat = re.compile(r"\(" + kind + r'(\s+)"' + re.escape(esc(old)) + r'"(\s*\(at\s+' + re.escape(xs) + r"\s+"
                         + re.escape(ys) + r"[\s)])")
        found = list(pat.finditer(self.text))
        if len(found) != 1:
            raise SchematicError(f"label {old!r} at {xs} {ys}: found {len(found)} times in the text")
        m = found[0]
        self.text = self.text[:m.start()] + f'({kind}{m.group(1)}"{esc(new)}"{m.group(2)}' + self.text[m.end():]

    def swap(self, p, q):
        """Exchange the nets of pins p and q (their labels' texts). Returns (text of p, text of q) before."""
        lp, lq = self.pin_labels(p), self.pin_labels(q)
        tp, tq = self.label_text(p), self.label_text(q)
        for lab in lp:
            self._set_text(lab, tq)
        for lab in lq:
            self._set_text(lab, tp)
        # the labels changed: read them again
        self.labels = [(k, (tq if (k, t, x, y) in {(a[0], a[1], a[2], a[3]) for a in lp} else
                            tp if (k, t, x, y) in {(a[0], a[1], a[2], a[3]) for a in lq} else t), x, y, pt)
                       for k, t, x, y, pt in self.labels]
        return tp, tq
