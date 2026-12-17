# check_pair_mode.py — pairs: two segments, one of each net of a diff pair, made a pair ("Paired: yes",
# the menu "Pair", control paired) are aligned exactly at the pair's centre distance across the centre
# line (mitred where two pairs share a point), one undo step, no meander needed; real mouse drags of
# a point or a segment take the twin along and end aligned (one undo step), a meander on the pair
# stays drawn; no points added or removed on them; their own single meanders go; an end on a pad
# stays, the twin aligns to it; a pair read from a file is not moved until touched; unpaired: the
# points stay, the link and its meander go; session.toml; the control channel.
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


def pair(segs, how="props"):
    """Pair two segments [(key, s), (key, s)] through Properties (or the menu)."""
    v.set_selection([P, N, P1, N1], [("seg", k, s_) for k, s_ in segs]); w.update_props(); app.processEvents()
    if how == "menu":
        a = next(a for a in w.segment_menu(*segs[0]).actions() if a.text().startswith("Pair ("))
        v.set_selection([P, N, P1, N1], [("seg", k, s_) for k, s_ in segs]); a.trigger()
    else:
        c = w.props.widgets["paired"]; i = c.findData("on"); c.setCurrentIndex(i); c.activated.emit(i)
    app.processEvents()


P1, N1 = "/DDR3_DQS1_P", "/DDR3_DQS1_N"
# the first pair through Properties: its four ends aligned, one undo step, no meander
n_undo = len(w.undo_stack)
pair([(kp, 1), (kn, 1)])
link1 = line(P).seg_tunes()[1]
check(isinstance(link1, str) and line(N).seg_tunes()[1] == link1, f"paired: one link on both halves ({link1})")
check(len(w.undo_stack) == n_undo + 1, "paired: one undo step")
pp, pn = line(P).points(), line(N).points()
check(abs(dist_line(pn[1], pp[1], pp[2]) - cd) < 1e-3 and abs(dist_line(pn[2], pp[1], pp[2]) - cd) < 1e-3,
      f"aligned: N's ends {dist_line(pn[1], pp[1], pp[2]):.4f} / {dist_line(pn[2], pp[1], pp[2]):.4f} from P's line")
d0 = (pn[1][0] - pp[1][0], pn[1][1] - pp[1][1])
u = (pp[2][0] - pp[1][0], pp[2][1] - pp[1][1])
check(abs(d0[0] * u[0] + d0[1] * u[1]) < 1e-3, "the twins straight across (perpendicular)")
sh = w.shapes[(kp, 1)]
check(sh.kind == "pair" and not sh.status and not sh.meander and w.seg_length(line(P), 1)[1] == w.seg_length(line(P), 1)[0],
      "paired: no meander, no added length")

# the second through the menu: a chain, the shared point mitred (cd from both N segments' lines)
pair([(kp, 2), (kn, 2)], "menu")
pp, pn = line(P).points(), line(N).points()
check(isinstance(line(P).seg_tunes()[2], str) and line(P).seg_tunes()[2] != link1, "menu: Pair")
check(all(abs(dist_line(pp[j], pn[a], pn[b]) - cd) < 1e-3 for j, a, b in ((2, 1, 2), (2, 2, 3), (1, 1, 2), (3, 2, 3))),
      "chain: mitred, cd from both segments at the shared point")

# a meander on the first pair: on both, drawn
v.set_selection([P], [("seg", kp, 1)]); w.update_props()
w.edit_property("tune", "on"); app.processEvents()
check(w.session.pair_tunes[link1][4] == 1.0 and w.shapes[(kp, 1)].meander and w.shapes[(kn, 1)].meander,
      "meander on a paired segment: the pair's, both drawn")

# a real drag of P's first point: N's twin follows; aligned after; one undo step; the meander stays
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
check(w.shapes[(kp, 1)].meander and not w.shapes[(kp, 1)].status, f"after the drag: the meander drawn ({w.shapes[(kp, 1)].status!r})")
w.undo(); app.processEvents()
check(line(P).points()[1] == pp[1] and line(N).points()[1] == pn[1], "undo: both back")

# a real segment drag of P's second pair segment: N's segment follows
pp, pn = line(P).points(), line(N).points()
mx, my = (pp[2][0] + pp[3][0]) / 2, (pp[2][1] + pp[3][1]) / 2
ev(QEvent.MouseButtonPress, mx, my)
for f in (0.3, 0.6, 1.0):
    ev(QEvent.MouseMove, mx + 0.5 * f, my - 0.5 * f)
ev(QEvent.MouseButtonRelease, mx + 0.5, my - 0.5)
pn2 = line(N).points()
check(math.hypot(pn2[3][0] - pn[3][0] - 0.5, pn2[3][1] - pn[3][1] + 0.5) < 0.15, "segment drag: the twin segment follows")
w.undo(); app.processEvents()

# no new / removed points on a pair
pp = line(P).points()
n_pts = len(pp)
ev(QEvent.MouseButtonPress, mx, my); ev(QEvent.MouseButtonRelease, mx, my)
ev(QEvent.MouseButtonDblClick, mx, my); ev(QEvent.MouseButtonRelease, mx, my)
check(len(line(P).points()) == n_pts and "unpair" in w.statusBar().currentMessage(), "no new point on a pair")
x, y = pp[2]
ev(QEvent.MouseButtonPress, x, y); ev(QEvent.MouseButtonRelease, x, y)
ev(QEvent.MouseButtonDblClick, x, y); ev(QEvent.MouseButtonRelease, x, y)
check(len(line(P).points()) == n_pts, "no point removed on a pair")

# kept in the file: the first with its meander, the second without
txt = open(w.session.path, encoding="utf8").read()
check("meander = true" in txt and "meander = false" in txt and "treat" not in txt, "session.toml: meander true / false")
check(Session.load(w.session.path).pair_tunes == w.session.pair_tunes, "read back")

# unpair: the points stay, the link and its meander go (both halves)
pp, pn = line(P).points(), line(N).points()
v.set_selection([N], [("seg", kn, 1)]); w.update_props()
c = w.props.widgets["paired"]; i = c.findData(""); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
check(line(P).points() == pp and line(N).points() == pn, "unpaired: the points stay")
check(line(P).seg_tunes()[1] is None and line(N).seg_tunes()[1] is None and link1 not in w.session.pair_tunes,
      "unpaired: the link and its meander gone")
w.undo(); app.processEvents()
check(line(P).seg_tunes()[1] == link1 and w.session.pair_tunes[link1][4] == 1.0, "undo: paired with the meander again")

# a pair read from a file (not aligned) stays as it is until touched
w.add_nets([P1, N1]); w.session.add_diff_pair(P1, N1, "DQS1", 0.1); w._pairs_changed(); app.processEvents()
q, m = line(P1), line(N1)
w.change_paths([(q.a, q.b, [(195, 105), (205, 105), (207, 107)], ["F.Cu"] * 4, None, None, [None, "PMX", None, None]),
                (m.a, m.b, [(195.1, 105.3), (205.1, 105.25), (207.2, 107.3)], ["F.Cu"] * 4, None, None,
                 [None, "PMX", None, None])], pair_tunes={**w.session.pair_tunes, "PMX": (1.0, 0.6, 0.0, 0.0, 1.0, 0.0)})
app.processEvents()
loose = (list(line(P1).mid), list(line(N1).mid))
w.session.save(); w.close(); app.processEvents()
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False); w.resize(1300, 800); w.show(); app.processEvents()
v = w.view; vp = v.viewport()
check((list(line(P1).mid), list(line(N1).mid)) == loose, "a pair from the file: not moved on opening")
v.zoom_box(193, 92, 209, 100); app.processEvents()
pp = line(P).points()
ev(QEvent.MouseButtonPress, *pp[1])
ev(QEvent.MouseMove, pp[1][0] + 0.2, pp[1][1]); ev(QEvent.MouseButtonRelease, pp[1][0] + 0.2, pp[1][1])
check(line(P).points()[1] != pp[1] and (list(line(P1).mid), list(line(N1).mid)) == loose,
      "another pair dragged: this one not moved")
check(line(P1).seg_tunes()[1] == "PMX" and w.shapes[(line(P1).key, 1)].kind == "pair", "it reads as paired")

# re-pairing it aligns it; their own single meanders go when two singles are paired
v.set_selection([P1], [("seg", line(P1).key, 1)]); w.edit_property("paired", ""); app.processEvents()
for net in (P1, N1):
    v.set_selection([net], [("seg", line(net).key, 1)]); w.edit_property("tune", "on"); app.processEvents()
check(all(isinstance(line(n).seg_tunes()[1], tuple) for n in (P1, N1)), "two single meanders")
pair([(line(P1).key, 1), (line(N1).key, 1)])
lk = line(P1).seg_tunes()[1]
check(isinstance(lk, str) and w.session.pair_tunes[lk][4] == 0.0, "paired: the single meanders gone, no meander")
qp, qn = line(P1).points(), line(N1).points()
check(abs(dist_line(qn[1], qp[1], qp[2]) - cd) < 1e-3 and abs(dist_line(qn[2], qp[1], qp[2]) - cd) < 1e-3, "paired: aligned")

# an end on a pad: paired, the pad stays, the free end aligned
pp, pn = line(P1).points(), line(N1).points()
pair([(line(P1).key, 0), (line(N1).key, 0)])
qp, qn = line(P1).points(), line(N1).points()
check(isinstance(line(P1).seg_tunes()[0], str) and qp[0] == pp[0] and qn[0] == pn[0], "a pad end: paired, the pads stay")
check(abs(dist_line(qn[2], qp[1], qp[2]) - cd) < 1e-3 and math.hypot(qn[1][0] - qp[1][0], qn[1][1] - qp[1][1]) >= cd - 1e-3,
      "a pad end: the chain still aligned, the free ends apart by at least the centre distance")

# the control channel
c = ControlServer(w); w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: c.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
kp, kn = line(P).key, line(N).key
r = ask("edit", objects=[["seg", kp, 1]], paired=False)
t1 = ask("routes", key=kp)["result"][0]["segments"][1]["tune"]
check(r["ok"] and t1 is None, "control: paired false")
r = ask("edit", objects=[["seg", kp, 1], ["seg", kn, 1]], paired=True)
t1 = ask("routes", key=kp)["result"][0]["segments"][1]["tune"]
check(r["ok"] and t1["paired"] and t1["meander"] is False, f"control: paired true, no meander {t1}")
r = ask("edit", objects=[["seg", kp, 1], ["seg", kn, 1]], pair_mode=False)
check(r["ok"] and line(P).seg_tunes()[1] is None, "control: pair_mode (the old name) still works")
c.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
