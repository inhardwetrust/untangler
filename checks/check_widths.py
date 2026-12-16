# check_widths.py — width classes: the Defines tab (Default + own classes: add, rename,
# width, remove), a net's class (Nets menu, Selection tab), the tracks drawn at its width,
# session.toml.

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

from PySide6.QtWidgets import QApplication, QMenu   # noqa: E402

from model.session import Session                   # noqa: E402
from view.scope_tree import KEY_ROLE                 # noqa: E402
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
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8", "/DDR3_DQ9", "/DDR3_DQ0"]); app.processEvents()
D, T = w.defines, w.defines.table
v = w.view


def tracks(net):
    k = next(k for k, l in enumerate(v.lines) if l.net == net)
    return [it.pen().widthF() for it in v.line_items[k].items if not it.pen().isCosmetic()]


for net in ("/DDR3_DQ8", "/DDR3_DQ9", "/DDR3_DQ0"):
    l = next(l for l in w.lines if l.net == net)
    w.change_paths([(l.a, l.b, [], ["F.Cu"])])
app.processEvents()

# the Defines tab: Default always, its width = Project's
check([w.top_tabs.tabText(i) for i in range(w.top_tabs.count())] == ["Selection", "Project", "Defines", "Diff pairs"], "the tabs")
check(D.class_names() == ["Default"] and T.item(0, 1).text() == "0.100", "only Default, 0.100")
T.selectRow(0); app.processEvents()
check(not D.remove_btn.isEnabled(), "Default cannot be removed")
T.item(0, 0).setText("X"); app.processEvents()
check(D.class_names() == ["Default"], "Default keeps its name")
T.item(0, 1).setText("0.12"); app.processEvents()
check(w.session.track_width == 0.12 and abs(w.prefs.track_width.value() - 0.12) < 1e-9,
      "Default's width edited here = the Project default")
check(tracks("/DDR3_DQ8") == [0.12], f"tracks follow ({tracks('/DDR3_DQ8')})")

# add, rename, width
D.add_btn.click(); app.processEvents()
check(D.class_names() == ["Default", "W1"] and T.item(1, 1).text() == "0.120", f"Add: W1 at the default width {D.class_names()}")
T.item(1, 0).setText("fine"); app.processEvents()
check(D.class_names() == ["Default", "fine"], "renamed in place")
T.item(1, 1).setText("0,08"); app.processEvents()
check(w.session.width_classes == {"fine": 0.08}, f"width in place (comma ok): {w.session.width_classes}")
T.item(1, 1).setText("abc"); app.processEvents()
check(w.session.width_classes == {"fine": 0.08} and T.item(1, 1).text() == "0.080", "a bad width refused, shown back")
D.add_btn.click(); app.processEvents()
T.item(2, 0).setText("fine"); app.processEvents()
check(D.class_names() == ["Default", "fine", "W1"], "a taken name refused")

# a class for nets: the Nets menu
w.netpick.select_keys(["/DDR3_DQ8", "/DDR3_DQ9"]); app.processEvents()
m = QMenu()
w._net_menu(m, "item", "/DDR3_DQ8", [])
sub = next(a.menu() for a in m.actions() if a.menu() and a.text().startswith("Width class"))
check(sub.title() == "Width class (2 nets)", sub.title())
acts = [a for a in sub.actions() if a.isCheckable()]
check([a.text().split()[0] for a in acts] == ["Default", "fine", "W1"] and acts[0].isChecked(), "choices, Default checked")
acts[1].trigger(); app.processEvents()
check(w.session.width_class_of("/DDR3_DQ8") == "fine" and w.session.width_class_of("/DDR3_DQ9") == "fine",
      "both nets: fine")
check(tracks("/DDR3_DQ8") == [0.08] and tracks("/DDR3_DQ0") == [0.12], "their tracks 0.08, the others Default")
check(sorted(w.netpick.selected_keys()) == ["/DDR3_DQ8", "/DDR3_DQ9"], "the Nets selection stays")
check(T.item(1, 2).text() == "2", "Defines: fine used by 2 nets")
row = next(w.netpick.sandbox.child(i) for i in range(w.netpick.sandbox.childCount())
           if w.netpick.sandbox.child(i).data(0, KEY_ROLE) == "/DDR3_DQ8")
check("[fine 0.080]" in row.text(0), f"the Nets row shows it: {row.text(0)}")

# the Selection tab: a net, and a segment
w.select_nets(["/DDR3_DQ0"]); app.processEvents()
P = w.props
check(P.widgets["width_class"].currentText().startswith("Default"), "net: Width class Default")
combo = P.widgets["width_class"]
i = next(i for i in range(combo.count()) if combo.itemData(i) == "W1")
combo.setCurrentIndex(i); combo.activated.emit(i); app.processEvents()
check(w.session.width_class_of("/DDR3_DQ0") == "W1", "set from the Selection tab")
k8 = next(l.key for l in w.lines if l.net == "/DDR3_DQ8")
v.set_selection(["/DDR3_DQ8"], [("seg", k8, 0)]); w.update_props(); app.processEvents()
check(P.widgets["width_class"].currentText().startswith("fine"), "segment: its net's class")

# a wider class: picked anywhere on the track
w.set_nets_width_class(["/DDR3_DQ9"], "Default"); app.processEvents()      # DQ8 alone in fine
T.item(1, 1).setText("1.0"); app.processEvents()
l8 = next(l for l in v.lines if l.net == "/DDR3_DQ8")
(x0, y0), (x1, y1) = l8.points()[0], l8.points()[1]
mx, my = (x0 + x1) / 2, (y0 + y1) / 2
dx, dy = x1 - x0, y1 - y0
n = (dx * dx + dy * dy) ** 0.5
v.fit(); v.centerOn(mx, my); v.scale(8, 8); app.processEvents()
off = v.mapFromScene(mx - dy / n * 0.4, my + dx / n * 0.4)                 # 0.4 mm off the middle: on the 1 mm track
hit = v.line_at(off)
check(hit is not None and v.lines[hit[0]].net == "/DDR3_DQ8", "a 1 mm track is picked 0.4 mm off its middle")
T.item(1, 1).setText("0.08"); app.processEvents()

# remove: its nets back to Default
T.selectRow(1); app.processEvents()
check(D.remove_btn.isEnabled(), "fine can be removed")
D.remove_btn.click(); app.processEvents()
check(D.class_names() == ["Default", "W1"] and w.session.width_class_of("/DDR3_DQ8") == "Default",
      "removed; its nets Default again")
check(tracks("/DDR3_DQ8") == [0.12], "drawn at Default")

# a segment's own width: (net) = its net's class; split / join / move keep it; menu; class removal
D.add_btn.click(); app.processEvents()
T.item(2, 0).setText("wide"); T.item(2, 1).setText("0.3"); app.processEvents()
l8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
w.change_paths([(l8.a, l8.b, [((l8.x0 + l8.x1) / 2, (l8.y0 + l8.y1) / 2 + 1)], ["F.Cu", "F.Cu"])]); app.processEvents()
k8 = next(l.key for l in w.lines if l.net == "/DDR3_DQ8")
v.set_selection(["/DDR3_DQ8"], [("seg", k8, 1)]); w.update_props(); app.processEvents()
combo = P.widgets["seg_width"]
check(combo.currentText().startswith("(net)") and P.widgets["width_mm"].text() == "0.120", "segment: (net), 0.120 mm")
i = next(i for i in range(combo.count()) if combo.itemData(i) == "wide")
combo.setCurrentIndex(i); combo.activated.emit(i); app.processEvents()
l8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(l8.seg_widths() == ["", "wide"] and tracks("/DDR3_DQ8") == [0.12, 0.3], f"segment 2 wide: {tracks('/DDR3_DQ8')}")
w.set_nets_width_class(["/DDR3_DQ8"], "W1"); app.processEvents()
check(tracks("/DDR3_DQ8") == [0.12, 0.3], "a net class change leaves the own width (W1 = 0.12 too)")
T.item(1, 1).setText("0.2"); app.processEvents()                    # W1 -> 0.2
check(tracks("/DDR3_DQ8") == [0.2, 0.3], f"segment 1 follows its net's class, 2 its own: {tracks('/DDR3_DQ8')}")
# the segment menu: one segment
m = w.segment_menu(k8, 0)
sub = next(a.menu() for a in m.actions() if a.menu() and a.menu().title() == "Width")
acts = [a for a in sub.actions() if a.isCheckable()]
check(acts[0].isChecked() and acts[0].text().startswith("(net)"), "menu: segment 1 is (net)")
next(a for a in acts if a.text().startswith("Default")).trigger(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", "wide"]
      and tracks("/DDR3_DQ8") == [0.12, 0.3], "menu: segment 1 Default (0.12), not its net's W1")
# a new point on the wide segment: both halves wide; undo
v.set_selection(["/DDR3_DQ8"], [])
pts = next(l for l in v.lines if l.net == "/DDR3_DQ8").points()
mx, my = (pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2
from PySide6.QtCore import QPointF, Qt              # noqa: E402
from PySide6.QtTest import QTest                    # noqa: E402
v.fit(); v.centerOn(mx, my); app.processEvents()
QTest.mouseDClick(v.viewport(), Qt.LeftButton, Qt.NoModifier, v.mapFromScene(QPointF(mx, my))); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", "wide", "wide"],
      "a new point: both halves keep the width")
w.undo(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", "wide"], "undo brings it back")
# Clear layers keeps widths; class removal / rename reach the segments
w.clear_net_layers("/DDR3_DQ8"); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", "wide"], "Clear layers keeps widths")
T.item(2, 0).setText("broad"); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", "broad"], "a rename reaches segments")
check("widths = [\"Default\", \"broad\"]" in open(w.session.path, encoding="utf8").read(), "kept in [[paths]]")
T.selectRow(2); D.remove_btn.click(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths() == ["Default", ""], "a removed class: (net) again")
w.clear_net("/DDR3_DQ8"); app.processEvents()
check(not any(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_widths()), "Clear net: no own widths")
w.set_nets_width_class(["/DDR3_DQ8"], "Default"); T.item(1, 1).setText("0.12"); app.processEvents()

# kept
s = Session.load(w.session.path)
check(s.width_classes == {"W1": 0.12} and s.net_width == {"/DDR3_DQ0": "W1"} and s.track_width == 0.12,
      f"session.toml: {s.width_classes} {s.net_width} {s.track_width}")
w.close()
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False); w.show(); app.processEvents()
check(w.defines.class_names() == ["Default", "W1"], "reopen: the classes back")
v = w.view
check(tracks("/DDR3_DQ0") == [0.12], "reopen: DQ0 at W1's width")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
