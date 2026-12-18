# corners.py
#
# Rounded corners: a point of a line may carry a radius (Line.corners, one per
# point of points(), the ends too; 0 = a square corner, the default). The
# corner is then an arc tangent to the two pieces that meet there, as KiCad's
# arc tracks. The pieces are what is drawn: a plain segment's straight line, a
# meander's lead (its straight run at the end; model/meander.py), so the exit
# from a meander into the next segment can be rounded.
#
# The arc takes from each piece its tangent length t = r * tan(turn / 2):
#   - a plain segment gives all of its length, half when its other end is a
#     rounded corner too (each end gets its half);
#   - a meander gives its lead (what its own rounded corner leaves of it).
# A radius that needs more is lowered to what fits ("applied" < "radius").
# Not rounded (the radius kept, the reason in the status):
#   - a pad (an end), a via (the arc would run on two layers), a branch point
#     J (the branch leaves there), a point of a pair's half (single lines only);
#   - a straight run on (no turn) or a turn back on itself.
# A branch line's part along its trunk is the trunk's: its corners there are
# the trunk's (drawn by the trunk).
#
# apply_corners() gives the drawn polylines of the segments a corner changed
# ({(line key, segment): [(x, y), ...]}: each segment takes its half of the
# arc, split at the arc's middle) and the corners' facts ({(line key, point):
# {"radius", "applied", "arc": [start, mid, end] or None, "status"}}); the
# view draws the first, lengths are measured on it, and the control channel
# reports the second (the arc's three points, as KiCad stores an arc).

import math

ARC_STEPS_QUARTER = 8                   # polyline points per quarter turn of an arc
MIN_TURN = math.radians(0.5)            # a smaller turn: straight on, nothing to round
MAX_TURN = math.radians(179.0)          # a larger one: back on itself


def corner_reason(l, i):
    """Why point i of line l can take no arc ("" = it can)."""
    kinds = l.point_kinds()
    if i <= 0 or i >= len(kinds) - 1:
        return "a pad"
    if kinds[i] == "via":
        return "a via (an arc on two layers)"
    if any(idx == i for idx, _ in l.junctions):
        return "a branch point (J)"
    tunes = l.seg_tunes()
    if isinstance(tunes[i - 1], str) or isinstance(tunes[i], str):
        return "a pair's point (single lines only)"
    return ""


def _unit(dx, dy):
    L = math.hypot(dx, dy)
    return (dx / L, dy / L, L) if L > 1e-12 else (0.0, 0.0, 0.0)


def fillet(p_in, v, p_out, r, room_in, room_out):
    """The arc rounding the corner v between the piece p_in -> v and v -> p_out: (points from its start
    to its end, the applied radius, status). room_in / room_out: how much of each piece it may take."""
    ax, ay, _ = _unit(v[0] - p_in[0], v[1] - p_in[1])
    bx, by, _ = _unit(p_out[0] - v[0], p_out[1] - v[1])
    if (ax, ay) == (0.0, 0.0) or (bx, by) == (0.0, 0.0):
        return None, 0.0, "a zero-length piece"
    turn = math.acos(max(-1.0, min(1.0, ax * bx + ay * by)))
    if turn < MIN_TURN:
        return None, 0.0, "straight on: nothing to round"
    if turn > MAX_TURN:
        return None, 0.0, "turns back on itself"
    tan = math.tan(turn / 2)
    room = min(room_in, room_out)
    status = ""
    if r * tan > room + 1e-9:
        r = room / tan
        status = "limited by the room on the pieces"
    if r <= 1e-6:
        return None, 0.0, "no room on the pieces"
    t = r * tan
    sx, sy = v[0] - ax * t, v[1] - ay * t
    side = 1.0 if ax * by - ay * bx > 0 else -1.0       # turning left (+) or right (-), y down as on the board
    cx, cy = sx - ay * r * side, sy + ax * r * side      # the centre: from the start, square to the piece
    a0 = math.atan2(sy - cy, sx - cx)
    n = max(2, math.ceil(turn / (math.pi / 2) * ARC_STEPS_QUARTER))
    n += n % 2                                          # even: pts[n // 2] is the arc's middle
    pts = [(cx + r * math.cos(a0 + side * turn * k / n), cy + r * math.sin(a0 + side * turn * k / n))
           for k in range(n + 1)]
    pts[-1] = (v[0] + bx * t, v[1] + by * t)            # exact tangent points at both ends
    pts[0] = (sx, sy)
    return pts, r, status


def apply_corners(lines, shapes):
    """({(line key, segment): drawn polyline}, {(line key, point): facts}) of the lines' rounded corners;
    shapes: tuning.resolve()'s (the meanders as drawn)."""
    drawn, info = {}, {}
    for l in lines:
        corners = l.pt_corners()
        if not any(corners):
            continue
        derived = l.derived_points()
        segs = l.segments()
        base = []
        for s, (x0, y0, x1, y1) in enumerate(segs):
            sh = shapes.get((l.key, s))
            base.append(list(sh.pts) if sh and sh.meander else [(x0, y0), (x1, y1)])
        reasons = [corner_reason(l, i) if r > 0 and i not in derived else "" for i, r in enumerate(corners)]
        active = [r > 0 and not reasons[i] and i not in derived for i, r in enumerate(corners)]
        cur = [list(p) for p in base]
        changed = set()
        for i, r in enumerate(corners):
            if r <= 0 or i in derived:
                continue
            fact = {"radius": r, "applied": 0.0, "arc": None, "status": reasons[i]}
            info[(l.key, i)] = fact
            if not active[i]:
                continue
            P, Q = cur[i - 1], cur[i]
            room_in = math.hypot(P[-1][0] - P[-2][0], P[-1][1] - P[-2][1])
            room_out = math.hypot(Q[1][0] - Q[0][0], Q[1][1] - Q[0][1])
            if len(Q) == 2 and i + 1 < len(active) and active[i + 1]:
                room_out /= 2                   # a plain segment between two rounded corners: half each
            pts, applied, status = fillet(P[-2], P[-1], Q[1], r, room_in, room_out)
            fact["status"] = status
            if pts is None:
                continue
            m = len(pts) // 2
            cur[i - 1] = P[:-1] + pts[:m + 1]
            cur[i] = pts[m:] + Q[1:]
            changed |= {i - 1, i}
            fact.update(applied=applied, arc=[pts[0], pts[m], pts[-1]])
        for s in changed:
            drawn[(l.key, s)] = cur[s]
    return drawn, info
