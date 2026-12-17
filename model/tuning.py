# tuning.py
#
# The drawn shape of every tuned segment, single and paired, in one place:
# the view draws it, Properties / net length / the control channel measure
# it, so the lengths agree everywhere.
#
# A segment's tune entry (Line.tunes, session paths):
#   None                         no meander
#   (amplitude, spacing, corner, off[, bias[, orthogonal]])   its own meander (model/meander.py);
#                                off = 1: suppressed (drawn straight, kept);
#                                bias: the wave's middle off the segment, % of A/2;
#                                orthogonal = 1: along the horizontal / vertical
#   "PM1"                        one half of a pair: the link's id.
# A pair links one segment of each net of a diff pair (exactly two segments
# carry the id): the two are one pair track. Pairing aligns their ends
# (align()) and the view moves a point's twin with it; no points are added
# to or removed from them (unpair first). The link (Session.pair_tunes)
# holds (amplitude, spacing, corner, off, meander, bias, orthogonal): meander 0: no
# meander (the two drawn straight); 1: one meander on both (a pair
# meander), never one per half. Unpairing drops the link and its meander.
# The pair meander is built on the centre line between the two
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
# align() puts a pair's four ends exactly at the pair's centre distance
# across the centre line (at a point shared by two pairs, a chain, mitred:
# the offset of the centre polyline); an end on a pad stays, its twin goes
# to the centre distance from it. Only the pairs it is given: a pair read
# from a file stays as it is until it is touched (paired, dragged).
#
# The meander's area (Shape.box): the rectangle along the segment (a pair:
# along its centre line) that the meander's copper takes, legs and track
# width included, clearance not; known also while it is not drawn
# (suppressed, broken by the ends' gap), so one sees what room it
# needs before turning it on. None when it does not fit.
#
# Bias (both kinds): the wave's middle moved across, % of A/2, + to the
# first leg's side: 0 as before (+-A/2), +-100 all to one side, between
# uneven. A pair's is on its centre line (the first leg's side of the line
# from the first half's start).
#
# Orientation (both kinds): along the segment (0), or orthogonal (1): along
# the horizontal or the vertical, whichever the segment runs more along
# (model/meander.py: the band between the ends' heights, the first and the
# last leg take the difference; does not fit while the ends are farther
# apart across than the amplitude: the reason in the status). A pair's is
# on its centre line; its area then has that axis.
#
# params() gives every tune entry as one 7-tuple
# (amplitude, spacing, corner, off, meander, bias, orthogonal); a single
# meander's meander is 1. TUNE_KEYS names its places (the Properties / edit
# names).
#
# resolve() gives {(line key, segment): Shape}, for every tuned or paired
# segment (a pair without a meander: straight, kind "pair").

import math
from dataclasses import dataclass

from model.meander import meander_axis, meander_points, ortho_error, polyline_length


@dataclass
class Shape:
    pts: list                       # the polyline from the segment's start to its end (line direction)
    added: float = 0.0              # mm over the straight segment
    kind: str = "single"            # single | pair
    status: str = ""                # "" | "off" | "does not fit" | "broken: <why>"
    partner: tuple = None           # pair: (line key, segment) of the other half
    link: str = ""                  # pair: the link id
    params: tuple = None            # (amplitude, spacing, corner, off, meander, bias, orthogonal)
    skew: float = 0.0               # pair: this line's tuned segment minus the partner's (mm)
    flip: bool = False              # pair: the partner runs the other way (its end meets this start)
    box: dict = None                # the meander's area (see meander_box), None: does not fit

    @property
    def meander(self):
        """Drawn as a meander (not straight)."""
        return len(self.pts) > 2


TUNE_KEYS = ("tune_amp", "tune_spacing", "tune_corner", "tune_off", "tune_meander", "tune_bias", "tune_orient")


def is_pair(t):
    return isinstance(t, str) and bool(t)


def link_norm(t):
    """A pair link's values: (amplitude, spacing, corner, off, meander, bias, orthogonal)."""
    t = tuple(float(c) for c in t)
    return t + (0.0,) * (7 - len(t)) if len(t) < 7 else t[:7]


def has_meander(p):
    """params() p carries a meander (a single one, or a pair's that is on)."""
    return bool(p and p[4])


def params(t, pair_tunes=None):
    """(amplitude, spacing, corner, off, meander, bias, orthogonal) of a tune entry (a pair's from its link),
    or None."""
    if not t:
        return None
    if is_pair(t):
        p = (pair_tunes or {}).get(t)
        return link_norm(p) if p else None
    t = tuple(float(c) for c in t)
    t = t + (0.0,) * (6 - len(t)) if len(t) < 6 else t[:6]
    return t[:4] + (1.0, t[4], t[5])


def single_entry(p):
    """A single meander's tune entry from params' 7-tuple: (a, s, corner, off), with bias (.., bias), with
    orthogonal (.., bias, orthogonal)."""
    p = tuple(p) + (0.0,) * 3
    return p[:4] + ((p[5], p[6]) if p[6] else (p[5],) if p[5] else ())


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


def meander_box(c0, c1, polylines, half, axis=None):
    """The rectangle the meander's copper takes, in the frame of c0 -> c1 (or of the unit `axis` from
    c0: an orthogonal meander): along, from the first to the last point leaving the straight runs at
    the two ends (rounded corners leave them before the first leg), across,
    all of it; widened by `half` (half a track). polylines: the meander's lines (a pair: both),
    straight when it does not fit. {"along", "across": its size (mm), "corners": 4 (x, y),
    "bounds": [x min, y min, x max, y max]}, or None (does not fit)."""
    L = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
    if L < 1e-9:
        return None
    ux, uy = axis if axis else ((c1[0] - c0[0]) / L, (c1[1] - c0[1]) / L)
    us, vs = [], []
    for pts in polylines:
        uv = [((x - c0[0]) * ux + (y - c0[1]) * uy, (x - c0[0]) * -uy + (y - c0[1]) * ux) for x, y in pts]
        run, end = uv[0][1], uv[-1][1]
        legs = [u for u, v in uv if abs(v - run) > 1e-6 and abs(v - end) > 1e-6]
        if not legs:
            return None
        us += legs; vs += [v for _, v in uv]
    u0, u1, v0, v1 = min(us) - half, max(us) + half, min(vs) - half, max(vs) + half
    r = lambda x: round(x, 4)
    corners = [(r(c0[0] + ux * u - uy * v), r(c0[1] + uy * u + ux * v)) for u, v in
               ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    return {"along": r(u1 - u0), "across": r(v1 - v0), "corners": corners,
            "bounds": [min(xs), min(ys), max(xs), max(ys)]}


def _single(seg, t, w=0.0):
    x0, y0, x1, y1 = seg
    a, s, c, off, _, bias, orth = t
    pts = meander_points(x0, y0, x1, y1, a, s, c, bias, 0.0, orth)
    axis = meander_axis(x0, y0, x1, y1, True)[0] if orth else None
    box = meander_box((x0, y0), (x1, y1), [pts], w / 2, axis)     # known also while suppressed
    if off:
        return Shape([(x0, y0), (x1, y1)], 0.0, "single", "off", params=t, box=box)
    why = ortho_error(x0, y0, x1, y1, a, s) if orth else ""
    st = "" if len(pts) > 2 else "does not fit" + (": " + why if why else "")
    return Shape(pts, polyline_length(pts) - _seg_len(*seg), "single", st, params=t, box=box)


def resolve(lines, pair_tunes, diff_pairs, tolerance, width):
    """{(line key, segment): Shape} of every tuned segment.
    diff_pairs: [(net p, net n, gap)]; width(net, width class) -> mm."""
    out = {}
    boxes = {}                              # pair link id -> its area
    members = {}                            # link id -> [(line, s)]
    for l in lines:
        segs = l.segments()
        for s, t in enumerate(l.seg_tunes()):
            if not t:
                continue
            if is_pair(t):
                members.setdefault(t, []).append((l, s))
            else:
                out[(l.key, s)] = _single(segs[s], params(t), width(l.net, l.seg_widths()[s]))
    gap_of = {}
    for p, n, g in diff_pairs:
        gap_of[frozenset((p, n))] = g
    for link, mem in members.items():
        t = params(link, pair_tunes)
        straight = lambda l, s, why, partner=None, flip=False, skew=0.0: Shape(
            [tuple(l.segments()[s][:2]), tuple(l.segments()[s][2:])], 0.0, "pair", why,
            partner=partner, link=link, params=t, flip=flip, skew=skew)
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
        flip = _flip(la.segments()[sa], lb.segments()[sb])
        if flip:                            # b runs the other way: work with it turned
            b0x, b0y, b1x, b1y = b1x, b1y, b0x, b0y
        wa = width(la.net, la.seg_widths()[sa])
        wb = width(lb.net, lb.seg_widths()[sb])
        cd = gap + (wa + wb) / 2            # centre to centre
        c0 = ((a0x + b0x) / 2, (a0y + b0y) / 2)
        c1 = ((a1x + b1x) / 2, (a1y + b1y) / 2)
        A, S, C, off = t[:4]
        r = C / 100 * S / 2
        if 0 < r < cd / 2:                  # the inner line needs a radius >= 0
            C = min(100.0, cd / 2 / (S / 2) * 100)
        orth = t[6]
        centre = meander_points(c0[0], c0[1], c1[0], c1[1], A, S, C, t[5], cd, orth)
        # its area, known also while not drawn (suppressed, broken by the ends' gap)
        boxes[link] = meander_box(c0, c1, [offset_polyline(centre, cd / 2), offset_polyline(centre, -cd / 2)],
                                  max(wa, wb) / 2, meander_axis(*c0, *c1, True)[0] if orth else None) \
            if len(centre) > 2 else None
        if not t[4]:                        # paired, no meander: straight
            d = _seg_len(*la.segments()[sa]) - _seg_len(*lb.segments()[sb])
            out[(la.key, sa)] = straight(la, sa, "", pa, flip, d)
            out[(lb.key, sb)] = straight(lb, sb, "", pb, flip, -d)
            continue
        e0 = math.hypot(a0x - b0x, a0y - b0y) - (wa + wb) / 2
        e1 = math.hypot(a1x - b1x, a1y - b1y) - (wa + wb) / 2
        if e0 > gap + tolerance + 1e-9 or e1 > gap + tolerance + 1e-9:
            why = f"the ends are {e0:.3f} / {e1:.3f} mm apart (gap {gap:.3f} + {tolerance:.3f})"
        elif S < gap + cd + max(wa, wb) - 1e-9:
            why = f"spacing {S:.3f} < {gap + cd + max(wa, wb):.3f} (two lines and the gap per leg)"
        if why:
            out[(la.key, sa)] = straight(la, sa, "broken: " + why, pa, flip)
            out[(lb.key, sb)] = straight(lb, sb, "broken: " + why, pb, flip)
            continue
        if off:
            out[(la.key, sa)] = straight(la, sa, "off", pa)
            out[(lb.key, sb)] = straight(lb, sb, "off", pb)
            continue
        L = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
        if len(centre) <= 2 or L < 1e-9:
            why = ortho_error(*c0, *c1, A, S) if orth else ""
            why = "does not fit" + (": " + why if why else "")
            out[(la.key, sa)] = straight(la, sa, why, pa)
            out[(lb.key, sb)] = straight(lb, sb, why, pb)
            continue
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
                                  skew=la_len - lb_len, flip=flip)
        out[(lb.key, sb)] = Shape(pb_pts, lb_len - _seg_len(*lb.segments()[sb]), "pair", "", pb, link, t,
                                  skew=lb_len - la_len, flip=flip)
    for sh in out.values():                 # a pair's two halves: one area
        if sh.kind == "pair" and sh.link in boxes:
            sh.box = boxes[sh.link]
    return out


def _flip(sa, sb):
    """Segment b (x0, y0, x1, y1) runs against segment a: b's end is nearer a's start."""
    a0x, a0y, a1x, a1y = sa
    b0x, b0y, b1x, b1y = sb
    return math.hypot(a0x - b1x, a0y - b1y) + math.hypot(a1x - b0x, a1y - b0y) < \
        math.hypot(a0x - b0x, a0y - b0y) + math.hypot(a1x - b1x, a1y - b1y)


def _members(lines):
    out = {}
    for l in lines:
        for s, t in enumerate(l.seg_tunes()):
            if is_pair(t):
                out.setdefault(t, []).append((l, s))
    return out


def members(lines, links=None):
    """{link id: [(line, segment)]} of the pairs on the lines (only `links` when given)."""
    out = _members(lines)
    return {k: v for k, v in out.items() if links is None or k in links}


def align(mem, diff_pairs, width):
    """{line key: new mid points} putting the given pairs ({link: [(line, s), (line, s)]}, see members())
    exactly at their centre distance across their centre line (the centres of the ends stay); a point
    shared by two of them (a chain) is mitred; an end on a pad stays, its twin goes to the centre
    distance from it. Pairs that are no pair (not two halves, not one diff pair) are left as they are."""
    gap_of = {frozenset((p, n)): g for p, n, g in diff_pairs}
    groups = {}                                 # (key a, point a, key b, point b) -> [centre, [unit to a], [cd], A, B]
    by_key = {}
    for link, m in mem.items():
        if len(m) != 2:
            continue
        (la, sa), (lb, sb) = m
        gap = gap_of.get(frozenset((la.net, lb.net)))
        if gap is None or la.net == lb.net:
            continue
        by_key[la.key], by_key[lb.key] = la, lb
        flip = _flip(la.segments()[sa], lb.segments()[sb])
        ib0, ib1 = (sb + 1, sb) if flip else (sb, sb + 1)
        pa, pb = la.points(), lb.points()
        A0, A1, B0, B1 = pa[sa], pa[sa + 1], pb[ib0], pb[ib1]
        c0 = ((A0[0] + B0[0]) / 2, (A0[1] + B0[1]) / 2)
        c1 = ((A1[0] + B1[0]) / 2, (A1[1] + B1[1]) / 2)
        L = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
        if L < 1e-9:
            continue
        ux, uy = (c1[0] - c0[0]) / L, (c1[1] - c0[1]) / L
        side = ((A0[0] - c0[0]) * -uy + (A0[1] - c0[1]) * ux) + ((A1[0] - c1[0]) * -uy + (A1[1] - c1[1]) * ux)
        sg = 1.0 if side >= 0 else -1.0
        va = (-uy * sg, ux * sg)
        cd = gap + (width(la.net, la.seg_widths()[sa]) + width(lb.net, lb.seg_widths()[sb])) / 2
        for ia, ib, c, A, B in ((sa, ib0, c0, A0, B0), (sa + 1, ib1, c1, A1, B1)):
            g = groups.setdefault((la.key, ia, lb.key, ib), [c, [], [], A, B])
            g[1].append(va); g[2].append(cd)
    mids = {}
    for (ka, ia, kb, ib), (c, vs, cds, A, B) in groups.items():
        vx, vy = sum(v[0] for v in vs), sum(v[1] for v in vs)
        L = math.hypot(vx, vy)
        if L < 1e-9:
            continue
        vx, vy = vx / L, vy / L
        cos = max(0.3, min(vx * v[0] + vy * v[1] for v in vs))
        h = sum(cds) / len(cds) / 2 / cos
        pad_a = not 1 <= ia <= len(by_key[ka].mid)
        pad_b = not 1 <= ib <= len(by_key[kb].mid)
        if pad_a and pad_b:
            continue
        if pad_a:                               # a stays: b at the centre distance from it
            pos = {kb: (B, (A[0] - 2 * vx * h, A[1] - 2 * vy * h))}
        elif pad_b:
            pos = {ka: (A, (B[0] + 2 * vx * h, B[1] + 2 * vy * h))}
        else:
            pos = {ka: (A, (c[0] + vx * h, c[1] + vy * h)), kb: (B, (c[0] - vx * h, c[1] - vy * h))}
        for key, i in ((ka, ia), (kb, ib)):
            if key in pos and 1 <= i <= len(by_key[key].mid):
                m = mids.setdefault(key, [tuple(p) for p in by_key[key].mid])
                x, y = pos[key][1]
                m[i - 1] = (round(x, 4), round(y, 4))
    return {k: m for k, m in mids.items() if m != [tuple(p) for p in by_key[k].mid]}
