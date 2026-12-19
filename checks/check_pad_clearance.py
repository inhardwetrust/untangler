# check_pad_clearance.py — KiCad pads' copper clearance: read from the file (a pad's own override, its
# footprint's, its net class's), the outline grown by it; drawn dashed only near the selection: the
# other nets' pads near a selected line on a shared layer (the larger of the two clearances) and a
# picked pad; nothing with nothing selected; control `pads` gives it.

import json
import math
import os
import re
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
os.environ.pop("UNTANGLER_CONTROL", None)

from PySide6.QtWidgets import QApplication          # noqa: E402

from kicad.pcbfile import load_pcb                  # noqa: E402
from model.board import Pad                         # noqa: E402
from view.control import ControlServer, control_path   # noqa: E402
from view.main_window import MainWindow             # noqa: E402
from view.sandbox_view import PAD_CLEAR_NEAR, pad_path   # noqa: E402

SRC = board_stem()
pj = json.load(open(SRC + ".kicad_pro", encoding="utf-8"))     # the classes' clearances set here: 0.1, DQ8's 0.12
for c_ in pj["net_settings"]["classes"]:
    c_["clearance"] = 0.12 if c_["name"] == "DDR_data1" else 0.1
pj["board"]["design_settings"]["rules"]["min_clearance"] = 0.05
with open(os.path.join(tmp, "b.kicad_pro"), "w", encoding="utf-8") as f:
    json.dump(pj, f, indent=2)
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


# ---- overrides in the copy: U6 0.25 (the footprint), its B8 0.3 (the pad) ----
text = open(SRC + ".kicad_pcb", encoding="utf-8").read()
ref = text.index('"Reference" "U6"')
fp = text.rindex("(footprint ", 0, ref)
head = text.index("\n", fp)
text = text[:head] + " (clearance 0.25)" + text[head:]
m = re.compile(r'\(pad "B8" [^\n]*').search(text, fp)
text = text[:m.end()] + " (clearance 0.3)" + text[m.end():]
with open(os.path.join(tmp, "b.kicad_pcb"), "w", encoding="utf-8") as f:
    f.write(text)

b = load_pcb(os.path.join(tmp, "b.kicad_pcb"), os.path.join(tmp, "b.kicad_pro"))
pro = json.load(open(os.path.join(tmp, "b.kicad_pro"), encoding="utf-8"))["net_settings"]["classes"]
check(all(b.netclasses[c["name"]].clearance == c.get("clearance") for c in pro),
      "net classes: the clearance from the .kicad_pro")
u6 = {p.number: p for p in b.footprints["U6"].pads}
check(b.pad_clearance(u6["B8"]) == (0.3, "pad"), f"a pad's own override: {b.pad_clearance(u6['B8'])}")
check(b.pad_clearance(u6["B7"]) == (0.25, "footprint"), f"the footprint's override: {b.pad_clearance(u6['B7'])}")
u1 = b.footprints["U1"].pads[0]
check(b.min_clearance == 0.05, "the board's minimum clearance read")
check(b.pad_clearance(u1) == (b.net_clearance(u1.net), "class") and b.net_clearance(u1.net) > 0,
      f"no override: the net's class ({b.pad_clearance(u1)})")

# ---- the outline grown ----
c = Pad("X", "1", 10, 10, 1.0, 1.0, 0, "circle", ("F.Cu",), "")
r = pad_path(c, 0.2).boundingRect()
check(abs(r.width() - 1.4) < 1e-9 and abs(r.center().x() - 10) < 1e-9, "a circle: its radius + the clearance")
q = Pad("X", "1", 0, 0, 2.0, 1.0, 90, "rect", ("F.Cu",), "")
r = pad_path(q, 0.1).boundingRect()
check(abs(r.width() - 1.2) < 1e-6 and abs(r.height() - 2.2) < 1e-6, "a rect turned 90: grown 0.1 each side")
check(not pad_path(q, 0.1).contains(pad_path(q, 0.1).boundingRect().topLeft() + type(r.topLeft())(0.01, 0.01)),
      "a rect grown: its corners round (KiCad measures from the copper)")

# ---- in the window ----
app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8"]); app.processEvents()
v = w.view
cs = ControlServer(w)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
w.act_claude.setChecked(True)


def ask(command, **args):
    r = cs.answer(json.dumps({"token": tok, "command": command, "args": args}).encode())
    app.processEvents()
    return r


def rings():
    return {(p.ref, p.number): mm for p, mm in v.pad_clearances().values()}


v.set_selection([], []); app.processEvents()
check(not rings() and not v.pad_clear_items, "nothing selected: no pad clearance drawn")

l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
key = l.key
(ax, ay), (bx, by) = l.points()[0], l.points()[-1]
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
got = v.pad_clearances()
ncl = w.board.net_clearance("/DDR3_DQ8")
check(got and all(p.net != "/DDR3_DQ8" for p, _ in got.values()), f"a selected net: {len(got)} other nets' pads")
check(all(abs(mm - max(ncl, w.board.pad_clearance(p)[0])) < 1e-9 for p, mm in got.values()),
      "each: the larger of the pad's and the line's class clearance")
far = [p for p in v.pads if id(p) not in got and p.net != "/DDR3_DQ8"
       and math.hypot(p.x - ax, p.y - ay) > 3 and math.hypot(p.x - bx, p.y - by) > 3]
check(len(far) > 100, "the far pads: none")
check(len(v.pad_clear_items) == len(got) and all(it.data(0) == "pad clearance" for it in v.pad_clear_items),
      "drawn: one dashed outline per pad")
g6 = [p for p, _ in got.values() if p.ref == "U6" and p.number == "B8"]
if g6:
    check(rings()[("U6", "B8")] == max(0.3, ncl), "U6.B8 near: its own 0.3")

# on B.Cu: the BGA pads (F.Cu only) are no neighbours
r = ask("edit", objects=[["seg", key, 0]], layer="B.Cu")
check(r["ok"], "the line onto B.Cu")
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
check(not any(p.ref in ("U1", "U6") and "B.Cu" not in p.layers for p, _ in v.pad_clearances().values()),
      "a line on B.Cu: no F.Cu-only pad shows it")
ask("undo")

# a picked pad: its own
v.set_selection([], []); v.pick_pad("U6.B8"); app.processEvents()
check(rings() == {("U6", "B8"): 0.3} and len(v.pad_clear_items) == 1, f"a picked pad: its own clearance {rings()}")
v.pick_pad("U6.B7"); app.processEvents()
check(rings() == {("U6", "B7"): 0.25}, "another: the footprint's")
v.pick_pad(""); app.processEvents()
check(not v.pad_clear_items, "picked off: gone")

# a point drag follows
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
before = set(rings())
w.change_paths([(l.a, l.b, [((ax + bx) / 2 + 3, (ay + by) / 2 + 3)], ["", ""])]); app.processEvents()
v.set_selection(["/DDR3_DQ8"], []); app.processEvents()
check(set(rings()) != before, "the line moved: other pads near it")

# control
r = ask("pads", ref="U6")
pp = {p["number"]: p for p in r["result"]}
check(r["ok"] and pp["B8"]["clearance"] == 0.3 and pp["B8"]["clearance_from"] == "pad"
      and pp["B7"]["clearance_from"] == "footprint", "control pads: clearance and where from")
check(PAD_CLEAR_NEAR > 0, "near distance set")

print(f"\n{len(fails)} FAILED" if fails else "\nall OK")
sys.exit(1 if fails else 0)
