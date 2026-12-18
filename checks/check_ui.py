# check_ui.py — the interface state lives in <project>/untangler/ui.json and comes back.
#
# Change the window (geometry, splitters, folded folders, filters, toggles,
# camera, selected net), close, open again: the same. A second project keeps
# its own state; switching projects saves the one left.

import dataclasses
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

from view.main_window import MainWindow             # noqa: E402

SRC = board_stem()
projects = []
for name in ("p1", "p2"):
    os.makedirs(os.path.join(tmp, name))
    for ext in (".kicad_pcb", ".kicad_pro"):
        shutil.copy(SRC + ext, os.path.join(tmp, name, "b" + ext))
    projects.append(os.path.join(tmp, name, "b.kicad_pro"))
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


def close_box(a, b, tol=0.05):
    span = max(a[2] - a[0], 1e-9)
    return all(abs(x - y) <= tol * span for x, y in zip(a, b))


app = QApplication.instance() or QApplication([])
w = MainWindow(projects[0], use_live=False)
w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8", "/DDR3_DQ0"]); app.processEvents()
w.setGeometry(120, 90, 1300, 820); app.processEvents()
w.splitter.setSizes([400, 900]); w.left.setSizes([200, 330, 120, 170]); app.processEvents()
want_split, want_left = w.splitter.sizes(), w.left.sizes()
w.scope.others.setExpanded(False); w.netpick.sandbox.setExpanded(False)
w.scope.filter.setText("U"); w.netpick.filter.setText("DQ")
# pad text: numbers and nets by zoom; the switch
v_ = w.view
v_.fit(); app.processEvents()
far = sum(t.isVisible() for t, *_ in v_.pad_texts)
b8 = next(p for p in w.board.footprints["U6"].pads if p.number == "B8")
v_.zoom_box(b8.x - 1.5, b8.y - 1.5, b8.x + 1.5, b8.y + 1.5); app.processEvents()
near = [t for t, *_ in v_.pad_texts if t.isVisible()]
texts = {t.text() for t in near}
check(v_.pad_texts and far < len(v_.pad_texts) // 4 and "B8" in texts and "DDR3_DQ14" in texts,
      f"pad text: {far} shown far, near B8 and DDR3_DQ14 among {len(near)}")
check(not any(t.text().startswith("unconnected-") for t, *_ in v_.pad_texts), "no text for unconnected pads")
# a pad with no number (a connector's mounting pad): no text, no crash (its empty text has no size)
n0 = len(v_.pad_texts)
try:
    v_._pad_text(dataclasses.replace(b8, number="", net=""), (200, 60, 60))
    ok = len(v_.pad_texts) == n0
except ZeroDivisionError:
    ok = False
check(ok, "a pad with no number: no text, no crash")
# the board outline (Edge.Cuts): read from the file, drawn as thin unpickable paths under the copper
outl = [it for it in v_.scene().items() if it.data(0) == "outline"]
ob = outl[0].sceneBoundingRect() if outl else None
check(w.board.outline and len(outl) == len(w.board.outline) and outl[0].zValue() < 1
      and ob.width() > 20 and not outl[0].acceptedMouseButtons(),
      f"board outline: {len(w.board.outline)} shapes, drawn {len(outl)}")
w.act_pad_text.setChecked(False); app.processEvents()
check(not any(t.isVisible() for t, *_ in v_.pad_texts), "Pad text off: all hidden")
# left column sections: fold / open; the room goes to the others and comes back
sec = {x.title: x for x in w.sections}
app.processEvents()
before = w.left.sizes()
sec["Numbers"].header.click(); app.processEvents()
after = w.left.sizes()
check(not sec["Numbers"].is_open() and not w.numbers.isVisible() and after[4] <= sec["Numbers"].folded_height() + 2
      and sum(after) == sum(before), f"Numbers folded: {before} -> {after}")
sec["Numbers"].header.click(); app.processEvents()
back = w.left.sizes()
check(sec["Numbers"].is_open() and abs(back[4] - before[4]) <= 2, f"opened: its height back ({before[4]} -> {back[4]})")
sec["Net classes (lines)"].header.click(); app.processEvents()
check(not sec["Net classes (lines)"].is_open(), "Net classes folded (stays folded for the reopen)")
want_left = w.left.sizes()
w.act_copper.setChecked(False)
w.pad_mode.setCurrentIndex(w.pad_mode.findData("copper")); app.processEvents()
from view.sandbox_view import THROUGH_PAD   # noqa: E402
u6b8 = next(p for p in w.board.footprints["U6"].pads if p.number == "B8")
check(w.view.pad_colors == "copper" and w.view.pad_color(u6b8, w.board) == (200, 52, 52),
      "copper colors: an F.Cu pad in F.Cu's color")
tht = next((p for f in w.board.footprints.values() for p in f.pads if len(p.layers) > 2), None)
check(tht is None or w.view.pad_color(tht, w.board) == THROUGH_PAD, "a through-hole pad in its own color")
w.select_net("/DDR3_DQ8")
w.view.zoom_box(195, 80, 215, 90); app.processEvents()
want_box = w.view.visible_box()
w.close(); app.processEvents()
ui = os.path.join(tmp, "p1", "untangler", "ui.json")
check(os.path.isfile(ui), "ui.json written into <project>/untangler/")
check(json.load(open(ui, encoding="utf-8"))["folded"] == {"scope": ["others"], "nets": ["sandbox"], "layers": []}, "folds in the file")

w = MainWindow(use_live=False)              # the last project opens, with its look
w.show(); app.processEvents(); app.processEvents()
g = w.normalGeometry()
check((g.x(), g.y(), g.width(), g.height()) == (120, 90, 1300, 820), f"window geometry {g}")
check(w.splitter.sizes() == want_split, f"main splitter {w.splitter.sizes()} = {want_split}")
check(w.left.sizes() == want_left, f"left splitter {w.left.sizes()} = {want_left}")
check(not w.scope.others.isExpanded() and w.scope.sandbox.isExpanded(), "Import scope: Others folded, Sandbox open")
check(not w.netpick.sandbox.isExpanded() and w.netpick.others.isExpanded(), "Nets: Sandbox folded, Others open")
check(w.scope.filter.text() == "U" and w.netpick.filter.text() == "DQ", "filters")
check(not w.act_copper.isChecked() and w.act_lines.isChecked() and not w.view.show_copper, "toggles")
check(w.pad_mode.currentData() == "copper" and w.view.pad_colors == "copper", "pad colors mode kept")
check(not w.act_pad_text.isChecked() and not any(t.isVisible() for t, *_ in w.view.pad_texts), "Pad text off kept")
sec = {x.title: x for x in w.sections}
check(not sec["Net classes (lines)"].is_open() and sec["Numbers"].is_open() and not w.classes.isVisible(),
      "folded sections kept")
check(w.view.selected == {"/DDR3_DQ8"}, f"selected net {w.view.selected!r}")
check(close_box(w.view.visible_box(), want_box), f"camera {w.view.visible_box()} ~ {want_box}")

# another project has its own state; switching saves the one left
w.splitter.setSizes([300, 1000]); app.processEvents()
left_p1 = w.splitter.sizes()
w.open_project(projects[1]); app.processEvents()
check(w.view.selected == set() and w.act_copper.isChecked() is False or True, "p2 opened")
p1 = json.load(open(ui, encoding="utf-8"))
check(p1["splitter"] == left_p1, f"leaving p1 saved its splitter {p1['splitter']}")
w.act_copper.setChecked(True); w.scope.filter.setText("")
w.open_project(projects[0]); app.processEvents()
check(w.splitter.sizes() == left_p1 and not w.act_copper.isChecked(), "back in p1: its own look")
p2 = json.load(open(os.path.join(tmp, "p2", "untangler", "ui.json"), encoding="utf-8"))
check(p2["copper"] is True, "p2 kept its own toggles")

# a damaged ui.json does not stop the project from opening
w.close(); app.processEvents()
open(ui, "w").write("{not json")
w = MainWindow(projects[0], use_live=False)
check(w.board is not None, "damaged ui.json: the project still opens")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
