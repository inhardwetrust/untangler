# check_props.py — segment layers, points as vias, object selection and the Properties panel.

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

from PySide6.QtCore import QEvent, QPointF, Qt        # noqa: E402
from PySide6.QtGui import QKeyEvent                    # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

from model.connections import Line, insert_point, remove_point   # noqa: E402
from model.session import Session                      # noqa: E402
from view.main_window import MainWindow                # noqa: E402
from view.properties import MIXED                      # noqa: E402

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
l = Line("n", "C", 0, 0, 10, 0, "A.1", "B.1", a_layers=("F.Cu",), b_layers=("F.Cu",))
check(l.seg_layers() == [""] and l.point_kinds() == ["pad", "pad"], "a plain line: no layer, two pads")
l.mid, l.layers = insert_point(l.mid, l.seg_layers(), 0, (5, 0))
check(l.mid == [(5, 0)] and l.layers == ["", ""], "a point splits the segment")
l.layers = ["F.Cu", "B.Cu"]
check(l.point_kinds() == ["pad", "via", "pad via"], f"F.Cu | B.Cu: the point is a via, pad b (F.Cu) too: {l.point_kinds()}")
l.layers = ["F.Cu", "F.Cu"]
check(l.point_kinds() == ["pad", "point", "pad"], "same layer on both sides: a plain point")
l.layers = ["F.Cu", ""]
check(l.point_kinds() == ["pad", "point", "pad"], "a side without a layer: no via")
m, lay = insert_point([(5, 0)], ["F.Cu", "B.Cu"], 1, (7, 0))
check(m == [(5, 0), (7, 0)] and lay == ["F.Cu", "B.Cu", "B.Cu"], "split keeps the layer on both halves")
m, lay = remove_point(m, lay, 0)
check(m == [(7, 0)] and lay == ["F.Cu", "B.Cu"], "removing a point: the first segment's layer")
m, lay = remove_point([(5, 0)], ["", "B.Cu"], 0)
check(lay == ["B.Cu"], "removing a point: the second's layer when the first has none")
thru = Line("n", "C", 0, 0, 1, 0, "A.1", "B.1", layers=["In1.Cu"], a_layers=("F.Cu", "In1.Cu", "B.Cu"), b_layers=("F.Cu",))
check(thru.point_kinds() == ["pad", "pad via"], "a through pad has the layer: no via there")

# session: layers kept; a straight line with a layer is kept too
s = Session(path=os.path.join(tmp, "x", "s.toml"))
s.set_path("U1.A1", "U6.B2", [(1.0, 2.0)], ["F.Cu", ""])
s.set_path("U1.C3", "U6.D4", [], ["B.Cu"])
s.set_path("U1.E5", "U6.F6", [], [""])
check(len(s.paths) == 2, "no points but a layer: kept; nothing at all: not kept")
s.save()
s2 = Session.load(s.path)
check(s2.paths == s.paths, f"layers saved and read back: {s2.paths}")

# ---- window ----
app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 850); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8", "/DDR3_DQ0"]); app.processEvents()
v, P = w.view, w.props
check(P.summary.text() == "Nothing selected", "nothing selected")
w.select_net("/DDR3_DQ8"); app.processEvents()
check(P.summary.text() == "1 net" and P.widgets["net"].text() == "/DDR3_DQ8", "a net: its properties")
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
k8 = dq8.key

# a click on the line's middle selects the segment
mx, my = (dq8.x0 + dq8.x1) / 2, (dq8.y0 + dq8.y1) / 2
v.zoom_box(mx - 3, my - 3, mx + 3, my + 3); app.processEvents()


def mouse(kind, x, y, mods=Qt.NoModifier):
    from PySide6.QtGui import QMouseEvent
    p = QPointF(v.mapFromScene(QPointF(x, y)))
    e = QMouseEvent(kind, p, v.viewport().mapToGlobal(p.toPoint()), Qt.LeftButton,
                    Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, mods)
    {QEvent.MouseButtonPress: v.mousePressEvent, QEvent.MouseButtonRelease: v.mouseReleaseEvent,
     QEvent.MouseButtonDblClick: v.mouseDoubleClickEvent}[kind](e)
    app.processEvents()


mouse(QEvent.MouseButtonPress, mx, my); mouse(QEvent.MouseButtonRelease, mx, my)
check(v.objects == {("seg", k8, 0)} and v.selected == {"/DDR3_DQ8"}, f"click on the line: the segment picked {v.objects}")
check(P.summary.text() == "1 segment" and P.widgets["layer"].currentText() == "(none)", "Properties: one segment, no layer")
ends = P.widgets["ends"].text()
check(ends.startswith("U1.E2 (") and "\u2192 U6.D7 (" in ends and "DQ" in ends, f"From / to with the pin names: {ends}")
check([P.widgets["layer"].itemText(i) for i in range(P.widgets["layer"].count())][:5] ==
      ["(none)", "F.Cu", "In1.Cu", "In2.Cu", "B.Cu"], "Layer choices: (none) + Work layers")

# set the layer in the panel
combo = P.widgets["layer"]
combo.setCurrentIndex(1); combo.activated.emit(1); app.processEvents(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.seg_layers() == ["F.Cu"] and w.session.paths[k8][2] == ["F.Cu"], "Layer set through the panel: F.Cu")
check(P.widgets["layer"].currentText() == "F.Cu", "the panel shows it")
outl = [it for it in v.line_items[v.index[k8]].items if not it.pen().isCosmetic() and it.data(0) != "via ring"]
check(len(outl) == 1 and outl[0].pen().color().red() == 200, "the segment is a track in F.Cu's color")
check(abs(outl[0].pen().widthF() - 0.1) < 1e-9, f"its real width: the default 0.1 mm ({outl[0].pen().widthF()})")

# the Project tab: the default track width, kept in session.toml, redrawn, scales with the zoom
w.top_tabs.setCurrentWidget(w.prefs)
w.prefs.track_width.setValue(0.25); app.processEvents()
outl = [it for it in v.line_items[v.index[k8]].items if not it.pen().isCosmetic() and it.data(0) != "via ring"]
check(outl and abs(outl[0].pen().widthF() - 0.25) < 1e-9 and w.session.track_width == 0.25,
      "Project tab: track width 0.25 mm drawn")
check("track_width = 0.25" in open(w.session.path, encoding="utf8").read(), "kept in session.toml")
from model.session import Session as _S             # noqa: E402
check(_S.load(w.session.path).track_width == 0.25, "read back")
z0 = v.transform().m11(); px0 = 0.25 * z0
v.scale(4, 4); app.processEvents()
check(abs(0.25 * v.transform().m11() - 4 * px0) < 1e-6, "zoom in x4: the track 4x wider on screen")
v.scale(0.25, 0.25)
w.prefs.track_width.setValue(0.1); app.processEvents()
w.top_tabs.setCurrentWidget(w.props)

# the net's center line over a track: only while the track is wide enough on screen
from view.sandbox_view import NET_LINE_PX           # noqa: E402
sel_keep = (set(v.selected), set(v.objects))
v.set_selection([], []); app.processEvents()
center = lambda: [it for it in v.line_items[v.index[k8]].items if it.data(0) == "center"]
plain = [it for l in v.lines if not any(l.seg_layers()) for it in v.line_items[v.index[l.key]].items]
v.fit(); v.scale(NET_LINE_PX * 0.5 / (0.1 * v.transform().m11()), NET_LINE_PX * 0.5 / (0.1 * v.transform().m11()))
v.update_pad_text(); app.processEvents()
check(center() and not any(it.isVisible() for it in center()), "zoomed out: the track's center line hidden")
check(plain and all(it.isVisible() for it in plain if it.data(0) is None and it.pen().isCosmetic()),
      "a line without a layer stays")
f = 4 / 0.5
v.scale(f, f); v.update_pad_text(); app.processEvents()
check(all(it.isVisible() for it in center()), "zoomed in: back")
v.scale(1 / f, 1 / f); v.update_pad_text()
v.set_selection([dq8.net], []); app.processEvents()
thin = [it for it in v.line_items[v.index[k8]].items if it.pen().isCosmetic() and it.pen().widthF() == 3]
check(thin and all(it.isVisible() for it in thin), "a picked net keeps its line zoomed out")
v.set_selection(*sel_keep); v.fit(); app.processEvents()
check(dq8.point_kinds() == ["pad", "pad"], "F.Cu on F.Cu pads: no via")

# double click adds a point (picked), then the second half goes to B.Cu -> the point is a via
mouse(QEvent.MouseButtonDblClick, mx, my)
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(len(dq8.mid) == 1 and v.objects == {("pt", k8, 1)} and dq8.seg_layers() == ["F.Cu", "F.Cu"],
      f"double click: a point, picked, both halves F.Cu ({v.objects})")
check(P.summary.text() == "1 point" and P.widgets["kind"].text() == "point", "Properties: a point")
v.set_selection(["/DDR3_DQ8"], [("seg", k8, 1)]); w.update_props()
w.edit_property("layer", "B.Cu"); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.point_kinds() == ["pad", "via", "pad via"], f"F.Cu | B.Cu: the point is a via, the end on the F.Cu pad too: {dq8.point_kinds()}")
# length by layer and vias: in the segment view and in the net view
import math as _m                                # noqa: E402
segs = dq8.segments()
la, lb = (_m.hypot(x1 - x0, y1 - y0) for x0, y0, x1, y1 in segs)
check(P.widgets["net_vias"].text() == "2" and "F.Cu" in P.widgets["net_by_layer"].text()
      and "B.Cu" in P.widgets["net_by_layer"].text(), f"net vias 2, by layer: {P.widgets['net_by_layer'].text()}")
tot, by, nv = w.net_stats("/DDR3_DQ8")
check(abs(by["F.Cu"] - la) < 1e-6 and abs(by["B.Cu"] - lb) < 1e-6 and abs(tot - la - lb) < 1e-6 and nv == 2,
      f"net_stats: F.Cu {by['F.Cu']:.2f} B.Cu {by['B.Cu']:.2f} vias {nv}")
v.set_selection(["/DDR3_DQ8", "/DDR3_DQ0"], []); w.update_props(); app.processEvents()
check(P.widgets["vias"].text() == "<mixed>" and "DDR3_DQ8: " in P.widgets["by_net"].text()
      and "2 vias" in P.widgets["by_net"].text(), "two nets: vias mixed, a row per net")
v.set_selection(["/DDR3_DQ8"], []); w.update_props(); app.processEvents()
check(P.widgets["vias"].text() == "2" and abs(float(P.widgets["length"].text()) - tot) < 0.01,
      f"one net: length {P.widgets['length'].text()}, 2 vias")
halves = [it for it in v.line_items[v.index[k8]].items if it.__class__.__name__ == "QGraphicsPathItem"]
cols = sorted({(h.pen().color().red(), h.pen().color().green(), h.pen().color().blue()) for h in halves})
check(len(halves) == 4 and cols == [(77, 127, 196), (200, 52, 52)],
      f"two via rings, each half red (F.Cu) and half blue (B.Cu): {len(halves)} halves {cols}")

# copper colors: a KiCad via in slices, one per copper layer
w.pad_mode.setCurrentIndex(w.pad_mode.findData("copper")); app.processEvents()
vias = [it for it in v.copper_items if it.data(0) == "via"]
vcols = {(it.brush().color().red(), it.brush().color().green(), it.brush().color().blue()) for it in vias}
check(vias and all(it.__class__.__name__ == "QGraphicsPathItem" for it in vias) and len(vcols) == 4,
      f"copper colors: KiCad vias in four slices ({len(vcols)} colors)")
w.pad_mode.setCurrentIndex(w.pad_mode.findData("net")); app.processEvents()
check(all(it.__class__.__name__ == "QGraphicsEllipseItem" for it in v.copper_items if it.data(0) == "via"),
      "net colors: vias grey rings again")
w.undo(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.seg_layers() == ["F.Cu", "F.Cu"], "undo: back to F.Cu")
w.redo(); app.processEvents()

# two points with different X: <mixed>, one value for both, one undo step
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
x2 = dq8.mid[0][0] + 2
w.change_path(dq8.a, dq8.b, dq8.mid + [(x2, dq8.mid[0][1] + 0.5)], dq8.seg_layers() + ["B.Cu"]); app.processEvents()
v.set_selection(["/DDR3_DQ8"], [("pt", k8, 1), ("pt", k8, 2)]); w.update_props()
check(P.summary.text() == "2 points" and P.widgets["x"].text() == "" and P.widgets["x"].placeholderText() == MIXED,
      "two points, different X: <mixed>")
n_undo = len(w.undo_stack)
P.widgets["x"].setText("205"); P.widgets["x"].editingFinished.emit(); app.processEvents(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check([p[0] for p in dq8.mid] == [205, 205] and len(w.undo_stack) == n_undo + 1, f"X = 205 for both, one undo step: {dq8.mid}")
check(P.widgets["x"].text() == "205.000", "the panel shows the common value")
v.set_selection(["/DDR3_DQ8"], [("pt", k8, 0)]); w.update_props()
check(isinstance(P.widgets["x"], type(P.widgets["net"])) and "pad U" in P.widgets["layers"].text(),
      "a pad end: X / Y read-only, its pad and layers shown")

# mixed kinds
v.set_selection(["/DDR3_DQ8"], [("pt", k8, 1), ("seg", k8, 0)]); w.update_props()
check("different kinds" in P.summary.text() and not P.widgets, f"point + segment: no common properties ({P.summary.text()})")

# several segments of two nets, Ctrl+click adds
dq0 = next(l for l in w.lines if l.net == "/DDR3_DQ0")
v.set_selection(["/DDR3_DQ8"], [("seg", k8, 0)])
v._pick(("seg", dq0.key, 0), True); app.processEvents()
check(v.objects == {("seg", k8, 0), ("seg", dq0.key, 0)} and v.selected == {"/DDR3_DQ8", "/DDR3_DQ0"},
      "Ctrl+click adds a segment of another net")
check(P.widgets["layer"].currentText() == MIXED and P.widgets["net"].text() == MIXED, "F.Cu and none: <mixed>")
w.edit_property("layer", "In2.Cu"); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ0").seg_layers() == ["In2.Cu"] and
      next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_layers()[0] == "In2.Cu", "one value for both")
v._pick(("seg", dq0.key, 0), True); app.processEvents()
check(v.objects == {("seg", k8, 0)}, "Ctrl+click again takes it away")

# a virtual layer: its color on the outline; the Layer list has it
w.ask_text = lambda *a, **k: "draft"
w.new_virtual_layer(); app.processEvents()
w.edit_property("layer", "draft"); app.processEvents()
col = next(l.color for l in w.session.layers if l.ref == "draft")
outl = [it for it in v.line_items[v.index[k8]].items if not it.pen().isCosmetic() and it.data(0) != "via ring"]
check(any((it.pen().color().red(), it.pen().color().green(), it.pen().color().blue()) == col for it in outl),
      "a virtual layer's color on the outline")
w.layerpick.visibility_requested.emit("draft", False); app.processEvents()
outl = lambda: [it for it in v.line_items[v.index[k8]].items if not it.pen().isCosmetic() and it.data(0) != "via ring"]
check(not any((it.pen().color().red(), it.pen().color().green(), it.pen().color().blue()) == col for it in outl()),
      "the virtual layer's eye off: its outline goes")
check(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_layers()[0] == "draft", "the segment keeps its layer")
w.layerpick.visibility_requested.emit("B.Cu", False); app.processEvents()
check(not any(it.pen().color().blue() == 196 for it in outl()), "a board layer's eye off: its outlines go too")
w.layerpick.visibility_requested.emit("B.Cu", True)
w.layerpick.visibility_requested.emit("draft", True); app.processEvents()
check(any((it.pen().color().red(), it.pen().color().green(), it.pen().color().blue()) == col for it in outl()),
      "eye on: back")
w.ask_color = lambda rgb, t: (1, 2, 3)
w.color_virtual_layer("draft"); app.processEvents()
outl = [it for it in v.line_items[v.index[k8]].items if not it.pen().isCosmetic() and it.data(0) != "via ring"]
check(any(it.pen().color().red() == 1 for it in outl), "a new color redraws the outline")

# right click on a segment: picks it alone, asks for the menu; a right drag pans, no menu
asked = []
v.segment_menu.disconnect()                     # offscreen: exec() would wait; catch the request instead
v.segment_menu.connect(lambda key, seg, gp: asked.append((key, seg)))


def right(kind, x, y, dx=0):
    from PySide6.QtGui import QMouseEvent
    p = QPointF(v.mapFromScene(QPointF(x, y))) + QPointF(dx, 0)
    e = QMouseEvent(kind, p, v.viewport().mapToGlobal(p.toPoint()), Qt.RightButton,
                    Qt.RightButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
    (v.mousePressEvent if kind == QEvent.MouseButtonPress else v.mouseReleaseEvent)(e)
    app.processEvents()


dq0 = next(l for l in w.lines if l.net == "/DDR3_DQ0")
v.set_selection(["/DDR3_DQ8"], [("seg", k8, 0), ("seg", k8, 1)])
fx, fy = None, None
for t in range(10, 31):
    x, y = dq0.x0 + (dq0.x1 - dq0.x0) * t / 40, dq0.y0 + (dq0.y1 - dq0.y0) * t / 40
    v.zoom_box(x - 3, y - 3, x + 3, y + 3); app.processEvents()
    hit = v.line_at(QPointF(v.mapFromScene(QPointF(x, y))))
    if hit and v.lines[hit[0]].net == "/DDR3_DQ0":
        fx, fy = x, y
        break
check(fx is not None, "a spot on DQ0 for the right click")
right(QEvent.MouseButtonPress, fx, fy); right(QEvent.MouseButtonRelease, fx, fy)
check(asked == [(dq0.key, 0)] and v.objects == {("seg", dq0.key, 0)} and v.selected == {"/DDR3_DQ0"},
      f"right click: the segment alone picked, menu asked {asked}")
check(P.summary.text() == "1 segment", "Properties follow the right click")
asked.clear()
right(QEvent.MouseButtonPress, fx, fy); right(QEvent.MouseButtonRelease, fx, fy, dx=40)
check(asked == [], "a right drag pans: no menu")

m = w.segment_menu(dq0.key, 0)
acts = [a for a in m.actions() if a.isCheckable()]
check([a.text().split()[0] for a in acts][:5] == ["(none)", "F.Cu", "In1.Cu", "In2.Cu", "B.Cu"] and
      any("draft" in a.text() and "(virtual)" in a.text() for a in acts), "menu: (none), the Work layers, virtual marked")
check([a.text() for a in acts if a.isChecked()] == ["In2.Cu"], "the current layer is checked")
n_undo = len(w.undo_stack)
next(a for a in acts if a.text() == "B.Cu").trigger(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ0").seg_layers() == ["B.Cu"] and len(w.undo_stack) == n_undo + 1,
      "choosing B.Cu sets it, one undo step")
check(P.widgets["layer"].currentText() == "B.Cu", "Properties show B.Cu")
[a for a in w.segment_menu(dq0.key, 0).actions() if a.isCheckable()][0].trigger(); app.processEvents()
check(next(l for l in w.lines if l.net == "/DDR3_DQ0").seg_layers() == [""], "(none) takes the layer away")

# Clear layers: the points stay, the layers go; one undo step
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
pts = list(dq8.mid)
cl = next(a for a in w.segment_menu(k8, 0).actions() if a.text().startswith("Clear layers"))
check(cl.isEnabled() and "/DDR3_DQ8" in cl.text(), "the menu has Clear layers of /DDR3_DQ8")
n_undo = len(w.undo_stack)
cl.trigger(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.mid == pts and dq8.seg_layers() == [""] * (len(pts) + 1) and len(w.undo_stack) == n_undo + 1,
      "Clear layers: the points stay, no layer, one undo step")
check(dq8.point_kinds().count("via") == 0 and not next(a for a in w.segment_menu(k8, 0).actions()
                                                        if a.text().startswith("Clear layers")).isEnabled(),
      "no vias left; Clear layers now disabled")
w.undo(); app.processEvents()
check(any(next(l for l in w.lines if l.net == "/DDR3_DQ8").seg_layers()), "undo: the layers back")

# Clear net: every line of the net straight, no layers; one undo step
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.mid and any(dq8.seg_layers()), "DQ8 bent and with layers before Clear net")
m = w.segment_menu(k8, 0)
clear = next(a for a in m.actions() if a.text().startswith("Clear net"))
check(clear.isEnabled() and "/DDR3_DQ8" in clear.text(), "the menu has Clear net /DDR3_DQ8")
v.set_selection(["/DDR3_DQ8"], [("pt", k8, 2), ("seg", k8, 1)])
n_undo = len(w.undo_stack)
clear.trigger(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(dq8.mid == [] and dq8.seg_layers() == [""] and k8 not in w.session.paths, "Clear net: straight, no layers, nothing kept")
check(len(w.undo_stack) == n_undo + 1 and v.objects == set(), "one undo step; picked objects gone with the points")
check(dq8.point_kinds() == ["pad", "pad"], "no vias left")
check(not next(a for a in w.segment_menu(k8, 0).actions() if a.text().startswith("Clear net")).isEnabled(),
      "a plain net: Clear net disabled")
w.undo(); app.processEvents()
dq8 = next(l for l in w.lines if l.net == "/DDR3_DQ8")
check(len(dq8.mid) == 2 and dq8.seg_layers()[0] == "draft", "undo brings the points and layers back")

# a click on a KiCad pad: its pin and net in Properties
b8 = next(p for p in w.board.footprints["U6"].pads if p.number == "B8")
v.zoom_box(b8.x - 2, b8.y - 2, b8.x + 2, b8.y + 2); app.processEvents()
v.set_selection([], [])
off = (b8.x + b8.sx * 0.3, b8.y)                 # inside the ball, off its center (lines end at the center)
if v.line_at(QPointF(v.mapFromScene(QPointF(*off)))) is not None or v.handle_at(QPointF(v.mapFromScene(QPointF(*off)))):
    off = (b8.x, b8.y + b8.sy * 0.3)
mouse(QEvent.MouseButtonPress, *off); mouse(QEvent.MouseButtonRelease, *off)
check(v.picked_pad == "U6.B8" and P.summary.text() == "Pad U6.B8", f"a click on a pad picks it ({v.picked_pad!r})")
check(P.widgets["pin"].text() == "DQ14" and P.widgets["net"].text() == b8.net and "U6" in P.widgets["part"].text(),
      f"pin name and net: {P.widgets['pin'].text()} / {P.widgets['net'].text()}")
check(v._pad_mark is not None, "the pad is outlined")
w.refresh(); app.processEvents()
check(v.picked_pad == "U6.B8" and v._pad_mark is not None, "kept through a redraw")
v._pick(("seg", k8, 0), False); app.processEvents()
check(not v.picked_pad and v._pad_mark is None and P.summary.text() == "1 segment", "picking a segment drops the pad")

# Esc clears; saved
v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)); app.processEvents()
check(not v.objects and not v.selected and P.summary.text() == "Nothing selected", "Esc clears")
# many fields: the panel scrolls, its height stays
P.show_fields("Nothing selected"); app.processEvents()
h0 = P.height()
nets = sorted({l.net for l in w.lines})[:12]
v.set_selection(nets, []); w.update_props(); app.processEvents(); app.processEvents()
check(P.height() == h0 and P.scroll.verticalScrollBar().maximum() > 0,
      f"many fields: the panel keeps its height ({h0} -> {P.height()}), and scrolls")

w.close(); app.processEvents()
s3 = Session.load(Session.path_for(tmp))
check(s3.paths[k8][2][0] == "draft" and len(s3.paths[k8][2]) == 3, f"layers in session.toml: {s3.paths[k8][2]}")
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
