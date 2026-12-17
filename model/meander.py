# meander.py
#
# A length-tuning meander ("удлинитель") on one segment, like KiCad's length
# tuning pattern. Parameters (mm):
#   amplitude: the meander's full height across the segment (+A/2 .. -A/2),
#   spacing:   the step between two neighbouring legs along the segment.
# The segment keeps a straight lead of one spacing at each end; in between
# n = floor((L - 2 * spacing) / spacing) steps of a square wave centered on
# the segment: lead -> up A/2 -> step -> down A -> step -> up A ... -> back to
# the axis -> lead. Its length is L + n * A (the legs; the steps run along).
# A segment too short for one step (n < 1) gets no meander (added 0).
#   corner:    the corners' radius, % of spacing / 2 (KiCad's "corner radius
#              %"): 0 square, 100 round U-turns; each corner an arc tangent
#              to both pieces (never more than half of either). Rounded, the
#              added length is measured on the polyline.
#   bias:      where the wave swings, % of A/2 (the "DC part"): 0 centred on
#              the segment (+-A/2), +100 all to the side of the first leg
#              (0 .. +A), -100 all to the other (0 .. -A), between: uneven.
#              The leads stay on the segment; the legs from / to it are
#              then shorter or longer: the added length is measured on the
#              polyline. A level (crests or troughs) closer to the segment
#              than its two corners need (2 x the radius; a pair: also the
#              centre distance, min_leg) goes onto the segment: no tiny leg
#              (its corners would loop on a pair's offset lines).

import math


def meander_steps(length, spacing):
    if spacing <= 0:
        return 0
    return max(0, int(math.floor((length - 2 * spacing) / spacing + 1e-9)))


def _fillet(pts, r, per_quarter=8):
    """The polyline with every corner rounded: an arc of radius r (at most half of either neighbouring
    piece) tangent to both pieces, as `per_quarter` points a quarter turn."""
    if r <= 0 or len(pts) < 3:
        return list(pts)
    out = [pts[0]]
    for k in range(1, len(pts) - 1):
        (ax, ay), (px, py), (bx, by) = pts[k - 1], pts[k], pts[k + 1]
        la, lb = math.hypot(ax - px, ay - py), math.hypot(bx - px, by - py)
        if la < 1e-12 or lb < 1e-12:
            continue
        d1 = ((ax - px) / la, (ay - py) / la)
        d2 = ((bx - px) / lb, (by - py) / lb)
        cosang = d1[0] * d2[0] + d1[1] * d2[1]
        if cosang < -0.999:                     # straight on: no corner
            out.append((px, py))
            continue
        half = math.acos(max(-1.0, min(1.0, cosang))) / 2       # half the angle between the pieces
        rr = min(r, la / 2 * math.tan(half), lb / 2 * math.tan(half))
        t = rr / math.tan(half)                 # from the corner to the tangent points
        t1 = (px + d1[0] * t, py + d1[1] * t)
        t2 = (px + d2[0] * t, py + d2[1] * t)
        bis = (d1[0] + d2[0], d1[1] + d2[1])
        bl = math.hypot(*bis)
        c = (px + bis[0] / bl * rr / math.sin(half), py + bis[1] / bl * rr / math.sin(half))
        a1 = math.atan2(t1[1] - c[1], t1[0] - c[0])
        a2 = math.atan2(t2[1] - c[1], t2[0] - c[0])
        da = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        turn = math.pi - 2 * half              # the turn's angle: from the geometry, not from atan2 (stable)
        steps = max(2, int(math.ceil(turn / (math.pi / 2) * per_quarter - 1e-6)))
        out += [(c[0] + rr * math.cos(a1 + da * j / steps), c[1] + rr * math.sin(a1 + da * j / steps))
                for j in range(steps + 1)]
    out.append(pts[-1])
    return out


def meander_points(x0, y0, x1, y1, amplitude, spacing, corner=0.0, bias=0.0, min_leg=0.0):
    """The meander's polyline from (x0, y0) to (x1, y1) (the straight segment when it does not fit).
    corner: the corners' radius, % of spacing / 2 (0: square, 100: round turns); bias: the wave's
    middle off the segment, % of A/2, + to the first leg's side (-100..100); min_leg: a level nearer
    the segment than this (or than two corners) goes onto it."""
    L = math.hypot(x1 - x0, y1 - y0)
    n = meander_steps(L, spacing)
    if n < 1 or amplitude <= 0:
        return [(x0, y0), (x1, y1)]
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    vx, vy = -uy, ux                        # across, to the left
    h = amplitude / 2
    o = max(-100.0, min(100.0, bias)) / 100 * h      # the wave's middle, across
    near = max(min_leg, 2 * max(0.0, min(100.0, corner)) / 100 * spacing / 2) - 1e-9
    lv = {s_: (0.0 if abs(h * s_ + o) < near else h * s_ + o) for s_ in (1, -1)}   # crests, troughs
    at = lambda u, v: (x0 + ux * u + vx * v, y0 + uy * u + vy * v)
    pts = [at(0, 0), at(spacing, 0)]
    side = 1
    for i in range(n + 1):
        u = spacing * (1 + i)
        if i == 0:
            pts.append(at(u, lv[side]))
        else:
            pts.append(at(u, lv[side]))         # the step along, then the leg across
            side = -side
            if i < n:
                pts.append(at(u, lv[side]))
    pts.append(at(spacing * (n + 1), 0))
    pts.append(at(L, 0))
    out = [pts[0]]                          # a leg of 0 (a level on the segment): no point twice, none in line
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) > 1e-9:
            if len(out) > 1 and abs((out[-1][0] - out[-2][0]) * (p[1] - out[-1][1]) -
                                    (out[-1][1] - out[-2][1]) * (p[0] - out[-1][0])) < 1e-12 and \
                    (out[-1][0] - out[-2][0]) * (p[0] - out[-1][0]) + (out[-1][1] - out[-2][1]) * (p[1] - out[-1][1]) > 0:
                out[-1] = p                 # straight on: one piece
            else:
                out.append(p)
    f = _fillet(out, max(0.0, min(100.0, corner)) / 100 * spacing / 2)
    res = [f[0]]                            # two arcs meeting at one tangent point: once (a pair's offset kinks)
    for p in f[1:]:
        if abs(p[0] - res[-1][0]) + abs(p[1] - res[-1][1]) > 1e-9:
            res.append(p)
    return res


def meander_added(length, amplitude, spacing, corner=0.0, bias=0.0, min_leg=0.0):
    """mm the meander adds to a segment of `length` (square, no bias: exactly n x amplitude)."""
    if amplitude <= 0 or meander_steps(length, spacing) < 1:
        return 0.0
    if corner <= 0 and not bias:
        return meander_steps(length, spacing) * amplitude
    return polyline_length(meander_points(0.0, 0.0, length, 0.0, amplitude, spacing, corner, bias, min_leg)) - length


def polyline_length(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
