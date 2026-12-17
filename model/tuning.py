# tuning.py
#
# The drawn shape of every tuned segment, single and paired, in one place:
# the view draws it, Properties / net length / the control channel measure
# it, so the lengths agree everywhere.
#
# A segment's tune entry (Line.tunes, session paths):
#   None                         no meander
#   (amplitude, spacing, corner, off)   its own meander (model/meander.py);
#                                off = 1: suppressed (drawn straight, kept)
#   "PM1"                        one half of a pair meander: the link's id.
# A pair meander links one segment of each net of a diff pair; its
# parameters (amplitude, spacing, corner, off) live in the link
# (Session.pair_tunes), not in either segment. Exactly two segments carry
# the id. The meander is built on the centre line between the two
# segments' starts and ends, and drawn as two lines at the pair's spacing
# (gap + the widths: centre to centre), so both keep the gap. It is built
# only while:
#   - the two segments are of the two nets of one diff pair, on one layer;
#   - at both ends their edges are no farther apart than the pair's gap +
#     the tolerance (the coupling rule of the zigzags);
#   - spacing leaves at least the gap between neighbouring legs
#     (spacing >= gap + centre distance + width).
# Otherwise it is "broken": drawn straight, flagged, kept (never dropped
# silently). Rounded corners need a radius of at least half the centre
# distance on the centre line (the inner line's radius may not go below
# 0): a smaller one is raised to that.
#
# resolve() gives {(line key, segment): Shape}, only for tuned segments.

import math
from dataclasses import dataclass

from model.meander import meander_points, meander_steps, polyline_length


@dataclass
class Shape:
    pts: list                       # the polyline from the segment's start to its end (line direction)
    added: float = 0.0              # mm over the straight segment
    kind: str = "single"            # single | pair
    status: str = ""                # "" | "off" | "does not fit" | "broken: <why>"
    partner: tuple = None           # pair: (line key, segment) of the other half
    link: str = ""                  # pair: the link id
    params: tuple = None            # (amplitude, spacing, corner, off)
    skew: float = 0.0               # pair: this line's tuned segment minus the partner's (mm)

    @property
    def meander(self):
        """Drawn as a meander (not straight)."""
        return len(self.pts) > 2


def is_pair(t):
    return isinstance(t, str) and bool(t)


def params(t, pair_tunes=None):
    """(amplitude, spacing, corner, off) of a tune entry (a pair's from its link), or None."""
    if not t:
        return None
    if is_pair(t):
        p = (pair_tunes or {}).get(t)
        return tuple(p) if p else None
    t = tuple(float(c) for c in t)
    return t + (0.0,) * (4 - len(t)) if len(t) < 4 else t[:4]


def _clean(pts, eps=1e-6):
    """Without the points that repeat the one before (an end that is already on the offset line)."""
    out = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > eps:
            out.append(p)
    if len(out) > 1 and math.hypot(pts[-1][0] - out[-1][0], pts[-1][1] - out[-1][1]) <= eps:
        out[-1] = pts[-1]                   # keep the exact end
    return out


def _seg_len(x0, y0, x1, y1):
    return math.hypot(x1 - x0, y1 - y0)


def offset_polyline(pts, d):
    """The polyline moved d to its left (mitred corners)."""
    out = []
    n = len(pts)
    for k in range(n):
        normals = []
        for a, b in ((k - 1, k), (k, k + 1)):
            if 0 <= a and b < n:
                dx, dy = pts[b][0] - pts[a][0], pts[b][1] - pts[a][1]
                L = math.hypot(dx, dy)
                if L > 1e-12:
                    normals.append((-dy / L, dx / L))
        if not normals:
            out.append(pts[k])
            continue
        nx = sum(v[0] for v in normals); ny = sum(v[1] for v in normals)
        L = math.hypot(nx, ny)
        if L < 1e-9:                        # a U-turn in place: the first normal
            nx, ny = normals[0]
            L = 1.0
        nx, ny = nx / L, ny / L
        cos = max(0.2, nx * normals[0][0] + ny * normals[0][1])
        out.append((pts[k][0] + nx * d / cos, pts[k][1] + ny * d / cos))
    return out


def _single(seg, t):
    x0, y0, x1, y1 = seg
    a, s, c, off = t
    if off:
        return Shape([(x0, y0), (x1, y1)], 0.0, "single", "off", params=t)
    pts = meander_points(x0, y0, x1, y1, a, s, c)
    st = "" if len(pts) > 2 else "does not fit"
    return Shape(pts, polyline_length(pts) - _seg_len(*seg), "single", st, params=t)


def resolve(lines, pair_tunes, diff_pairs, tolerance, width):
    """{(line key, segment): Shape} of every tuned segment.
    diff_pairs: [(net p, net n, gap)]; width(net, width class) -> mm."""
    out = {}
    members = {}                            # link id -> [(line, s)]
    for l in lines:
        segs = l.segments()
        for s, t in enumerate(l.seg_tunes()):
            if not t:
                continue
            if is_pair(t):
                members.setdefault(t, []).append((l, s))
            else:
                out[(l.key, s)] = _single(segs[s], params(t))
    gap_of = {}
    for p, n, g in diff_pairs:
        gap_of[frozenset((p, n))] = g
    for link, mem in members.items():
        t = params(link, pair_tunes)
        straight = lambda l, s, why, partner=None: Shape(
            [tuple(l.segments()[s][:2]), tuple(l.segments()[s][2:])], 0.0, "pair", why,
            partner=partner, link=link, params=t)
        if t is None or len(mem) != 2:
            for l, s in mem:
                out[(l.key, s)] = straight(l, s, "broken: " + ("no such pair meander" if t is None
                                                               else "its other half is gone (or its net hidden)"))
            continue
        (la, sa), (lb, sb) = mem
        pa, pb = (lb.key, sb), (la.key, sa)
        gap = gap_of.get(frozenset((la.net, lb.net)))
        why = ""
        if la.net == lb.net or gap is None:
            why = "the two nets are not one diff pair"
        elif la.seg_layers()[sa] != lb.seg_layers()[sb]:
            why = "the halves are on different layers"
        if why:
            out[(la.key, sa)] = straight(la, sa, "broken: " + why, pa)
            out[(lb.key, sb)] = straight(lb, sb, "broken: " + why, pb)
            continue
        a0x, a0y, a1x, a1y = la.segments()[sa]
        b0x, b0y, b1x, b1y = lb.segments()[sb]
        flip = math.hypot(a0x - b1x, a0y - b1y) + math.hypot(a1x - b0x, a1y - b0y) < \
            math.hypot(a0x - b0x, a0y - b0y) + math.hypot(a1x - b1x, a1y - b1y)
        if flip:                            # b runs the other way: work with it turned
            b0x, b0y, b1x, b1y = b1x, b1y, b0x, b0y
        wa = width(la.net, la.seg_widths()[sa])
        wb = width(lb.net, lb.seg_widths()[sb])
        cd = gap + (wa + wb) / 2            # centre to centre
        e0 = math.hypot(a0x - b0x, a0y - b0y) - (wa + wb) / 2
        e1 = math.hypot(a1x - b1x, a1y - b1y) - (wa + wb) / 2
        A, S, C, off = t
        if e0 > gap + tolerance + 1e-9 or e1 > gap + tolerance + 1e-9:
            why = f"the ends are {e0:.3f} / {e1:.3f} mm apart (gap {gap:.3f} + {tolerance:.3f})"
        elif S < gap + cd + max(wa, wb) - 1e-9:
            why = f"spacing {S:.3f} < {gap + cd + max(wa, wb):.3f} (two lines and the gap per leg)"
        if why:
            out[(la.key, sa)] = straight(la, sa, "broken: " + why, pa)
            out[(lb.key, sb)] = straight(lb, sb, "broken: " + why, pb)
            continue
        if off:
            out[(la.key, sa)] = straight(la, sa, "off", pa)
            out[(lb.key, sb)] = straight(lb, sb, "off", pb)
            continue
        c0 = ((a0x + b0x) / 2, (a0y + b0y) / 2)
        c1 = ((a1x + b1x) / 2, (a1y + b1y) / 2)
        r = C / 100 * S / 2
        if 0 < r < cd / 2:                  # the inner line needs a radius >= 0
            C = min(100.0, cd / 2 / (S / 2) * 100)
        L = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
        if meander_steps(L, S) < 1 or L < 1e-9:
            out[(la.key, sa)] = straight(la, sa, "does not fit", pa)
            out[(lb.key, sb)] = straight(lb, sb, "does not fit", pb)
            continue
        centre = meander_points(c0[0], c0[1], c1[0], c1[1], A, S, C)
        ux, uy = (c1[0] - c0[0]) / L, (c1[1] - c0[1]) / L
        left = (a0x - c0[0]) * -uy + (a0y - c0[1]) * ux > 0     # a on the centre line's left
        da = cd / 2 if left else -cd / 2
        pa_pts = [(a0x, a0y)] + offset_polyline(centre, da) + [(a1x, a1y)]
        pb_pts = [(b0x, b0y)] + offset_polyline(centre, -da) + [(b1x, b1y)]
        pa_pts, pb_pts = _clean(pa_pts), _clean(pb_pts)
        if flip:
            pb_pts = pb_pts[::-1]
        la_len, lb_len = polyline_length(pa_pts), polyline_length(pb_pts)
        out[(la.key, sa)] = Shape(pa_pts, la_len - _seg_len(*la.segments()[sa]), "pair", "", pa, link, t,
                                  skew=la_len - lb_len)
        out[(lb.key, sb)] = Shape(pb_pts, lb_len - _seg_len(*lb.segments()[sb]), "pair", "", pb, link, t,
                                  skew=lb_len - la_len)
    return out
