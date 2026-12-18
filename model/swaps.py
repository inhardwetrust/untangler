# swaps.py
#
# Local schematic swaps: a swap exchanges the nets of two pads ("U6.B8",
# "U6.D7"). The session keeps them in order, not yet in KiCad; the board the
# window draws is KiCad's board with them applied. "Apply swaps to KiCad"
# writes them into the schematic (and the board's copper), then they are gone
# from the session.
#
# A line's points stay with the line: the line o -> p becomes o -> q, its
# points and layers listed from o as before.

from dataclasses import replace


def pad_nets(board):
    return {f"{ref}.{p.number}": p.net for ref, fp in board.footprints.items() for p in fp.pads}


def final_nets(board, swaps):
    """{pad id: net} of the pads whose net the swaps change (in order; a pad swapped back is left out)."""
    nets = pad_nets(board)
    cur = {}
    for p, q in swaps:
        a, b = cur.get(p, nets.get(p)), cur.get(q, nets.get(q))
        cur[p], cur[q] = b, a
    return {k: v for k, v in cur.items() if v != nets.get(k) and v is not None}


def apply_swaps(board, swaps):
    """KiCad's board with the swaps applied (a copy; the footprints not touched are shared)."""
    changes = final_nets(board, swaps)
    if not changes:
        return board
    fps = dict(board.footprints)
    for ref in {k.split(".", 1)[0] for k in changes}:
        fp = fps[ref]
        fps[ref] = replace(fp, pads=[replace(p, net=changes.get(f"{ref}.{p.number}", p.net)) for p in fp.pads])
    return replace(board, footprints=fps)


def rekey_branches(branches, p, q):
    """Session branches after swapping pads p and q: the line keys moved like the paths'."""
    swap = {p: q, q: p}
    rk = lambda key: "|".join(sorted(swap.get(e, e) for e in key.split("|")))
    return {rk(k): (rk(t), at) for k, (t, at) in branches.items()}


def rekey_paths(paths, p, q):
    """Session paths after swapping pads p and q: a line o -> p is now o -> q (and back)."""
    swap = {p: q, q: p}
    out = {}
    for key, v in paths.items():
        start, pts, lay, wid, vs, tn, cr = (tuple(v) + ([], [], [], [], []))[:7]
        a, b = key.split("|")
        a2, b2 = swap.get(a, a), swap.get(b, b)
        out["|".join(sorted((a2, b2)))] = (swap.get(start, start), list(pts), list(lay), list(wid), list(vs),
                                           list(tn), list(cr))
    return out
