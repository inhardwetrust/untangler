# board.py
#
# The board snapshot: plain data, the same from the live KiCad (kicad/live.py)
# and from a .kicad_pcb file (kicad/pcbfile.py). Units: mm, y down (KiCad's).
# Nothing here knows Qt or kipy.

import math
import re
from dataclasses import dataclass, field


@dataclass
class Pad:
    ref: str
    number: str
    x: float
    y: float
    sx: float
    sy: float
    angle: float            # degrees, absolute (the footprint's rotation included)
    shape: str              # circle | rect | oval | roundrect | trapezoid | custom | ...
    layers: tuple           # copper layer names, e.g. ("F.Cu",) or ("F.Cu", "B.Cu", ...)
    net: str
    function: str = ""      # the symbol pin's name ("PS_DDR_DQ8_502", "DQ14"); "" if unknown
    rratio: float = 0.25    # roundrect: corner radius / the shorter side
    clearance: float = None # mm: a local copper clearance (the pad's own, else its footprint's); None: the class's
    clearance_from: str = ""  # "pad" | "footprint" | "" (none)


@dataclass
class Footprint:
    ref: str
    value: str
    x: float
    y: float
    angle: float
    side: str               # "F" | "B"
    pads: list = field(default_factory=list)

    def bbox(self):
        """(x0, y0, x1, y1) over the pads' extents; the origin if it has no pads."""
        if not self.pads:
            return (self.x, self.y, self.x, self.y)
        r = [max(p.sx, p.sy) / 2 for p in self.pads]
        return (min(p.x - q for p, q in zip(self.pads, r)), min(p.y - q for p, q in zip(self.pads, r)),
                max(p.x + q for p, q in zip(self.pads, r)), max(p.y + q for p, q in zip(self.pads, r)))


@dataclass
class Track:
    x0: float
    y0: float
    x1: float
    y1: float
    width: float
    layer: str
    net: str


@dataclass
class Via:
    x: float
    y: float
    d: float
    net: str


@dataclass
class Layer:
    name: str               # KiCad's canonical name: "F.Cu", "In1.Cu", "F.SilkS", "User.1"
    user_name: str = ""     # the board's own name for it ("TOP", "GND"); "" if none
    kind: str = ""          # "copper" | "tech"

    @property
    def label(self):
        return f"{self.name} ({self.user_name})" if self.user_name and self.user_name != self.name else self.name


# KiCad's standard order of the non-copper layers (the board file's order)
TECH_ORDER = ["F.Adhes", "B.Adhes", "F.Paste", "B.Paste", "F.SilkS", "B.SilkS", "F.Mask", "B.Mask",
              "Dwgs.User", "Cmts.User", "Eco1.User", "Eco2.User", "Edge.Cuts", "Margin", "F.CrtYd", "B.CrtYd",
              "F.Fab", "B.Fab"] + [f"User.{i}" for i in range(1, 46)]


def layer_order(name):
    """Sort key: copper top to bottom (F.Cu, In1.Cu.., B.Cu), then the technical layers in KiCad's order."""
    if name == "F.Cu":
        return (0, 0)
    if name == "B.Cu":
        return (0, 10 ** 6)
    m = re.fullmatch(r"In(\d+)\.Cu", name)
    if m:
        return (0, int(m.group(1)))
    return (1, TECH_ORDER.index(name) if name in TECH_ORDER else 10 ** 6, name)


DEFAULT_CLEARANCE = 0.2     # mm: KiCad's Default netclass clearance


@dataclass
class NetClass:
    name: str
    color: tuple = None      # (r, g, b) 0..255, or None: no color in the project
    clearance: float = None  # mm: the class's copper clearance; None: not given (Default's applies)


@dataclass
class Board:
    source: str = ""                                    # "live: <name>" or the file path
    project_dir: str = ""                               # where the session file lives
    name: str = ""                                      # board file stem
    footprints: dict = field(default_factory=dict)      # ref -> Footprint
    tracks: list = field(default_factory=list)
    vias: list = field(default_factory=list)
    netclasses: dict = field(default_factory=dict)      # name -> NetClass
    net_class: dict = field(default_factory=dict)       # net name -> netclass name
    layers: list = field(default_factory=list)          # Layer, in layer_order
    outline: list = field(default_factory=list)         # the Edge.Cuts shapes, each a polyline [(x, y), ...]
    min_clearance: float = 0.0                          # mm: Board Setup > Constraints, the floor of every clearance

    def netclass_of(self, net):
        return self.net_class.get(net, "Default")

    def net_clearance(self, net):
        """mm: the copper clearance of a net's class (Default's when the class gives none; KiCad's 0.2 if neither),
        not under the board's minimum."""
        nc = self.netclasses.get(self.netclass_of(net))
        if nc is None or nc.clearance is None:
            nc = self.netclasses.get("Default")
        v = nc.clearance if nc is not None and nc.clearance is not None else DEFAULT_CLEARANCE
        return max(v, self.min_clearance)

    def pad_clearance(self, p):
        """(mm, from): a pad's copper clearance as KiCad takes it, without custom rules: its own override,
        else its footprint's, else its net's class ("pad" | "footprint" | "class")."""
        if p.clearance is not None:
            return max(p.clearance, self.min_clearance), p.clearance_from or "pad"
        return self.net_clearance(p.net), "class"

    def color_of(self, net):
        nc = self.netclasses.get(self.netclass_of(net))
        return nc.color if nc else None

    def copper_in(self, box):
        """Tracks and vias touching the box (x0, y0, x1, y1)."""
        x0, y0, x1, y1 = box
        tr = [t for t in self.tracks if not (max(t.x0, t.x1) < x0 or min(t.x0, t.x1) > x1
                                             or max(t.y0, t.y1) < y0 or min(t.y0, t.y1) > y1)]
        vi = [v for v in self.vias if x0 - v.d / 2 <= v.x <= x1 + v.d / 2 and y0 - v.d / 2 <= v.y <= y1 + v.d / 2]
        return tr, vi


def natural_key(ref):
    """U2 before U10; letters first."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


def union_box(boxes, margin=0.0):
    boxes = list(boxes)
    if not boxes:
        return None
    return (min(b[0] for b in boxes) - margin, min(b[1] for b in boxes) - margin,
            max(b[2] for b in boxes) + margin, max(b[3] for b in boxes) + margin)


def circle_points(cx, cy, r, n=48):
    """A closed circle as n+1 points."""
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def rect_points(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def arc_points(start, mid, end, n=8):
    """A three-point arc as n+1 points (start ... end)."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0 = math.atan2(ay - uy, ax - ux); am = math.atan2(by - uy, bx - ux); a1 = math.atan2(cy - uy, cx - ux)

    def norm(a):
        return a % (2 * math.pi)
    span = norm(a1 - a0)
    if norm(am - a0) > span:            # the mid point is on the other way round
        span -= 2 * math.pi
    return [(ux + r * math.cos(a0 + span * i / n), uy + r * math.sin(a0 + span * i / n)) for i in range(n + 1)]
