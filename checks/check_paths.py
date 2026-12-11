# check_paths.py — selecting a net, adding / dragging / removing a line's points, undo.
#
# Offscreen window on a copy of the board; real mouse events on the view's viewport.
# Numbers are checked against direct computations, never by eye.

import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from test_board import board_path, board_stem  # noqa: E402
tmp = tempfile.mkdtemp()
os.environ["UNTANGLER_SETTINGS"] = os.path.join(tmp, "settings", "settings.json")

from PySide6.QtCore import QEvent, QPointF, Qt              # noqa: E402
from PySide6.QtGui import QMouseEvent                       # noqa: E402
from PySide6.QtWidgets import QApplication                  # noqa: E402

from model.board import Board, Footprint, Pad               # noqa: E402
from model.connections import Line, connection_lines, crossing_pairs   # noqa: E402
from model.session import Session                           # noqa: E402
from view.main_window import MainWindow                     # noqa: E402

SRC = board_stem()
for ext in (".kicad_pcb", ".kicad_pro"):
    shutil.copy(SRC + ext, os.path.join(tmp, "b" + ext))
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


# ---- model: polyline crossings ----
l1 = Line("n1", "C", 0, 0, 10, 0, "A.1", "B.1", mid=[(5, 5)])          # a tent over x = 5
l2 = Line("n2", "C", 2, -1, 2, 10, "A.2", "B.2")                       # vertical at x = 2: crosses the tent's left leg
l3 = Line("n3", "C", 0, 3, 10, 3, "A.3", "B.3")                        # horizontal at y = 3: crosses both legs
P = crossing_pairs([l1, l2, l3])
check(sorted(P) == [(0, 1), (0, 2), (0, 2), (1, 2)], f"polyline crossings, one per segment pair: {sorted(P)}")

# ---- window ----
app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1400, 900); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"])
# a few nets: enough for crossings, sparse enough to click a line without hitting another
w.add_nets(["/DDR3_DQ8", "/DDR3_DQ0", "/DDR3_DQ14", "/DDR3_A0", "/DDR3_A10", "/DDR3_DM1"])
app.processEvents()
v = w.view
vp = v.viewport()
v.zoom_box(192, 80, 216, 90); app.processEvents()


def ev(kind, sx, sy, button=Qt.LeftButton):
    p = v.mapFromScene(QPointF(sx, sy))
    pos = QPointF(p.x(), p.y())
    buttons = Qt.NoButton if kind in (QEvent.MouseButtonRelease, QEvent.MouseMove) and button is None else button
    e = QMouseEvent(kind, pos, v.mapToGlobal(p).toPointF(), button or Qt.NoButton,
                    Qt.NoButton if kind == QEvent.MouseButtonRelease else (button or Qt.NoButton), Qt.NoModifier)
    app.sendEvent(vp, e)
    app.processEvents()


def click(x, y):
    ev(QEvent.MouseButtonPress, x, y); ev(QEvent.MouseButtonRelease, x, y)


def dclick(x, y):
    click(x, y)
    ev(QEvent.MouseButtonDblClick, x, y); ev(QEvent.MouseButtonRelease, x, y)


dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
import math


def near_others(x, y, r=0.4):
    out = []
    for l in w.lines:
        if l.net == "/DDR3_DQ8":
            continue
        dx, dy = l.x1 - l.x0, l.y1 - l.y0
        t = max(0, min(1, ((x - l.x0) * dx + (y - l.y0) * dy) / (dx * dx + dy * dy)))
        if math.hypot(x - l.x0 - t * dx, y - l.y0 - t * dy) < r:
            out.append(l.net)
    return out


# DQ8: U1.E2 -> U6.D7, horizontal y = 84.7; click where no other line passes within 0.4 mm
cands = [(dq8.x0 + (dq8.x1 - dq8.x0) * t / 40, dq8.y0) for t in range(8, 33)]
free = [c for c in cands if not near_others(*c)]
check(bool(free), f"a free spot on DQ8 ({len(free)} of {len(cands)})")
mx, my = free[len(free) // 2]
click(mx, my)
check(v.selected == {"/DDR3_DQ8"}, f"click on the line selects DQ8 ({v.selected!r})")
sel = [it.data(0, Qt.UserRole + 1) for it in w.netpick.tree.selectedItems()]
check(sel == ["/DDR3_DQ8"], f"the Nets row follows ({sel})")
click(mx, my - 3)
check(v.selected == set(), "click on nothing: no selection")
w.netpick.select_key(""); w.netpick.selection_changed.emit(["/DDR3_DQ0"]); app.processEvents()
check(v.selected == {"/DDR3_DQ0"}, "selecting in Nets selects in the view")

# add a point by double click on DQ8
dclick(mx, my)
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(v.selected == {"/DDR3_DQ8"} and len(dq8.mid) == 1 and abs(dq8.mid[0][0] - mx) < 0.1 and abs(dq8.mid[0][1] - my) < 0.1,
      f"double click adds a point on the line: {dq8.mid}")
check(dq8.key in w.session.paths and len([h for h in v.handles if 0 < h[2] <= len(dq8.mid)]) == 1, "the point is in the session and shown")
before = w.table["total"]

# drag it 3 mm down
ev(QEvent.MouseButtonPress, mx, my)
for k in range(1, 7):
    ev(QEvent.MouseMove, mx, my + 0.5 * k)
ev(QEvent.MouseButtonRelease, mx, my + 3)
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(abs(dq8.mid[0][0] - mx) < 0.06 and abs(dq8.mid[0][1] - (my + 3)) < 0.06, f"dragged to +3 mm: {dq8.mid}")
direct = connection_lines(w.board, ["U1", "U6"], set(w.session.net_folder.visible()), w.session.paths)
check(w.table["total"] == len(crossing_pairs(direct)), f"crossings recounted on the polyline: {before} -> {w.table['total']}")
check(len(w.undo_stack) == 2, f"two undo steps (add, move): {len(w.undo_stack)}")

# undo the move, redo it
w.undo(); app.processEvents()
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(abs(dq8.mid[0][1] - my) < 0.1, "undo: the point is back on the line")
w.redo(); app.processEvents()
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(abs(dq8.mid[0][1] - (my + 3)) < 0.06, "redo: moved again")

# the session file has it; a new window reads it
s2 = Session.load(Session.path_for(tmp))
check(dq8.key in s2.paths and abs(s2.paths[dq8.key][1][0][1] - (my + 3)) < 0.06, "path saved in untangler/session.toml")

# a second point on the second segment, then remove the first by double click
x2, y2 = mx + (dq8.x1 - mx) / 2, (my + 3 + dq8.y1) / 2
dclick(x2, y2)
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(len(dq8.mid) == 2 and abs(dq8.mid[1][0] - x2) < 0.1, f"second point after the first: {dq8.mid}")
dclick(mx, my + 3)
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(len(dq8.mid) == 1 and abs(dq8.mid[0][0] - x2) < 0.1, f"double click on a point removes it: {dq8.mid}")

# a press-release on a point without moving changes nothing
n = len(w.undo_stack)
click(*dq8.mid[0])
check(len(w.undo_stack) == n, "a click on a point is not an edit")

# hiding the net keeps its path; showing it brings it back
w.set_net_visible("/DDR3_DQ8", False); w.set_net_visible("/DDR3_DQ8", True); app.processEvents()
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
check(len(dq8.mid) == 1, "path kept through hide / show")

# ---- segment drag ----
from view.sandbox_view import SandboxView     # noqa: E402
L0 = Line("n", "C", 0, 0, 10, 0, "A.1", "B.1")
check(SandboxView.segment_moved(L0, 0, [], 0, 2) == [(0, 2), (10, 2)], "model: a straight line dragged -> two new points")
L1 = Line("n", "C", 0, 0, 10, 0, "A.1", "B.1", mid=[(5, 1)])
check(SandboxView.segment_moved(L1, 1, [(5, 1)], 0, 2) == [(5, 3), (10, 2)], "model: point-pad segment -> point moved, new point at pad b")
check(SandboxView.segment_moved(L1, 0, [(5, 1)], 0, 2) == [(0, 2), (5, 3)], "model: pad-point segment -> new point at pad a, point moved")
L2 = Line("n", "C", 0, 0, 10, 0, "A.1", "B.1", mid=[(3, 1), (6, 1)])
check(SandboxView.segment_moved(L2, 1, [(3, 1), (6, 1)], 1, 1) == [(4, 2), (7, 2)], "model: point-point segment -> both moved, no new point")

# real drag of the straight DQ0 line, 2 mm down from its middle
dq0 = [l for l in w.lines if l.net == "/DDR3_DQ0"][0]
check(dq0.mid == [], "DQ0 straight at first")
cx, cy = None, None
for t in range(10, 31):
    x, y = dq0.x0 + (dq0.x1 - dq0.x0) * t / 40, dq0.y0 + (dq0.y1 - dq0.y0) * t / 40
    if not [n for n in near_others(x, y, 0.4) if n != "/DDR3_DQ0"]:
        cx, cy = x, y
        break
check(cx is not None, "a free spot on DQ0")
n_undo = len(w.undo_stack)
ev(QEvent.MouseButtonPress, cx, cy)
for k in range(1, 9):
    ev(QEvent.MouseMove, cx, cy + 0.25 * k)
ev(QEvent.MouseButtonRelease, cx, cy + 2)
dq0 = [l for l in w.lines if l.net == "/DDR3_DQ0"][0]
ok = len(dq0.mid) == 2 and all(abs(p[0] - q[0]) < 0.06 and abs(p[1] - (q[1] + 2)) < 0.06
                               for p, q in zip(dq0.mid, [(dq0.x0, dq0.y0), (dq0.x1, dq0.y1)]))
check(ok, f"dragged straight line: two points 2 mm off the pads: {dq0.mid}")
check(w.view.selected == {"/DDR3_DQ0"} and len(w.undo_stack) == n_undo + 1, "the drag selects and is one undo step")
direct = connection_lines(w.board, ["U1", "U6"], set(w.session.net_folder.visible()), w.session.paths)
check(w.table["total"] == len(crossing_pairs(direct)), f"crossings recounted: {w.table['total']}")
# a tiny wiggle (< 3 px) is a click, not a drag
n_undo = len(w.undo_stack)
mx2, my2 = (dq0.mid[0][0] + dq0.mid[1][0]) / 2, (dq0.mid[0][1] + dq0.mid[1][1]) / 2
px = 1 / w.view.transform().m11()
ev(QEvent.MouseButtonPress, mx2, my2); ev(QEvent.MouseMove, mx2 + px, my2 + px); ev(QEvent.MouseButtonRelease, mx2 + px, my2 + px)
check(len(w.undo_stack) == n_undo, "a 1 px wiggle is not an edit")
w.undo(); app.processEvents()
check([l for l in w.lines if l.net == "/DDR3_DQ0"][0].mid == [], "undo: DQ0 straight again")

# several points in one place: the picked segment's point wins, and only it moves
w.select_net("/DDR3_DQ8"); app.processEvents()
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
dq0 = [l for l in w.lines if l.net == "/DDR3_DQ0"][0]
cx, cy = (dq8.x0 + dq8.x1) / 2, (dq8.y0 + dq8.y1) / 2 - 4
w.change_paths([(dq8.a, dq8.b, [(cx, cy)], []), (dq0.a, dq0.b, [(cx, cy)], [])]); app.processEvents()
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
dq0 = [l for l in w.lines if l.net == "/DDR3_DQ0"][0]
v.set_selection(["/DDR3_DQ8", "/DDR3_DQ0"], [("seg", dq0.key, 1)])
v._handles()
w.view.zoom_box(cx - 3, cy - 3, cx + 3, cy + 3); app.processEvents()
h = v.handle_at(QPointF(v.mapFromScene(QPointF(cx, cy))))
check(h is not None and v.lines[h[0]].key == dq0.key and h[1] == 1, "two points in one place: the picked segment's one")
v.set_selection(["/DDR3_DQ8", "/DDR3_DQ0"], [("seg", dq8.key, 0)])
h = v.handle_at(QPointF(v.mapFromScene(QPointF(cx, cy))))
check(h is not None and v.lines[h[0]].key == dq8.key, "the other segment picked: its point")
ev(QEvent.MouseButtonPress, cx, cy)
check(v.objects == {("pt", dq8.key, 1)}, "the click picks that point; the segment's pick goes")
for k in range(1, 5):
    ev(QEvent.MouseMove, cx + 0.25 * k, cy)
ev(QEvent.MouseButtonRelease, cx + 1, cy)
dq8 = [l for l in w.lines if l.net == "/DDR3_DQ8"][0]
dq0 = [l for l in w.lines if l.net == "/DDR3_DQ0"][0]
check(abs(dq8.mid[0][0] - (cx + 1)) < 0.06 and abs(dq0.mid[0][0] - cx) < 1e-6, "only that point moved")

w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
