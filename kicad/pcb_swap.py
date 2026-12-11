# pcb_swap.py
#
# The board side of a swap: a pad gets another net, and the copper hanging on
# that pad (its "chain": tracks and vias of the pad's old net reached from the
# pad, not going through another pad: a dogbone, a stub) gets it too.
# A chain that reaches another pad is a conflict: it is reported and not
# renamed past that pad.
#
# Two ways to write it:
# - into the .kicad_pcb text (the board is not open in KiCad): pads and chains;
# - into the board open in KiCad (IPC API, one commit): the chains only; the
#   pads follow with "Update PCB from Schematic" (F8) after the schematic.

import math
import re

TOL = 0.01


def _key(x, y):
    return (round(x, 3), round(y, 3))


def pads_by_id(board):
    out = {}
    for ref, fp in board.footprints.items():
        for p in fp.pads:
            out.setdefault(f"{ref}.{p.number}", p)
    return out


def chain(board, pad_id):
    """(track indices, via indices, other pads reached) of the copper on pad_id's net hanging on it."""
    pads = pads_by_id(board)
    start = pads[pad_id]
    net = start.net
    tracks = [(i, t) for i, t in enumerate(board.tracks) if t.net == net]
    vias = [(i, v) for i, v in enumerate(board.vias) if v.net == net]
    others = [(pid, p) for pid, p in pads.items() if pid != pad_id]

    def pad_at(x, y, layer):
        for pid, p in others:
            if (layer is None or layer in p.layers) and math.hypot(p.x - x, p.y - y) <= max(p.sx, p.sy) / 2:
                return pid
        return None

    got_t, got_v, conflicts = set(), set(), set()
    todo = [((start.x, start.y), set(start.layers), max(start.sx, start.sy) / 2)]
    while todo:
        (x, y), layers, tol = todo.pop()
        for i, t in tracks:
            if i in got_t or (layers and t.layer not in layers):
                continue
            for (ax, ay), (bx, by) in (((t.x0, t.y0), (t.x1, t.y1)), ((t.x1, t.y1), (t.x0, t.y0))):
                if math.hypot(ax - x, ay - y) <= tol:
                    got_t.add(i)
                    other = pad_at(bx, by, t.layer)
                    if other:
                        conflicts.add(other)
                    else:
                        todo.append(((bx, by), {t.layer}, TOL))
                    break
        for i, v in vias:
            if i not in got_v and math.hypot(v.x - x, v.y - y) <= max(tol, v.d / 2):
                got_v.add(i)
                todo.append(((v.x, v.y), set(), v.d / 2))      # a via joins every layer
    return sorted(got_t), sorted(got_v), sorted(conflicts)


def plan(board, renames):
    """renames: {pad id: new net} -> [(pad id, old net, new net, track indices, via indices, conflicts)]."""
    pads = pads_by_id(board)
    out = []
    for pid, new in renames.items():
        if pid not in pads:
            raise KeyError(f"{pid}: no such pad on the board")
        t, v, c = chain(board, pid)
        out.append((pid, pads[pid].net, new, t, v, c))
    return out


# ---- the .kicad_pcb text ----
def _block_end(text, start):
    """The end (exclusive) of the parenthesised block that starts at text[start] == "("."""
    depth, i, n = 0, start, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':                           # a string: its parentheses do not count
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def apply_to_text(text, board, renames):
    """The .kicad_pcb text with the pads and their chains renamed. Returns (text, report lines)."""
    nets = {m.group(2): m.group(1) for m in re.finditer(r'^\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)', text, re.M)}
    report = []
    steps = plan(board, renames)
    track_new, via_new = {}, {}
    for pid, old, new, ts, vs, conflicts in steps:
        if new not in nets:
            raise KeyError(f"net {new!r} is not on the board")
        for i in ts:
            t = board.tracks[i]
            track_new[(_key(t.x0, t.y0), _key(t.x1, t.y1), t.layer, old)] = new
        for i in vs:
            v = board.vias[i]
            via_new[(_key(v.x, v.y), old)] = new
        report.append(f"{pid}: {old} -> {new}; copper: {len(ts)} tracks, {len(vs)} vias"
                      + (f"; reaches {', '.join(conflicts)}: not renamed past it" if conflicts else ""))
    num = {v: k for k, v in nets.items()}

    # pads: inside their footprint's block
    for pid, old, new, *_ in steps:
        ref, number = pid.split(".", 1)
        m = re.search(r'\(property "Reference" "' + re.escape(ref) + '"', text)
        if not m:
            raise KeyError(f"{ref}: no footprint in the board text")
        fp_start = text.rfind("\n\t(footprint", 0, m.start()) + 1
        fp_end = _block_end(text, fp_start)
        block = text[fp_start:fp_end]
        pm = re.search(r'\(pad "' + re.escape(number) + r'" ', block)
        if not pm:
            raise KeyError(f"{pid}: no pad in the board text")
        p_end = _block_end(block, pm.start())
        pad = block[pm.start():p_end]
        pad2, n = re.subn(r'\(net \d+ "' + re.escape(old) + r'"\)', f'(net {nets[new]} "{new}")', pad, count=1)
        if n != 1:
            raise KeyError(f"{pid}: its net {old!r} not found in the pad")
        block = block[:pm.start()] + pad2 + block[p_end:]
        text = text[:fp_start] + block + text[fp_end:]

    def seg(m):
        k = (_key(float(m.group(1)), float(m.group(2))), _key(float(m.group(3)), float(m.group(4))), m.group(5),
             num.get(m.group(6)))
        new = track_new.get(k)
        return m.group(0) if new is None else m.group(0).replace(f"(net {m.group(6)})", f"(net {nets[new]})", 1)

    text = re.sub(r'\t\(segment\r?\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\r?\n\t\t\(end ([-\d.]+) ([-\d.]+)\)\r?\n'
                  r'(?:.*\r?\n)*?\t\t\(layer "([^"]+)"\)\r?\n(?:.*\r?\n)*?\t\t\(net (\d+)\)\r?\n(?:.*\r?\n)*?\t\)\r?\n',
                  seg, text)

    def via(m):
        new = via_new.get((_key(float(m.group(1)), float(m.group(2))), num.get(m.group(3))))
        return m.group(0) if new is None else m.group(0).replace(f"(net {m.group(3)})", f"(net {nets[new]})", 1)

    text = re.sub(r'\t\(via\r?\n\t\t\(at ([-\d.]+) ([-\d.]+)\)\r?\n(?:.*\r?\n)*?\t\t\(net (\d+)\)\r?\n(?:.*\r?\n)*?\t\)\r?\n',
                  via, text)
    return text, report


# ---- the board open in KiCad ----
def apply_live(kboard, board, renames, message="untangler: swaps"):
    """Rename the chains in the open board (one commit). Pads: F8 after the schematic. Returns report lines."""
    steps = plan(board, renames)
    nets = {n.name: n for n in kboard.get_nets()}
    mm = lambda v: v / 1e6
    want_t, want_v, report = {}, {}, []
    for pid, old, new, ts, vs, conflicts in steps:
        if new not in nets:
            raise KeyError(f"net {new!r} is not on the board")
        for i in ts:
            t = board.tracks[i]
            want_t[(frozenset((_key(t.x0, t.y0), _key(t.x1, t.y1))), old)] = new
        for i in vs:
            v = board.vias[i]
            want_v[(_key(v.x, v.y), old)] = new
        report.append(f"{pid}: {old} -> {new}; copper: {len(ts)} tracks, {len(vs)} vias"
                      + (f"; reaches {', '.join(conflicts)}: not renamed past it" if conflicts else ""))
    items = []
    for t in kboard.get_tracks():
        if not hasattr(t, "start") or hasattr(t, "mid"):
            continue                              # arcs are not renamed
        k = (frozenset((_key(mm(t.start.x), mm(t.start.y)), _key(mm(t.end.x), mm(t.end.y)))), t.net.name)
        if k in want_t:
            t.net = nets[want_t[k]]
            items.append(t)
    for v in kboard.get_vias():
        k = (_key(mm(v.position.x), mm(v.position.y)), v.net.name)
        if k in want_v:
            v.net = nets[want_v[k]]
            items.append(v)
    if items:
        cm = kboard.begin_commit()
        kboard.update_items(items)
        kboard.push_commit(cm, message)
    report.append(f"open board: {len(items)} copper items renamed (pads: Update PCB from Schematic, F8)")
    return report
