# pairs.py
#
# Differential pairs: where two segments of a pair's nets run coupled, and
# finding pairs by name.
#
# Coupling (KiCad's gap: the space between the tracks' edges): two segments
# on the same layer (or both without one) are coupled where their centers are
# no farther apart than gap + (w1 + w2) / 2 + tolerance. Segment a is sampled
# every `step` mm (its ends included); a run is a stretch of samples within
# that distance of segment b, each with its nearest point on b. The Sandbox
# draws a run as a zigzag across the two tracks: a0 -> b1 -> a2 -> b3 ...

import math
import re


def _closest(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    qx, qy = x0 + t * dx, y0 + t * dy
    return math.hypot(px - qx, py - qy), (qx, qy)


def coupled_runs(a, b, limit, step):
    """a, b: (x0, y0, x1, y1). Runs of [(point on a, nearest point on b)] where they are no farther
    apart than `limit` (centers), a sampled every `step` mm."""
    x0, y0, x1, y1 = a
    L = math.hypot(x1 - x0, y1 - y0)
    n = max(1, int(math.ceil(L / max(step, 1e-6))))
    runs, cur = [], []
    for k in range(n + 1):
        t = k / n
        px, py = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
        d, q = _closest(px, py, *b)
        if d <= limit + 1e-9:
            cur.append(((px, py), q))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


def zigzag(run):
    """The zigzag polyline of a run: a0, b1, a2, b3, ... (one sample: straight across a0 -> b0)."""
    if len(run) == 1:
        return [run[0][0], run[0][1]]
    return [p if k % 2 == 0 else q for k, (p, q) in enumerate(run)]


_SUFFIX = re.compile(r"^(.*?)(_P|_N|\+|-)$", re.IGNORECASE)


def find_pairs(nets, taken=()):
    """[(name, p, n)] for nets named alike but for a trailing _P / _N (or + / -), none of them in `taken`.
    The name: the common part after the last '/'."""
    by_base = {}
    for net in nets:
        m = _SUFFIX.match(net)
        if m and net not in taken:
            pos = m.group(2).upper() in ("_P", "+")
            by_base.setdefault(m.group(1), {})["p" if pos else "n"] = net
    out = []
    for base, d in sorted(by_base.items()):
        if "p" in d and "n" in d:
            out.append((base.rsplit("/", 1)[-1] or base, d["p"], d["n"]))
    return out
