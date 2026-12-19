# check_tunes.py — length tuning: the meander model (shape, added length), a segment's
# meander (Selection tab, right-click menu, Project defaults), drawn as a polyline, the
# length + delta in Properties, net length, kept through new / removed points and
# segment moves, undo, Clear net, session.toml.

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

from PySide6.QtCore import QPointF, Qt              # noqa: E402
from PySide6.QtTest import QTest                    # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsPathItem   # noqa: E402

from model.meander import meander_added, meander_points, meander_steps, polyline_length   # noqa: E402
from model.session import Session                   # noqa: E402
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


# ---- model ----
for L in (2.0, 3.05, 10.0, 0.0):
    pts = meander_points(0, 0, L, 0, 1.0, 0.4)
    check(abs(polyline_length(pts) - L - meander_added(L, 1.0, 0.4)) < 1e-9 and pts[0] == (0, 0) and pts[-1] == (L, 0),
          f"L {L}: polyline = L + n x A (n {meander_steps(L, 0.4)})")
check(max(abs(p[1]) for p in meander_points(0, 0, 5, 0, 1.0, 0.4)) == 0.5, "amplitude: +-A/2 around the axis")
check(meander_points(0, 0, 0.7, 0, 1.0, 0.4) == [(0, 0), (0.7, 0)] and meander_added(0.7, 1.0, 0.4, 0.0) == 0, "too short: straight")
p = meander_points(0, 0, 0, 5, 1.0, 0.4)
check(max(abs(q[0]) for q in p) == 0.5, "any direction: across the segment")

app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8"]); app.processEvents()
v, P = w.view, w.props
l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
w.change_paths([(l.a, l.b, [(195, 70), (205, 70)], ["F.Cu"] * 3)]); app.processEvents()
key = next(l.key for l in w.lines if l.net == "/DDR3_DQ8")
line = lambda: next(l for l in w.lines if l.net == "/DDR3_DQ8")
base = w.net_stats("/DDR3_DQ8")[0]

# Project defaults
check(w.session.tune_default == (1.0, 0.4, 100.0) and w.prefs.tune["corner"].value() == 100, "Project: corner 100 % by default")
w.prefs.tune["amplitude"].setValue(0.8); w.prefs.tune["spacing"].setValue(0.5); w.prefs.tune["corner"].setValue(0)
app.processEvents()
check(w.session.tune_default == (0.8, 0.5, 0.0), "Project: new meander 0.8 / 0.5 / 0 %")

# on through Properties
v.set_selection(["/DDR3_DQ8"], [("seg", key, 1)]); w.update_props(); app.processEvents()
check(P.widgets["tune"].currentText() == "(none)" and P.widgets["length"].text() == "10.000  (+0.000 mm)",
      f"segment: no meander {P.widgets['length'].text()}")
c = P.widgets["tune"]; i = c.findData("on"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
n = meander_steps(10, 0.5)
check(line().seg_tunes() == [None, (0.8, 0.5, 0.0, 0.0), None], f"meander on with the defaults {line().seg_tunes()}")
check(P.widgets["length"].text() == f"{10 + n * 0.8:.3f}  (+{n * 0.8:.3f} mm)", f"Length + delta: {P.widgets['length'].text()}")
# several segments: the sum and what the meanders add
segs = line().segments()
straight = sum(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 for x0, y0, x1, y1 in segs)
v.set_selection(["/DDR3_DQ8"], [("seg", key, 0), ("seg", key, 1), ("seg", key, 2)]); w.update_props(); app.processEvents()
check(P.widgets["length"].text() == f"{straight + n * 0.8:.3f}  (+{n * 0.8:.3f} mm)",
      f"3 segments: the sum (+ the meanders) {P.widgets['length'].text()}")
v.set_selection(["/DDR3_DQ8"], [("seg", key, 1)]); w.update_props(); app.processEvents()
check(abs(w.net_stats("/DDR3_DQ8")[0] - base - n * 0.8) < 1e-6, "net length includes it")
k = v.index[key]
paths = [it for it in v.line_items[k].items if isinstance(it, QGraphicsPathItem) and it.data(0) != "via ring"]
check(len(paths) >= 2 and paths[0].path().elementCount() == len(meander_points(195, 70, 205, 70, 0.8, 0.5)),
      f"drawn as the meander polyline (track + line: {len(paths)})")
# edit amplitude / spacing
P.widgets["tune_amp"].setValue(1.2); app.processEvents()
check(line().seg_tunes()[1] == (1.2, 0.5, 0.0, 0.0), f"amplitude edited: {line().seg_tunes()[1]}")
P.widgets["tune_spacing"].setValue(0.4); app.processEvents()
check(line().seg_tunes()[1] == (1.2, 0.4, 0.0, 0.0), "spacing edited")
check(P.widgets["tune_spacing"].minimum() == 0.01 and P.widgets["tune_corner"].maximum() == 100,
      "the boxes stop at their range (spacing >= 0.01, corner <= 100)")
check(w.session.tune_default == (0.8, 0.5, 0.0), "the defaults stay")
# the arrows: one step up, applied at once, the box keeps the focus
P.widgets["tune_amp"].setFocus(); P.widgets["tune_amp"].stepUp(); app.processEvents(); app.processEvents()
check(line().seg_tunes()[1][0] == 1.25 and P.widgets["tune_amp"].hasFocus(), f"arrow up: {line().seg_tunes()[1]}")
P.widgets["tune_amp"].stepDown(); app.processEvents(); app.processEvents()
check(line().seg_tunes()[1][0] == 1.2, "arrow down")
# rounded corners: shorter than square, smooth; back to square
P.widgets["tune_corner"].setValue(100); app.processEvents()
t = line().seg_tunes()[1]
add = meander_added(10, *t[:3])
check(t == (1.2, 0.4, 100.0, 0.0) and 0 < add < meander_steps(10, 0.4) * 1.2, f"corner 100 %: {t}, adds {add:.3f}")
check(P.widgets["length"].text() == f"{10 + add:.3f}  (+{add:.3f} mm)", f"its delta: {P.widgets['length'].text()}")
pts = meander_points(0, 0, 10, 0, *t[:3])
check(len(pts) > 4 * meander_steps(10, 0.4) and abs(polyline_length(pts) - 10 - add) < 1e-9, "drawn with arcs")
P.widgets["tune_corner"].setValue(150); app.processEvents()
check(line().seg_tunes()[1][2] == 100.0, "corner over 100 %: the box stops at 100")
P.widgets["tune_corner"].setValue(0); app.processEvents()
# an old two-value meander reads as square
s0 = Session(path="x"); s0.set_path("A", "B", [(1, 2)], [], [], [], [None, (1.0, 0.4)])
check(s0.paths["A|B"][5] == [None, (1.0, 0.4, 0.0, 0.0)], "an old [a, s] meander: corner 0")
# picked on its drawn line
v.fit(); v.centerOn(200, 70); v.scale(6, 6); app.processEvents()
v.set_selection([], []); app.processEvents()
hit = v.line_at(v.mapFromScene(QPointF(200.2, 70.5)))
check(hit is not None and v.lines[hit[0]].net == "/DDR3_DQ8" and hit[1] == 1, "picked on the meander's edge")

# through a new point (both halves keep it), undo; a segment move keeps it on the moved one
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
drawn = v.shapes[(key, 1)].pts
mx, my = min(drawn, key=lambda p: abs(p[0] - 200) + abs(p[1] - 70) * 9)         # on the drawn meander, near the middle
check(v.line_at(v.mapFromScene(QPointF(200, 70))) is None or v.line_at(v.mapFromScene(QPointF(200, 70)))[1] != 1,
      "off its drawn line (inside the band): not the meander")
QTest.mouseDClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(QPointF(mx, my))); app.processEvents()
check(line().seg_tunes() == [None, (1.2, 0.4, 0.0, 0.0), (1.2, 0.4, 0.0, 0.0), None], f"a new point: both halves {line().seg_tunes()}")
w.undo(); app.processEvents()
check(line().seg_tunes() == [None, (1.2, 0.4, 0.0, 0.0), None], "undo")

# right-click menu: remove, add
m = w.segment_menu(key, 1)
rm = next(a for a in m.actions() if a.text() == "Remove meander")
check(rm.isEnabled(), "menu: Remove meander")
rm.trigger(); app.processEvents()
check(line().seg_tunes() == [None, None, None], "removed from the menu")
m = w.segment_menu(key, 1)
next(a for a in m.actions() if a.text().startswith("Add meander")).trigger(); app.processEvents()
check(line().seg_tunes()[1] == (0.8, 0.5, 0.0, 0.0), "added from the menu (defaults)")

# kept; Clear layers keeps, Clear net drops
check("tunes = [[], [0.8, 0.5, 0.0], []]" in open(w.session.path, encoding="utf8").read(), "kept in [[paths]]")
s = Session.load(w.session.path)
check(s.tune_default == (0.8, 0.5, 0.0) and list(s.paths.values())[0][5] == [None, (0.8, 0.5, 0.0, 0.0), None], "read back")
w.clear_net_layers("/DDR3_DQ8"); app.processEvents()
check(line().seg_tunes()[1] == (0.8, 0.5, 0.0, 0.0), "Clear layers keeps the meander")
w.clear_net("/DDR3_DQ8"); app.processEvents()
check(not any(line().seg_tunes()), "Clear net drops it")

# the Project tab scrolls in a short top panel; the wheel over an unfocused box scrolls, does not change it
from PySide6.QtCore import QPoint                   # noqa: E402
from PySide6.QtGui import QWheelEvent               # noqa: E402
w.top_tabs.setCurrentWidget(w.prefs); w.prefs.resize(300, 120); app.processEvents()
sb = w.prefs.scroll.verticalScrollBar()
check(sb.maximum() > 0, f"Project tab: scrolls ({sb.maximum()} px)")
box = w.prefs.tune["corner"]
box.clearFocus(); sb.setValue(0); before = box.value()
ev = QWheelEvent(QPointF(5, 5), QPointF(box.mapToGlobal(QPoint(5, 5))), QPoint(0, 0), QPoint(0, -120),
                 Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
QApplication.sendEvent(box, ev); app.processEvents()
check(box.value() == before and sb.value() > 0, f"wheel over an unfocused box: the tab scrolls ({sb.value()})")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
