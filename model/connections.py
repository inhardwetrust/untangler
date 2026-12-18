# connections.py
#
# Connection lines (our ratsnest, and the object we work on) and their
# crossings. Generic: nothing here knows which parts are on the board.
#
# Lines: per net, the minimum spanning tree of the pads of the visible
# sandbox footprints. A net with fewer than two such pads draws nothing.
# Nets named "" or "unconnected-..." are skipped.
#
# A line is a path from pad a to pad b: the two ends plus the points it
# passes through (`mid`, edited by the user, kept in the session under the
# key "a|b", stored in the a -> b direction).
#
# Each segment may have a layer (`layers`, one per segment, "" = none). What a
# point is follows from them, it is not stored: a point between two segments
# on different layers is a via; an end (a pad) is a via when its segment's
# layer is not one of the pad's layers. Edits keep `layers` in step with
# `mid`: a new point splits a segment (both halves keep its layer), a removed
# point joins two (the first one's layer, else the second's).
#
# Crossings: two segments of lines of different nets that cross in their
# interiors (a shared end point or a touch does not count). A polyline that
# crosses another twice counts twice.
#
# Branches (model/session.py): a branch line's part from the pad it shares
# with its trunk up to J is the trunk's copper; the window marks it
# (`branch`: trunk key, J's index in points(), the shared end "a" / "b") and
# neither draws, picks nor counts it (its crossings are the trunk's); the
# trunk's points that are a J are listed in `junctions`.

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Line:
    net: str
    netclass: str
    x0: float
    y0: float
    x1: float
    y1: float
    a: str                   # "U1.E2"
    b: str
    mid: list = field(default_factory=list)      # [(x, y), ...] from a to b
    layers: list = field(default_factory=list)   # per segment, from a: a layer name or "" (none)
    widths: list = field(default_factory=list)   # per segment, from a: a width class or "" (the net's)
    tunes: list = field(default_factory=list)    # per segment, from a: None, (amplitude, spacing, corner, off) or a
                                                 # pair meander's link id ("PM1"); see model/tuning.py
    vias: list = field(default_factory=list)     # per point of points(): a via class or "" (Default); kept
                                                 # whether or not the point is a via now
    corners: list = field(default_factory=list)  # per point of points(): a rounded corner's radius, mm (0 / "":
                                                 # square); see model/corners.py
    a_layers: tuple = ()     # the copper layers of pad a / pad b
    b_layers: tuple = ()
    branch: tuple = ()       # a branch line: (trunk key, J's index in points(), shared end "a" / "b")
    junctions: list = field(default_factory=list)   # a trunk: [(index in points(), branch line key)] of its J's

    @property
    def key(self):
        return path_key(self.a, self.b)

    def points(self):
        return [(self.x0, self.y0)] + [tuple(p) for p in self.mid] + [(self.x1, self.y1)]

    def seg_layers(self):
        """One entry per segment ("" = none), whatever `layers` holds."""
        n = len(self.mid) + 1
        out = [str(x or "") for x in self.layers[:n]]
        return out + [""] * (n - len(out))

    def seg_widths(self):
        """One entry per segment ("" = the net's width class)."""
        n = len(self.mid) + 1
        out = [str(x or "") for x in self.widths[:n]]
        return out + [""] * (n - len(out))

    def seg_tunes(self):
        """One entry per segment: None or (amplitude, spacing)."""
        n = len(self.mid) + 1
        out = [(x if isinstance(x, str) else tuple(x)) if x else None for x in self.tunes[:n]]
        return out + [None] * (n - len(out))

    def pt_vias(self):
        """One entry per point of points() ("" = the Default via class)."""
        n = len(self.mid) + 2
        out = [str(x or "") for x in self.vias[:n]]
        return out + [""] * (n - len(out))

    def pt_corners(self):
        """One entry per point of points(): the corner radius in mm (0.0 = square)."""
        n = len(self.mid) + 2
        out = [max(0.0, float(x)) if x else 0.0 for x in self.corners[:n]]
        return out + [0.0] * (n - len(out))

    def point_kinds(self):
        """Per point of points(): "pad" / "pad via" at the ends, "point" / "via" between."""
        L = self.seg_layers()
        out = []
        for i in range(len(self.mid) + 2):
            if i == 0 or i == len(self.mid) + 1:
                seg, pad = (L[0], self.a_layers) if i == 0 else (L[-1], self.b_layers)
                out.append("pad via" if seg and pad and seg not in pad else "pad")
            else:
                l, r = L[i - 1], L[i]
                out.append("via" if l and r and l != r else "point")
        return out

    def segments(self):
        p = self.points()
        return [(p[i][0], p[i][1], p[i + 1][0], p[i + 1][1]) for i in range(len(p) - 1)]

    def derived_points(self):
        """A branch line: the indices in points() of its part along the trunk (J included); else empty."""
        if not self.branch:
            return set()
        _, j, side = self.branch
        return set(range(1, j + 1)) if side == "a" else set(range(j, len(self.mid) + 1))

    def derived_segments(self):
        """A branch line: the segments along the trunk (from the shared pad to J); else empty."""
        if not self.branch:
            return set()
        _, j, side = self.branch
        return set(range(0, j)) if side == "a" else set(range(j, len(self.mid) + 1))


def path_key(a, b):
    """The session key of the line between pads a and b (direction-free)."""
    return "|".join(sorted((a, b)))


def _mst(points):
    """Prim on a small set: list of index pairs."""
    n = len(points)
    if n < 2:
        return []
    p = np.asarray(points, float)
    inside = np.zeros(n, bool); inside[0] = True
    best = np.hypot(*(p - p[0]).T); parent = np.zeros(n, int)
    best[0] = np.inf
    edges = []
    for _ in range(n - 1):
        j = int(np.argmin(np.where(inside, np.inf, best)))
        edges.append((int(parent[j]), j))
        inside[j] = True
        d = np.hypot(*(p - p[j]).T)
        closer = (d < best) & ~inside
        best[closer] = d[closer]; parent[closer] = j
        best[j] = np.inf
    return edges


def connection_lines(board, refs, nets=None, paths=None):
    """Lines between the pads of the footprints `refs`; only `nets` if given.
    paths: {key: (a, [(x, y), ...])} — the points of a line, listed from pad a."""
    by_net = {}
    for ref in refs:
        fp = board.footprints.get(ref)
        if fp is None:
            continue
        for p in fp.pads:
            if not p.net or p.net.startswith("unconnected-") or (nets is not None and p.net not in nets):
                continue
            by_net.setdefault(p.net, []).append(p)
    lines = []
    for net in sorted(by_net):
        pads = by_net[net]
        seen = {}                           # the same position twice (a pad split in parts) is one point
        for p in pads:
            seen.setdefault((round(p.x, 4), round(p.y, 4)), p)
        pads = list(seen.values())
        nc = board.netclass_of(net)
        for i, j in _mst([(p.x, p.y) for p in pads]):
            a, b = pads[i], pads[j]
            line = Line(net, nc, a.x, a.y, b.x, b.y, f"{a.ref}.{a.number}", f"{b.ref}.{b.number}",
                        a_layers=tuple(a.layers), b_layers=tuple(b.layers))
            if paths and line.key in paths:
                start, pts, lay, wid, vs, tn, cr = (tuple(paths[line.key]) + ([], [], [], [], []))[:7]
                fwd = start == line.a
                line.mid = [tuple(p) for p in (pts if fwd else reversed(pts))]
                line.layers = list(lay if fwd else reversed(lay))
                line.widths = list(wid if fwd else reversed(wid))
                line.vias = list(vs if fwd else reversed(vs))
                line.tunes = list(tn if fwd else reversed(tn))
                line.corners = list(cr if fwd else reversed(cr))
            line.layers = line.seg_layers()
            line.tunes = line.seg_tunes()
            line.widths = line.seg_widths()
            line.vias = line.pt_vias()
            line.corners = line.pt_corners()
            lines.append(line)
    return lines


# ---- edits that keep the segment layers in step (pure: they return new lists) ----
def insert_point(mid, layers, s, pt):
    """Split segment s at pt: the new point is mid[s]; both halves keep the layer."""
    lay = list(layers) + [""] * (len(mid) + 1 - len(layers))
    return list(mid[:s]) + [tuple(pt)] + list(mid[s:]), lay[:s] + [lay[s]] + lay[s:]


def split_values(values, n_mid, s):
    """A per-segment list after insert_point(s) on a line with n_mid points: segment s split, both keep it."""
    v = list(values) + [""] * (n_mid + 1 - len(values))
    return v[:s] + [v[s]] + v[s:]


def join_values(values, n_mid, i):
    """A per-segment list after remove_point(i): segments i and i+1 one (the first's value, else the second's)."""
    v = list(values) + [""] * (n_mid + 1 - len(values))
    return v[:i] + [v[i] or v[i + 1]] + v[i + 2:]


def tunes_split(values, n_mid, s):
    """Tunes after insert_point(s): both halves keep segment s's meander; a pair meander's link stays on
    the first half only (exactly two segments carry a link)."""
    v = list(values) + [None] * (n_mid + 1 - len(values))
    return v[:s] + [v[s]] + [None if isinstance(v[s], str) else v[s]] + v[s + 1:]


def tunes_join(values, n_mid, i):
    """Tunes after remove_point(i): the first's meander, else the second's."""
    v = list(values) + [None] * (n_mid + 1 - len(values))
    return v[:i] + [v[i] or v[i + 1]] + v[i + 2:]


def tunes_after_segment_move(values, s, n_mid):
    """Tunes after a segment move: the short new pieces at the pads get none; the moved segment keeps its."""
    v = list(values) + [None] * (n_mid + 1 - len(values))
    if s + 1 > n_mid:                       # a new point before pad b: the new piece is after segment s
        v.insert(s + 1, None)
    if s < 1:                               # a new point after pad a: the new piece is first
        v.insert(0, None)
    return v


# per-point lists (one entry per point of points(), the ends too)
def point_inserted(values, n_mid, s):
    """After insert_point(s): the new point (points() index s + 1) gets "" (Default)."""
    v = list(values) + [""] * (n_mid + 2 - len(values))
    return v[:s + 1] + [""] + v[s + 1:]


def point_removed(values, n_mid, i):
    """After remove_point(i): mid[i] (points() index i + 1) goes."""
    v = list(values) + [""] * (n_mid + 2 - len(values))
    return v[:i + 1] + v[i + 2:]


def points_after_segment_move(values, s, n_mid):
    """After a segment move on a line with n_mid points: a point made beside pad b (s + 1 > n_mid) and
    one beside pad a (s < 1) get "" (Default)."""
    v = list(values) + [""] * (n_mid + 2 - len(values))
    if s + 1 > n_mid:
        v.insert(n_mid + 1, "")
    if s < 1:
        v.insert(1, "")
    return v


def remove_point(mid, layers, i):
    """Remove mid[i]: segments i and i+1 become one (the first's layer, else the second's)."""
    lay = list(layers) + [""] * (len(mid) + 1 - len(layers))
    return list(mid[:i]) + list(mid[i + 1:]), lay[:i] + [lay[i] or lay[i + 1]] + lay[i + 2:]


def crossing_pairs(lines):
    """Line index pairs (i, j), i < j, one per crossing of their segments (different nets only)."""
    segs, owner = [], []
    for k, l in enumerate(lines):
        skip = l.derived_segments()
        for i, s in enumerate(l.segments()):
            if i not in skip:
                segs.append(s); owner.append(k)
    n = len(segs)
    if n < 2:
        return []
    L = np.array(segs, float)
    own = np.array(owner)
    nets = np.array([hash(lines[k].net) for k in owner])
    P, R = L[:, :2], L[:, 2:] - L[:, :2]
    out = []
    eps = 1e-9
    for i in range(n - 1):
        q, s = P[i + 1:], R[i + 1:]
        den = R[i, 0] * s[:, 1] - R[i, 1] * s[:, 0]
        d = q - P[i]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (d[:, 0] * s[:, 1] - d[:, 1] * s[:, 0]) / den
            u = (d[:, 0] * R[i, 1] - d[:, 1] * R[i, 0]) / den
        ok = (np.abs(den) > eps) & (t > eps) & (t < 1 - eps) & (u > eps) & (u < 1 - eps) & (nets[i + 1:] != nets[i])
        for k in np.nonzero(ok)[0]:
            a, b = int(own[i]), int(own[i + 1 + k])
            out.append((min(a, b), max(a, b)))
    return out


def crossing_table(lines, pairs=None):
    """{"total": N, "by_class": {(classA, classB): N, ...}} with classA <= classB."""
    if pairs is None:
        pairs = crossing_pairs(lines)
    by = {}
    for i, j in pairs:
        k = tuple(sorted((lines[i].netclass, lines[j].netclass)))
        by[k] = by.get(k, 0) + 1
    return {"total": len(pairs), "by_class": dict(sorted(by.items(), key=lambda kv: -kv[1]))}


def line_length(l):
    return sum(math.hypot(x1 - x0, y1 - y0) for x0, y0, x1, y1 in l.segments())
