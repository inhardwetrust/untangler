# check_pair_mode.py — "treat as pair": two paired segments become one pair track. Turning it on
# aligns their ends exactly at the pair's centre distance across the centre line (mitred where two
# such pairs share a point); real mouse drags of a point or a segment take the twin along and end
# aligned (one undo step); no meander drawn meanwhile, back as it was after; no points added or
# removed on them; an end on a pad refuses the mode; session.toml; the control channel; two bare
# segments of a diff pair (no meander) go straight into the mode (a link made, its meander suppressed),
# one undo step.

import json
import math
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from test_board import board_stem  # noqa: E402
tmp = tempfile.mkdtemp()
os.environ["UNTANGLER_SETTINGS"] = os.path.join(tmp, "settings", "settings.json")

from PySide6.QtCore import QEvent, QPointF, Qt      # noqa: E402
from PySide6.QtGui import QMouseEvent               # noqa: E402
from PySide6.QtWidgets import QApplication          # noqa: E402

from model.session import Session                   # noqa: E402
from view.control import ControlServer, control_path   # noqa: E402
from view.main_window import MainWindow             # noqa: E402

SRC = board_stem()
for ext in (".kicad_pcb", ".kicad_pro"):
    shutil.copy(SRC + ext, os.path.join(tmp, "b" + ext))
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


def dist_line(p, a, b):
    """Distance of p from the infinite line a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    return abs((p[0] - a[0]) * dy - (p[1] - a[1]) * dx) / math.hypot(dx, dy)


app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
P, N = "/DDR3_DQS0_P", "/DDR3_DQS0_N"
w.add_to_sandbox(["U1", "U6"]); w.add_nets([P, N]); app.processEvents()
w.session.add_diff_pair(P, N, "DQS0", 0.1); w._pairs_changed(); app.processEvents()
v = w.view
vp = v.viewport()
line = lambda net: next(l for l in w.lines if l.net == net)
lp, ln = line(P), line(N)
cd = 0.1 + w.session.track_width                    # 0.2
# a chain of two pair segments (east, then down-right), N roughly beside P (not exact yet)
w.change_paths([(lp.a, lp.b, [(195, 95), (203, 95), (206, 98)], ["F.Cu"] * 4),
                (ln.a, ln.b, [(195.1, 95.3), (203.2, 95.32), (206.3, 98.1)], ["F.Cu"] * 4)]); app.processEvents()
kp, kn = line(P).key, line(N).key
for s in (1, 2):
    v.set_selection([P, N], [("seg", kp, s), ("seg", kn, s)])
    w.edit_property("tune", "pair"); app.processEvents()
links = [line(P).seg_tunes()[s] for s in (1, 2)]
check(all(isinstance(t, str) for t in links) and links[0] != links[1], f"two pair links {links}")

# pair mode on the first: its four ends aligned, one undo step
n_undo = len(w.undo_stack)
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)]); w.update_props(); app.processEvents()
c = w.props.widgets["tune_treat"]; i = c.findData("on"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
check(len(w.undo_stack) == n_undo + 1, "pair mode: one undo step")
pp, pn = line(P).points(), line(N).points()
check(abs(dist_line(pn[1], pp[1], pp[2]) - cd) < 1e-3 and abs(dist_line(pn[2], pp[1], pp[2]) - cd) < 1e-3,
      f"aligned: N's ends {dist_line(pn[1], pp[1], pp[2]):.4f} / {dist_line(pn[2], pp[1], pp[2]):.4f} from P's line")
d0 = (pn[1][0] - pp[1][0], pn[1][1] - pp[1][1])
u = (pp[2][0] - pp[1][0], pp[2][1] - pp[1][1])
check(abs(d0[0] * u[0] + d0[1] * u[1]) < 1e-3, "the twins straight across (perpendicular)")
sh = w.shapes[(kp, 1)]
check(sh.status == "treat" and not sh.meander and w.seg_length(line(P), 1)[1] == w.seg_length(line(P), 1)[0],
      "pair mode: no meander, no added length")

# the second too: a chain, the shared point mitred (cd from both N segments' lines)
v.set_selection([P, N], [("seg", kp, 2), ("seg", kn, 2)])
w.edit_property("tune_treat", "on"); app.processEvents()
pp, pn = line(P).points(), line(N).points()
check(all(abs(dist_line(pp[j], pn[a], pn[b]) - cd) < 1e-3 for j, a, b in ((2, 1, 2), (2, 2, 3), (1, 1, 2), (3, 2, 3))),
      "chain: mitred, cd from both segments at the shared point")

# a real drag of P's first point: N's twin follows; aligned after; one undo step
v.zoom_box(193, 92, 209, 100); app.processEvents()


def ev(kind, sx, sy, button=Qt.LeftButton):
    p = v.mapFromScene(QPointF(sx, sy))
    e = QMouseEvent(kind, QPointF(p.x(), p.y()), v.mapToGlobal(p).toPointF(), button,
                    Qt.NoButton if kind == QEvent.MouseButtonRelease else button, Qt.NoModifier)
    app.sendEvent(vp, e); app.processEvents()


v.set_selection([P], []); app.processEvents()
pp, pn = line(P).points(), line(N).points()
n_undo = len(w.undo_stack)
x0, y0 = pp[1]
ev(QEvent.MouseButtonPress, x0, y0)
for f in (0.3, 0.6, 1.0):
    ev(QEvent.MouseMove, x0 + 0.5 * f, y0 - 1.0 * f)
ev(QEvent.MouseButtonRelease, x0 + 0.5, y0 - 1.0)
pp2, pn2 = line(P).points(), line(N).points()
check(abs(pp2[1][0] - (x0 + 0.5)) < 0.05 and abs(pn2[1][1] - pn[1][1] + 1.0) < 0.2, f"drag: P moved, N's twin too {pn[1]} -> {pn2[1]}")
check(abs(dist_line(pn2[1], pp2[1], pp2[2]) - cd) < 1e-3 and abs(dist_line(pp2[2], pn2[2], pn2[3]) - cd) < 1e-3,
      "after the drag: aligned exactly")
check(len(w.undo_stack) == n_undo + 1, f"the drag: one undo step ({len(w.undo_stack) - n_undo})")
w.undo(); app.processEvents()
check(line(P).points()[1] == pp[1] and line(N).points()[1] == pn[1], "undo: both back")

# a real segment drag of P's first pair segment: N's segment follows
pp, pn = line(P).points(), line(N).points()
mx, my = (pp[1][0] + pp[2][0]) / 2, (pp[1][1] + pp[2][1]) / 2
ev(QEvent.MouseButtonPress, mx, my)
for f in (0.3, 0.6, 1.0):
    ev(QEvent.MouseMove, mx, my - 0.8 * f)
ev(QEvent.MouseButtonRelease, mx, my - 0.8)
pn2 = line(N).points()
check(abs(pn2[1][1] - (pn[1][1] - 0.8)) < 0.1 and abs(pn2[2][1] - (pn[2][1] - 0.8)) < 0.1, "segment drag: the twin segment follows")
w.undo(); app.processEvents()

# no new / removed points on a pair in pair mode
pp = line(P).points()
n_pts = len(pp)
ev(QEvent.MouseButtonPress, mx, my); ev(QEvent.MouseButtonRelease, mx, my)
ev(QEvent.MouseButtonDblClick, mx, my); ev(QEvent.MouseButtonRelease, mx, my)
check(len(line(P).points()) == n_pts and "pair mode" in w.statusBar().currentMessage(), "no new point in pair mode")
x, y = pp[2]
ev(QEvent.MouseButtonPress, x, y); ev(QEvent.MouseButtonRelease, x, y)
ev(QEvent.MouseButtonDblClick, x, y); ev(QEvent.MouseButtonRelease, x, y)
check(len(line(P).points()) == n_pts, "no point removed in pair mode")

# leave: the geometry stays, the meander comes back
pp, pn = line(P).points(), line(N).points()
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)])
m = w.segment_menu(kp, 1)
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)])
w.edit_property("tune_treat", ""); app.processEvents()
check(line(P).points() == pp and line(N).points() == pn, "left pair mode: the points stay")
check(w.shapes[(kp, 1)].meander and not w.shapes[(kp, 1)].status, f"left: the meander back ({w.shapes[(kp, 1)].status!r})")
# suppressed before entering: still suppressed after leaving
w.edit_property("tune_off", "off"); w.edit_property("tune_treat", "on"); w.edit_property("tune_treat", "")
app.processEvents()
check(w.shapes[(kp, 1)].status == "off", "suppressed before: suppressed after")
w.edit_property("tune_off", ""); app.processEvents()

# kept in the file
txt = open(w.session.path, encoding="utf8").read()
check("treat = true" in txt, "session.toml: treat")
check(Session.load(w.session.path).pair_tunes == w.session.pair_tunes, "read back")

# an end on a pad refuses the mode
v.set_selection([P, N], [("seg", kp, 0), ("seg", kn, 0)])
w.edit_property("tune", "pair"); app.processEvents()
l0 = line(P).seg_tunes()[0]
w.edit_property("tune_treat", "on"); app.processEvents()
check(isinstance(l0, str) and not w.session.pair_tunes[l0][4] and "pad" in w.statusBar().currentMessage(),
      f"a pad end: no pair mode ({w.statusBar().currentMessage()})")

# two bare segments of a diff pair: Treat as pair at once (Properties and the menu), no meander
P1, N1 = "/DDR3_DQS1_P", "/DDR3_DQS1_N"
w.add_nets([P1, N1]); w.session.add_diff_pair(P1, N1, "DQS1", 0.1); w._pairs_changed(); app.processEvents()
q, m = line(P1), line(N1)
w.change_paths([(q.a, q.b, [(195, 105), (205, 105), (207, 107)], ["F.Cu"] * 4),
                (m.a, m.b, [(195.1, 105.3), (205.1, 105.25), (207.2, 107.3)], ["F.Cu"] * 4)]); app.processEvents()
k1, k2 = line(P1).key, line(N1).key
objs = [("seg", line(P1), 1), ("seg", line(N1), 1)]
check("tune_treat" in [f.name for f in w._tune_fields(objs)], "bare pair: Treat as pair in Properties")
from PySide6.QtWidgets import QMenu                 # noqa: E402
menu = QMenu(); w._tune_menu(menu, objs)
check(any("Treat as pair" in a.text() for a in menu.actions()), "bare pair: Treat as pair in the menu")
check("tune_treat" not in [f.name for f in w._tune_fields([("seg", line(P1), 1), ("seg", line(P), 1)])],
      "not one diff pair: no Treat as pair")
n_undo = len(w.undo_stack)
v.set_selection([P1, N1], [("seg", k1, 1), ("seg", k2, 1)]); w.update_props(); app.processEvents()
c = w.props.widgets["tune_treat"]; i = c.findData("on"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
lk = line(P1).seg_tunes()[1]
check(isinstance(lk, str) and line(N1).seg_tunes()[1] == lk, f"bare pair: a link made ({lk})")
check(w.session.pair_tunes[lk][3] == 1.0 and w.session.pair_tunes[lk][4] == 1.0, "bare pair: suppressed, in the mode")
check(len(w.undo_stack) == n_undo + 1, f"bare pair: one undo step ({len(w.undo_stack) - n_undo})")
qp, qn = line(P1).points(), line(N1).points()
check(abs(dist_line(qn[1], qp[1], qp[2]) - cd) < 1e-3 and abs(dist_line(qn[2], qp[1], qp[2]) - cd) < 1e-3, "bare pair: aligned")
w.edit_property("tune_treat", ""); app.processEvents()
check(w.shapes[(k1, 1)].status == "off" and not w.shapes[(k1, 1)].meander, "bare pair left: still paired, no meander")
w.undo(); w.undo(); app.processEvents()
check(not line(P1).seg_tunes()[1] and not line(N1).seg_tunes()[1] and lk not in w.session.pair_tunes,
      "bare pair: undo back to no link")
# two single meanders of a diff pair: Treat as pair too, they give way to a suppressed pair link
v.set_selection([P1, N1], [("seg", k1, 1), ("seg", k2, 1)])
w.edit_property("tune", "on"); app.processEvents()
check(all(isinstance(line(n).seg_tunes()[1], tuple) for n in (P1, N1)), "two single meanders")
check("tune_treat" in [f.name for f in w._tune_fields([("seg", line(P1), 1), ("seg", line(N1), 1)])],
      "two single meanders: Treat as pair offered")
n_undo = len(w.undo_stack)
w.edit_property("tune_treat", "on"); app.processEvents()
lk = line(P1).seg_tunes()[1]
check(isinstance(lk, str) and line(N1).seg_tunes()[1] == lk and w.session.pair_tunes[lk][3:5] == (1.0, 1.0)
      and len(w.undo_stack) == n_undo + 1, "two single meanders: one pair link, suppressed, in the mode, one undo step")
w.undo(); app.processEvents()
check(all(isinstance(line(n).seg_tunes()[1], tuple) for n in (P1, N1)), "undo: the single meanders back")
v.set_selection([P1, N1], [("seg", k1, 0), ("seg", k2, 0)])
w.edit_property("tune_treat", "on"); app.processEvents()
check(not line(P1).seg_tunes()[0] and "pad" in w.statusBar().currentMessage(), "bare pair at a pad: refused, no link left")

# the control channel
c = ControlServer(w); w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: c.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
r = ask("edit", objects=[["seg", kp, 1]], pair_mode=False)
t1 = ask("routes", key=kp)["result"][0]["segments"][1]["tune"]
check(r["ok"] and t1["pair_mode"] is False, "control: pair_mode false")
r = ask("edit", objects=[["seg", kp, 1]], pair_mode=True)
check(r["ok"] and ask("routes", key=kp)["result"][0]["segments"][1]["tune"]["pair_mode"], "control: pair_mode true")
c.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
