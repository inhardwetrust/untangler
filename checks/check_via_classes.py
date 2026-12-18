# check_via_classes.py — via classes: Default in the Project tab and Defines, own classes
# (add, rename, values, a bad via refused, remove), a point's class (Selection tab), the
# via drawn at its real size with its clearance, kept on a point with no layer change,
# moved along with new points, session.toml.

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
from PySide6.QtWidgets import QApplication          # noqa: E402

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


app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8"]); app.processEvents()
V, T, v, P = w.defines.vias, w.defines.vias.table, w.view, w.props
row = lambda r: [T.item(r, c).text() for c in range(T.columnCount())]

# Default: Project tab and Defines in step
check(V.class_names() == ["Default"] and row(0) == ["Default", "0.400", "0.250", "0.100", "rest"], f"Default {row(0)}")
w.prefs.via["diameter"].setValue(0.45); app.processEvents()
check(row(0)[1] == "0.450" and w.session.via_default == (0.45, 0.25, 0.1), "Project diameter -> Defines")
T.item(0, 3).setText("0.12"); app.processEvents()
check(abs(w.prefs.via["clearance"].value() - 0.12) < 1e-9, "Defines clearance -> Project")
T.item(0, 2).setText("0.5"); app.processEvents()
check(w.session.via_default == (0.45, 0.25, 0.12) and row(0)[2] == "0.250", "hole >= diameter refused")
w.prefs.via["drill"].setValue(0.6); app.processEvents()
check(w.session.via_default[1] == 0.25 and abs(w.prefs.via["drill"].value() - 0.25) < 1e-9, "refused from Project too")
T.selectRow(0); app.processEvents()
check(not V.remove_btn.isEnabled(), "Default cannot be removed")

# own class
V.add_btn.click(); app.processEvents()
check(V.class_names() == ["Default", "V1"] and row(1)[1:4] == ["0.450", "0.250", "0.120"], f"Add V1 = Default {row(1)}")
T.item(1, 0).setText("small"); T.item(1, 1).setText("0.3"); T.item(1, 2).setText("0.15"); T.item(1, 3).setText("0,08")
app.processEvents()
check(w.session.via_classes == {"small": (0.3, 0.15, 0.08)}, f"renamed, values in place: {w.session.via_classes}")

# a via point
l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
mid = ((l.x0 + l.x1) / 2, (l.y0 + l.y1) / 2 + 1)
w.change_paths([(l.a, l.b, [mid], ["F.Cu", "B.Cu"])]); app.processEvents()
key = next(l.key for l in w.lines if l.net == "/DDR3_DQ8")
k = v.index[key]
def rings():
    """The rings of the middle point only (the end on the F.Cu pad is a via too, with B.Cu)."""
    return [it for it in v.line_items[k].items if it.data(0) == "via ring"
            and abs(it.boundingRect().center().x() - mid[0]) < 0.3 and abs(it.boundingRect().center().y() - mid[1]) < 0.3]
clear = lambda: [it for it in v.line_items[k].items if it.data(0) == "via clearance"
                 and abs(it.rect().center().x() - mid[0]) < 0.01 and abs(it.rect().center().y() - mid[1]) < 0.01]
pw = lambda: sorted(round(it.pen().widthF(), 4) for it in rings())
check(pw() == [0.1, 0.1] and len(clear()) == 1, f"Default via: ring (0.45-0.25)/2 = 0.1 thick ({pw()}), a clearance circle")
check(abs(clear()[0].rect().width() - (0.45 + 2 * 0.12)) < 1e-6, "clearance circle: diameter + 2 x clearance")
v.set_selection(["/DDR3_DQ8"], [("pt", key, 1)]); w.update_props(); app.processEvents()
c = P.widgets["via"]
check(c.currentText().startswith("Default") and P.widgets["via_now"].text() == "yes", "point: Via Default, a via here")
i = next(i for i in range(c.count()) if c.itemData(i) == "small")
c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(l.pt_vias() == ["", "small", ""], f"the point keeps 'small' {l.pt_vias()}")
k = v.index[key]
check(pw() == [0.075, 0.075] and abs(clear()[0].rect().width() - (0.3 + 0.16)) < 1e-6, f"drawn at small's size {pw()}")

# right click on the point: its menu with the via class
got = []
v.point_menu.disconnect()
v.point_menu.connect(lambda key_, i_, gpos: got.append((key_, i_)))
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
v.centerOn(*mid); app.processEvents()
v.right_click(QPointF(v.mapFromScene(QPointF(*mid))))
check(got == [(key, 1)] and v.objects == {("pt", key, 1)}, f"right click on the point: picked, its menu asked ({got})")
m = w.point_menu(key, 1)
acts = [a for a in m.actions() if a.isCheckable()]
acts = acts[:2]                                     # the via classes (the Corner section follows)
check([a.text().split()[0] for a in acts] == ["Default", "small"] and acts[1].isChecked(), "menu: Default / small, small checked")
acts[0].trigger(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").pt_vias() == ["", "", ""], "menu: Default set")
next(a for a in w.point_menu(key, 1).actions() if a.isCheckable() and a.text().startswith("small")).trigger()
app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").pt_vias() == ["", "small", ""], "menu: small again")
k = v.index[key]

# no layer change: no via drawn, the class kept; a change again: back with it
w.change_paths([(l.a, l.b, [mid], ["F.Cu", "F.Cu"])]); app.processEvents()
k = v.index[key]
l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(not [r for r in rings() if abs(r.pen().widthF() - 0.075) < 1e-9] and l.pt_vias()[1] == "small",
      "same layer both sides: no via drawn, the class kept")
v.set_selection(["/DDR3_DQ8"], [("pt", key, 1)]); w.update_props(); app.processEvents()
check(P.widgets["via_now"].text().startswith("no") and P.widgets["via"].currentText().startswith("small"),
      "Properties: no via here, class small")
w.change_paths([(l.a, l.b, [mid], ["F.Cu", "B.Cu"])]); app.processEvents()
k = v.index[key]
check(pw() == [0.075, 0.075], "a layer change again: the via back at small's size")

# a new point before it: the class moves with its point
v.set_selection(["/DDR3_DQ8"], [])
pts = v.lines[k].points()
mx, my = (pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2
v.fit(); v.centerOn(mx, my); app.processEvents()
QTest.mouseDClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(QPointF(mx, my))); app.processEvents()
l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(len(l.mid) == 2 and l.pt_vias() == ["", "", "small", ""], f"a new point before it: {l.pt_vias()}")
w.undo(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").pt_vias() == ["", "small", ""], "undo")
check(T.item(1, 4).text() == "1", "Defines: small used by 1 point")

# kept; rename and removal reach the point
check('vias = ["", "small", ""]' in open(w.session.path, encoding="utf8").read(), "kept in [[paths]]")
s = Session.load(w.session.path)
check(s.via_classes == {"small": (0.3, 0.15, 0.08)} and s.via_default == (0.45, 0.25, 0.12), "read back")
T.item(1, 0).setText("tiny"); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").pt_vias() == ["", "tiny", ""], "a rename reaches the point")
T.selectRow(1); V.remove_btn.click(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").pt_vias() == ["", "", ""] and V.class_names() == ["Default"],
      "removed: the point Default again")
w.clear_net("/DDR3_DQ8")

# Defines scrolls: the tables keep their rows' height, a short tab gets a scroll bar
from PySide6.QtWidgets import QScrollArea           # noqa: E402
for _ in range(6):
    w.add_width_class(); w.add_via_class()
w.top_tabs.setCurrentWidget(w.defines); w.left.setSizes([200, 200, 200, 100, 100]); app.processEvents()
sa = w.defines.findChild(QScrollArea)
check(w.defines.vias.table.height() >= 7 * w.defines.vias.table.rowHeight(0) and sa.verticalScrollBar().maximum() > 0,
      f"Defines scrolls (max {sa.verticalScrollBar().maximum()}), tables not squeezed")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
