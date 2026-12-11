# check_window.py — the window on a copy of a board file, offscreen.
#
# Sandbox add / hide / remove through the tree's signals, the session file
# round trip, lines and crossings (against a direct computation), hover,
# netclass hiding, the control channel's answers, a screenshot.
# usage: check_window.py [board.kicad_pcb] [--keep out_dir]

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

from PySide6.QtCore import QPointF                     # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

from model.connections import connection_lines, crossing_pairs   # noqa: E402
from view.control import ControlServer                  # noqa: E402
from view.main_window import MainWindow                 # noqa: E402

DEFAULT = board_path()
argv = sys.argv[1:]
keep = None
if "--keep" in argv:
    i = argv.index("--keep"); keep = argv[i + 1]; del argv[i:i + 2]
src = argv[0] if argv else DEFAULT
stem = os.path.splitext(os.path.basename(src))[0]
for ext in (".kicad_pcb", ".kicad_pro"):
    shutil.copy(os.path.splitext(src)[0] + ext, os.path.join(tmp, stem + ext))
project = os.path.join(tmp, stem + ".kicad_pro")
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


app = QApplication.instance() or QApplication([])
w = MainWindow(project, use_live=False)
w.resize(1400, 900); w.show(); app.processEvents()
check(w.board is not None and len(w.board.footprints) > 0, "board read")
check(w.settings.get("recent_projects", [None])[0] == project, "project in the recent list")
w3 = MainWindow(use_live=False)
check(w3.project == project, "no argument: the last project opens")
w3.close()
check(w.open_project(os.path.join(tmp, "nothing.kicad_pro")) != "" and w.project == project,
      "a missing project is refused, the open one kept")
check(w.session.sandbox == [], "empty session at first")
top_items = len(w.scope.keys("others"))
check(top_items == len(w.board.footprints), f"Others has every footprint ({top_items})")

w.scope.add_requested.emit(["U1", "U6"], ""); app.processEvents()
check(w.session.refs() == ["U1", "U6"], "U1, U6 in the sandbox")
check(w.scope.keys("sandbox") == ["U1", "U6"] and len(w.scope.keys("others")) == top_items - 2,
      "moved from Others into Sandbox")
ses_path = os.path.join(tmp, "untangler", "session.toml")
check(os.path.isfile(ses_path), "session file written into <project>/untangler/")
check(w.source == "file", "source: file")
check(w.lines == [], "no nets in the Nets sandbox: no lines")

# Nets: add all DDR3 nets (several at once), as a filter + select-all would
ddr_nets = [n for n in w.netpick.keys("others") if n.startswith("/DDR3_")]
w.netpick.add_requested.emit(ddr_nets, ""); app.processEvents()
check(w.netpick.keys("sandbox") == ddr_nets and not any(n.startswith("/DDR3_") for n in w.netpick.keys("others")),
      f"{len(ddr_nets)} DDR3 nets moved into the Nets sandbox")
direct = connection_lines(w.board, ["U1", "U6"], set(ddr_nets))
check(len(w.lines) == len(direct) and all(l.net in ddr_nets for l in w.lines), f"lines {len(w.lines)} = direct {len(direct)}")
check(w.table["total"] == len(crossing_pairs(direct)), f"crossings {w.table['total']}")
dq = [l for l in w.lines if l.net == "/DDR3_DQ8"]
check(len(dq) == 1 and {dq[0].a, dq[0].b} == {"U1.E2", "U6.D7"}, f"DQ8 line U1.E2 - U6.D7: {dq}")
w.netpick.visibility_requested.emit("/DDR3_DQ8", False); app.processEvents()
check(not any(l.net == "/DDR3_DQ8" for l in w.lines) and w.session.nets[ddr_nets.index("/DDR3_DQ8")].visible is False,
      "net eye: DQ8 hidden")
w.netpick.visibility_requested.emit("/DDR3_DQ8", True); app.processEvents()
w.netpick.remove_requested.emit(["/DDR3_A0", "/DDR3_A1"]); app.processEvents()
check(not any(l.net in ("/DDR3_A0", "/DDR3_A1") for l in w.lines) and "/DDR3_A0" in w.netpick.keys("others"),
      "two nets back to Others")
w.netpick.add_requested.emit(["/DDR3_A0", "/DDR3_A1"], ""); app.processEvents()
# folding survives a refill
w.scope.others.setExpanded(False); w.netpick.others.setExpanded(False); app.processEvents()
w.refresh(); app.processEvents()
check(not w.scope.others.isExpanded() and not w.netpick.others.isExpanded() and w.scope.sandbox.isExpanded(),
      "folded Others stay folded after a refill")
# dim: a net with no pad on the sandbox parts
gnd_in = any(p.net == "GND" for p in w.board.footprints["U6"].pads)
check(gnd_in, "GND has pads on U6 (sanity)")

# hide the Default netclass lines (none of DDR3 is Default, so nothing changes)
for i in range(w.classes.count()):
    it = w.classes.item(i)
    if it.data(0x0100) == "DDR_addr":
        it.setCheckState(it.checkState().__class__.Unchecked)
app.processEvents()
check("DDR_addr" in w.session.hidden_classes and all(l.netclass != "DDR_addr" for l in w.lines),
      f"DDR_addr lines hidden ({len(w.lines)} left)")
ddr = len(w.lines)

# eye: hide U1 -> no line reaches U1
w.scope.visibility_requested.emit("U1", False); app.processEvents()
check(not any("U1." in l.a or "U1." in l.b for l in w.lines), "U1 hidden: no line to U1")
check(w.session.sandbox[0].visible is False, "eye state in the session")
w.scope.visibility_requested.emit("U1", True); app.processEvents()
check(len(w.lines) == ddr, "U1 shown again")

# session round trip: a new window reads the same session
w2 = MainWindow(project, use_live=False)
check(w2.session.refs() == ["U1", "U6"] and w2.session.hidden_classes == w.session.hidden_classes
      and [n.ref for n in w2.session.nets] == [n.ref for n in w.session.nets],
      "session read back by a new window")
w2.close()

# hover on U6.B8
w.view.zoom_box(211, 85, 215, 88); app.processEvents()
msgs = []
w.view.hovered.connect(msgs.append)
w.view.hover_at(QPointF(212.75, 86.3))
check(msgs and msgs[-1].startswith("U6.B8") and "/DDR3_DQ14" in msgs[-1], f"hover: {msgs[-1:] }")

# control channel (answers in process)
w.control = ControlServer(w)
c = w.control
ans = lambda cmd, **a: c.answer(json.dumps({"token": c.token, "command": cmd, "args": a}).encode())
st = ans("status")
check(st["ok"] and st["result"]["sandbox"][0]["ref"] == "U1" and st["result"]["lines"] == len(w.lines), "control status")
check(not ans("status", **{})["ok"] is False, "status again")
check(c.answer(json.dumps({"token": "x", "command": "status"}).encode())["ok"] is False, "wrong token refused")
cr = ans("crossings", net="/DDR3_DQ8")
check(cr["ok"] and cr["result"]["total"] == sum(1 for i, j in w.pairs if "/DDR3_DQ8" in (w.lines[i].net, w.lines[j].net)),
      f"crossings of DQ8: {cr['result']['total'] if cr['ok'] else cr}")
check(ans("zoom", x0=196, y0=80, x1=214, y1=90)["ok"], "zoom")
shot = os.path.join(tmp, "shot.png")
check(ans("screenshot", path=shot)["ok"] and os.path.getsize(shot) > 10000, "screenshot")
if keep:
    os.makedirs(keep, exist_ok=True)
    w.view.fit(); app.processEvents()
    w.grab().save(os.path.join(keep, "untangler_fit.png"))
    ans("zoom", x0=193, y0=73, x1=219, y1=90); app.processEvents()
    w.grab().save(os.path.join(keep, "untangler_zoom.png"))

# remove
w.scope.remove_requested.emit(["U1"]); app.processEvents()
check(w.session.refs() == ["U6"] and not any("U1." in l.a for l in w.lines), "U1 removed, back in the list")
c.close(); w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
