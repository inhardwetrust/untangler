# check_layers.py — the Layers panel over the Sandbox: Work layers / Others, eyes,
# the copper following them, reordering by drop, virtual layers and their colors, saved.

import json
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

from PySide6.QtWidgets import QApplication          # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt        # noqa: E402
from PySide6.QtTest import QTest                     # noqa: E402
from PySide6.QtWidgets import QGraphicsSimpleTextItem  # noqa: E402
from view.scope_tree import KEY_ROLE                 # noqa: E402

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
answers = []
w.ask_text = lambda title, label, text="": answers.pop(0) if answers else None
L = w.layerpick
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8"]); app.processEvents()


def eye_click(name):
    """A real mouse click on the eye of a Work layers row (in the current window)."""
    P = w.layerpick
    t = P.tree
    it = next(P.sandbox.child(i) for i in range(P.sandbox.childCount()) if P.sandbox.child(i).data(0, KEY_ROLE) == name)
    t.scrollToItem(it)
    r = t.visualItemRect(it)
    x = t.header().sectionPosition(1) + t.header().sectionSize(1) // 2
    QTest.mouseClick(t.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(x, r.center().y())); app.processEvents()


def eye_of(name):
    return [l.visible for l in w.session.layers if l.ref == name]


# a fresh session (the default copper list): a real click on an eye toggles it, and it stays off
eye_click("B.Cu")
check(eye_of("B.Cu") == [False], f"fresh session: a click on the B.Cu eye turns it off ({eye_of('B.Cu')})")
check(not L.tree.selectedItems() and w.view.active_layer == "", "the eye click picks no row, no active layer")
w._fill_layers(); app.processEvents()
check(eye_of("B.Cu") == [False], "a refill keeps the eye off (no reset to the default list)")
eye_click("B.Cu")
check(eye_of("B.Cu") == [True], "a second click turns it on")

# placement: top right inside the view
vp = w.view.viewport().geometry(); g = w.layers.geometry()
check(w.layers.isVisible() and g.right() <= vp.right() and g.top() >= vp.top() and vp.right() - g.right() < 20,
      f"panel at the view's top right ({g.x()},{g.y()} {g.width()}x{g.height()} in {vp.width()}x{vp.height()})")
w.resize(1000, 700); app.processEvents()
vp = w.view.viewport().geometry(); g = w.layers.geometry()
check(vp.right() - g.right() < 20, "follows a resize")

# default: copper in Work layers, in order, with the board's names
check(L.keys("sandbox") == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"], f"default work = copper: {L.keys('sandbox')}")
check(L.sandbox.child(0).text(0) == "F.Cu (TOP)", f"label with the board's name: {L.sandbox.child(0).text(0)}")
check(len(L.keys("others")) == 27 and L.keys("others")[0] == "F.Adhes", f"Others: the rest in KiCad order ({len(L.keys('others'))})")

# move both ways, several at once
L.add_requested.emit(["F.SilkS", "Edge.Cuts"], "")
check(L.keys("sandbox")[-2:] == ["F.SilkS", "Edge.Cuts"] and "Edge.Cuts" not in L.keys("others"), "two layers into Work")
L.remove_requested.emit(["In1.Cu", "In2.Cu"])
check(L.keys("sandbox") == ["F.Cu", "B.Cu", "F.SilkS", "Edge.Cuts"] and L.keys("others")[:2] == ["In1.Cu", "In2.Cu"],
      "two back to Others, in their place there")
L.select_keys(["In1.Cu"]); L._dropped(L.sandbox)
check("In1.Cu" in L.keys("sandbox"), "drop onto Work layers adds")

# eye: kept, but the drawing does not change
def shown(layer):
    its = [it for it in w.view.copper_items if it.data(0) == layer]
    return sum(it.isVisible() for it in its), len(its)


check(shown("B.Cu")[0] == shown("B.Cu")[1] > 0 and shown("F.Cu")[0] > 0, f"copper drawn: F {shown('F.Cu')}, B {shown('B.Cu')}")
L.visibility_requested.emit("B.Cu", False); app.processEvents()
check([l.visible for l in w.session.layers if l.ref == "B.Cu"] == [False], "eye off kept in the session")
check(shown("B.Cu")[0] == 0 and shown("F.Cu")[0] == shown("F.Cu")[1], "eye off hides B.Cu tracks only")
vias = [it for it in w.view.copper_items if it.data(0) == "via"]
check(vias and all(it.isVisible() for it in vias), "vias stay while a copper layer is shown")
L.remove_requested.emit(["F.Cu"]); app.processEvents()
check(shown("F.Cu")[0] == 0 and all(it.isVisible() for it in vias), "F.Cu out of Work: its tracks hidden, vias stay (In1.Cu shown)")
L.visibility_requested.emit("In1.Cu", False); app.processEvents()
check(not any(it.isVisible() for it in vias), "no copper layer shown: the vias go too")
L.visibility_requested.emit("In1.Cu", True)
w.act_copper.setChecked(False); w.act_copper.setChecked(True)
check(shown("F.Cu")[0] == 0, "the Copper toggle keeps the layer choice")
L.add_requested.emit(["F.Cu"], ""); L.visibility_requested.emit("B.Cu", True); app.processEvents()
check(shown("F.Cu")[0] > 0 and shown("B.Cu")[0] > 0 and all(it.isVisible() for it in vias), "both back")

# reorder by drag: the top of the list is drawn on top
order = L.keys("sandbox")
check(order[-1] == "F.Cu", f"F.Cu came back at the end: {order}")
z = lambda layer: next(it.zValue() for it in w.view.copper_items if it.data(0) == layer)
check(z("B.Cu") > z("F.Cu"), "B.Cu above F.Cu now (it is higher in the list)")
L.select_keys(["F.Cu"]); L._dropped(L.sandbox.child(0), False)
check(L.keys("sandbox")[0] == "F.Cu", f"drop on the first row's upper half: first ({L.keys('sandbox')})")
check(z("F.Cu") > z("B.Cu"), "F.Cu drawn on top again")
edge = L.keys("sandbox").index("Edge.Cuts")
L.select_keys(["F.Cu", "In1.Cu"]); L._dropped(L.sandbox.child(edge), True)
check(L.keys("sandbox")[-3:] == ["Edge.Cuts", "F.Cu", "In1.Cu"], f"two dropped on a row's lower half: after it, in order ({L.keys('sandbox')})")
L.select_keys(["F.Cu", "In1.Cu"]); L._dropped(L.sandbox.child(0), False)
L.select_keys(["In2.Cu"]); L._dropped(L.sandbox.child(1), True)
check(L.keys("sandbox")[:3] == ["F.Cu", "In1.Cu", "In2.Cu"], f"from Others onto a row: added there ({L.keys('sandbox')})")
L.remove_requested.emit(["In2.Cu"])

# virtual layers
answers.append("draft A")
w.new_virtual_layer()
check(L.keys("sandbox")[-1] == "draft A" and w.session.layers[-1].virtual, "virtual layer made, at the end of Work")
answers.append("F.Cu"); w.new_virtual_layer()
answers.append("In2.Cu"); w.new_virtual_layer()
check([l.ref for l in w.session.layers if l.virtual] == ["draft A"], "a board layer's name is refused (also one in Others)")
L.remove_requested.emit(["draft A"])
check("draft A" in L.keys("sandbox"), "Remove does not throw a virtual layer away")
answers.append("draft B"); w.rename_virtual_layer("draft A")
check("draft B" in L.keys("sandbox") and "draft A" not in L.keys("sandbox"), "rename")
L.visibility_requested.emit("draft B", False)
c0 = w.session.layers[-1].color
check(c0 is not None and L.sandbox.child(L.sandbox.childCount() - 1).icon(0).isNull() is False, f"a virtual layer has a color {c0} and a swatch")
w.ask_color = lambda rgb, title: (10, 20, 30)
w.color_virtual_layer("draft B")
check(w.session.layers[-1].color == (10, 20, 30), "Color... sets it")
w.ask_color = lambda rgb, title: None
w.color_virtual_layer("draft B")
check(w.session.layers[-1].color == (10, 20, 30), "a cancelled dialog keeps it")
w.session.set_layer_color("F.Cu", (1, 2, 3))
check(all(l.color is None for l in w.session.layers if not l.virtual), "board layers get no color")
answers.append("draft C"); w.new_virtual_layer()
check(w.session.layers[-1].color not in (None, (10, 20, 30)), "the next virtual layer gets a color not in use")
w.delete_virtual_layer("draft C")

# menu hook offers the virtual actions
from PySide6.QtWidgets import QMenu                 # noqa: E402
m = QMenu(); w._layer_menu(m, "root", "sandbox", [])
check([a.text() for a in m.actions() if a.text()] == ["New virtual layer..."], "Work layers menu: New virtual layer")
m = QMenu(); w._layer_menu(m, "item", "draft B", ["draft B"])
check({"Color...", "Rename virtual layer...", "Delete virtual layer"} <= {a.text() for a in m.actions()}, "virtual layer menu")
m = QMenu(); w._layer_menu(m, "item", "F.Cu", ["F.Cu"])
check(not [a for a in m.actions() if a.text()], "a board layer: no virtual actions")

# fold the panel and a folder; saved; back after reopen
w.layers.set_open(False); L.others.setExpanded(False); app.processEvents()
check(not L.isVisible() and w.layers.height() < 60, "panel folds to its title bar")
want = [(l.ref, l.visible, l.virtual) for l in w.session.layers]
w.close(); app.processEvents()
s = Session.load(Session.path_for(tmp))
check([(l.ref, l.visible, l.virtual) for l in s.layers] == want and s.layers_set, f"session.toml: {want}")
ui = json.load(open(os.path.join(tmp, "untangler", "ui.json"), encoding="utf-8"))
check(ui["layers_panel_open"] is False and ui["folded"]["layers"] == ["others"], "ui.json: panel and fold")
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.show(); app.processEvents()
check([(l.ref, l.visible, l.virtual) for l in w.session.layers] == want, "reopen: the same Work layers")
check(not w.layers.is_open and not w.layerpick.others.isExpanded(), "reopen: panel folded, Others folded")

# emptied Work layers stay empty (no copper put back)
w.layers.set_open(True)
w.layerpick.remove_requested.emit([l.ref for l in w.session.layers if not l.virtual])
w.delete_virtual_layer("draft B")
w.close(); app.processEvents()
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
check(w.layerpick.keys("sandbox") == [], "an emptied Work layers stays empty")
# the layer picked in the panel: its copper over the others (as KiCad)
w.session.layers_set = True
for n in ("F.Cu", "B.Cu"):
    if n not in w.session.layer_names():
        w.add_layers([n], "")
for n in ("F.Cu", "B.Cu"):
    w.set_layer_visible(n, True)
app.processEvents()
def ztop(layer):
    zs = [it.zValue() for it in w.view.copper_items if it.data(0) == layer]
    return max(zs) if zs else None
names = w.session.layer_names()
upper, lower = ("F.Cu", "B.Cu") if names.index("F.Cu") < names.index("B.Cu") else ("B.Cu", "F.Cu")
check(ztop(upper) > ztop(lower), f"by the list: {upper} over {lower}")
w.layerpick.select_keys([lower]); w._layer_picked([lower]); app.processEvents()
check(w.view.active_layer == lower and ztop(lower) > ztop(upper), f"{lower} picked: drawn over {upper}")
w._layer_picked([]); app.processEvents()
check(w.view.active_layer == "" and ztop(upper) > ztop(lower), "nothing picked: the list's order again")
w._layer_picked(["Edge.Cuts"] if "Edge.Cuts" not in names else ["no-such"]); app.processEvents()
check(w.view.active_layer == "", "a layer not in Work layers: no active layer")

# the lines' segments stack the same way: a picked net on top, then the active layer, then the list
w.add_nets(["/DDR3_DQ8", "/DDR3_DQ0"]); app.processEvents()
la = next(l for l in w.lines if l.net == "/DDR3_DQ8")
lb = next(l for l in w.lines if l.net == "/DDR3_DQ0")
w.change_paths([(la.a, la.b, [], [upper]), (lb.a, lb.b, [], [lower])]); app.processEvents()
w.view.set_selection([], []); w._layer_picked([]); app.processEvents()
def zline(net):
    k = next(k for k, l in enumerate(w.view.lines) if l.net == net)
    return max(it.zValue() for it in w.view.line_items[k].items if isinstance(it, QGraphicsLineItem))
from PySide6.QtWidgets import QGraphicsLineItem    # noqa: E402
check(zline("/DDR3_DQ8") > zline("/DDR3_DQ0"), f"lines by the list: {upper} segment over {lower}")
w._layer_picked([lower]); app.processEvents()
check(zline("/DDR3_DQ0") > zline("/DDR3_DQ8"), f"{lower} active: its segment on top")
w.view.set_selection(["/DDR3_DQ8"], []); w.view.set_lines(w.view.lines); app.processEvents()
check(zline("/DDR3_DQ8") > zline("/DDR3_DQ0"), "a picked net over the active layer")
w.view.set_selection([], []); w.view.set_lines(w.view.lines); w._layer_picked([]); app.processEvents()

# eye off: the layer's segments, their points and the KiCad pads on it are not drawn, not picked
w.change_paths([(la.a, la.b, [], ["F.Cu"]), (lb.a, lb.b, [], [])]); app.processEvents()
kq = lambda net: next(k for k, l in enumerate(w.view.lines) if l.net == net)
b8 = next(p for p in w.view.pads if p.ref == "U6" and p.number == "B8")
pad_items = [it for it in next(items for p, items in w.view.pad_items if p is b8)
             if not isinstance(it, QGraphicsSimpleTextItem)]      # (its text: by zoom)
check(w.view.line_items[kq("/DDR3_DQ8")].items and all(it.isVisible() for it in pad_items), "F.Cu shown: segment and pad drawn")
eye_click("F.Cu")
check(eye_of("F.Cu") == [False], "F.Cu eye off by a click")
check(not w.view.line_items[kq("/DDR3_DQ8")].items, "its segment (on F.Cu) is not drawn")
check(w.view.line_items[kq("/DDR3_DQ0")].items, "a segment without a layer still is")
pa = w.view.lines[kq("/DDR3_DQ8")].points()
mx, my = (pa[0][0] + pa[1][0]) / 2, (pa[0][1] + pa[1][1]) / 2
hit = w.view.line_at(w.view.mapFromScene(QPointF(mx, my)))
check(hit is None or w.view.lines[hit[0]].net != "/DDR3_DQ8", "a hidden segment is not picked")
check(not any(it.isVisible() for it in pad_items) and w.view.pad_at(b8.x + 0.1, b8.y) is None,
      "U6 pads (F.Cu only) hidden and not picked")
fcu = [it for it in w.view.copper_items if it.data(0) == "F.Cu"]
check(fcu and not any(it.isVisible() for it in fcu), "KiCad F.Cu tracks hidden")
w.view.set_selection(["/DDR3_DQ8"], []); app.processEvents()
check(not [h for h in w.view.handles if h[1] == kq("/DDR3_DQ8")], "no points of a hidden segment")
w.view.set_selection([], []); app.processEvents()
eye_click("F.Cu")
check(w.view.line_items[kq("/DDR3_DQ8")].items and all(it.isVisible() for it in pad_items)
      and w.view.pad_at(b8.x + 0.1, b8.y) is b8, "eye on: segment and pad back")

w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
