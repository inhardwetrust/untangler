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

import math


def meander_steps(length, spacing):
    if spacing <= 0:
        return 0
    return max(0, int(math.floor((length - 2 * spacing) / spacing + 1e-9)))


def meander_points(x0, y0, x1, y1, amplitude, spacing):
    """The meander's polyline from (x0, y0) to (x1, y1) (the straight segment when it does not fit)."""
    L = math.hypot(x1 - x0, y1 - y0)
    n = meander_steps(L, spacing)
    if n < 1 or amplitude <= 0:
        return [(x0, y0), (x1, y1)]
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    vx, vy = -uy, ux                        # across, to the left
    h = amplitude / 2
    at = lambda u, v: (x0 + ux * u + vx * v, y0 + uy * u + vy * v)
    pts = [at(0, 0), at(spacing, 0)]
    side = 1
    for i in range(n + 1):
        u = spacing * (1 + i)
        if i == 0:
            pts.append(at(u, h * side))
        else:
            pts.append(at(u, h * side))     # the step along, then the leg across
            side = -side
            if i < n:
                pts.append(at(u, h * side))
    pts.append(at(spacing * (n + 1), 0))
    pts.append(at(L, 0))
    return pts


def meander_added(length, amplitude, spacing):
    """mm the meander adds to a segment of `length`."""
    return meander_steps(length, spacing) * amplitude if amplitude > 0 else 0.0


def polyline_length(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
