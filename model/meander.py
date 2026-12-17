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
#   orthogonal: the meander along the horizontal or the vertical (the
#              larger of |dx|, |dy|) instead of along the segment: leads on
#              that axis at the two ends' heights, legs square to it, the
#              band centred between the ends' heights (bias moves it); the
#              first and the last leg take the height difference (a leg too
#              short for its corners: that step lies on the lead). Does not
#              fit while the ends are farther apart across than the
#              amplitude, or the length along the axis is too short.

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


def meander_axis(x0, y0, x1, y1, orthogonal=False):
    """The meander's frame: ((ux, uy) its axis, a unit vector; L the length along it; Lv the end across
    it, to the left). Along: the segment itself (Lv 0). Orthogonal: horizontal when |dx| >= |dy|, else
    vertical, in the segment's direction."""
    dx, dy = x1 - x0, y1 - y0
    if not orthogonal:
        L = math.hypot(dx, dy)
        return ((dx / L, dy / L) if L > 1e-12 else (1.0, 0.0)), L, 0.0
    ux, uy = ((1.0 if dx >= 0 else -1.0), 0.0) if abs(dx) >= abs(dy) else (0.0, (1.0 if dy >= 0 else -1.0))
    return (ux, uy), dx * ux + dy * uy, dx * -uy + dy * ux


def ortho_error(x0, y0, x1, y1, amplitude, spacing):
    """Why an orthogonal meander does not fit on the segment, or ""."""
    _, L, Lv = meander_axis(x0, y0, x1, y1, True)
    if meander_steps(L, spacing) < 1:
        return f"{L:.3f} mm along the axis: too short for one step"
    if abs(Lv) > amplitude + 1e-9:
        return f"the ends {abs(Lv):.3f} mm apart across > amplitude {amplitude:.3f}"
    return ""


def meander_points(x0, y0, x1, y1, amplitude, spacing, corner=0.0, bias=0.0, min_leg=0.0, orthogonal=False):
    """The meander's polyline from (x0, y0) to (x1, y1) (the straight segment when it does not fit).
    corner: the corners' radius, % of spacing / 2 (0: square, 100: round turns); bias: the wave's
    middle off the segment, % of A/2, + to the first leg's side (-100..100); min_leg: a level nearer
    the segment than this (or than two corners) goes onto it. orthogonal: along the horizontal or the
    vertical (meander_axis) instead of the segment: the leads on it at the two ends' heights, the band
    centred between them (bias moves it), the first and the last leg take the difference; does not fit
    (ortho_error) while the ends are farther apart across than the amplitude."""
    (ux, uy), L, Lv = meander_axis(x0, y0, x1, y1, orthogonal)
    n = meander_steps(L, spacing)
    if n < 1 or amplitude <= 0 or abs(Lv) > amplitude + 1e-9:
        return [(x0, y0), (x1, y1)]
    vx, vy = -uy, ux                        # across, to the left
    h = amplitude / 2
    o = max(-100.0, min(100.0, bias)) / 100 * h      # the wave's middle, across (from the ends' middle)
    near = max(min_leg, 2 * max(0.0, min(100.0, corner)) / 100 * spacing / 2) - 1e-9
    m = Lv / 2 + o
    if orthogonal:
        lv = {s_: m + h * s_ for s_ in (1, -1)}
    else:                                   # a level near the segment goes onto it (crests, troughs)
        lv = {s_: (0.0 if abs(h * s_ + o) < near else h * s_ + o) for s_ in (1, -1)}
    uv = [(0.0, 0.0), (spacing, 0.0)]
    side = 1
    for i in range(n + 1):
        u = spacing * (1 + i)
        if i == 0:
            uv.append((u, lv[side]))
        else:
            uv.append((u, lv[side]))            # the step along, then the leg across
            side = -side
            if i < n:
                uv.append((u, lv[side]))
    uv += [(spacing * (n + 1), Lv), (L, Lv)]
    if orthogonal:                          # a first / last leg too short for its corners: that step on the lead
        if abs(uv[2][1]) < near:
            uv[2], uv[3] = (uv[2][0], 0.0), (uv[3][0], 0.0)
        if abs(uv[-3][1] - Lv) < near:
            uv[-4], uv[-3] = (uv[-4][0], Lv), (uv[-3][0], Lv)
    pts = [(x0 + ux * u + vx * v, y0 + uy * u + vy * v) for u, v in uv]
    pts[-1] = (x1, y1)                      # exactly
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
