# check_branches.py — branch points (J): a line that runs from a pad back along another line of its net
# (a termination tail off a trunk) made that line's branch: the shared part is the trunk's only (drawn,
# picked and counted once), the trunk's edits carry the branch along (J moved, a point added before J),
# the branch's own edits leave the shared part alone, J gone: the branch goes (the route stays); the J
# mark, no handles on the shared part, J's twin in a drag; undo, session.toml, the control channel.

import json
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

from PySide6.QtWidgets import QApplication          # noqa: E402

from model.connections import crossing_pairs        # noqa: E402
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


app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6", "RN4"]); w.add_nets(["/DDR3_A1"]); app.processEvents()
line = lambda key: next(l for l in w.lines if l.key == key)
TR, BR = "U1.K2|U6.P7", "RN4.6|U6.P7"
J = (210.0, 78.0)
w.change_paths([("U1.K2", "U6.P7", [(200.0, 80.0), J, (213.0, 77.5)], ["F.Cu"] * 4),
                ("U6.P7", "RN4.6", [(213.0, 77.5), J, (209.0, 72.0), (212.0, 68.0)], ["F.Cu"] * 3 + ["B.Cu"] * 2)])
app.processEvents()
crossings_before = len(crossing_pairs(w.lines))

# made from the overlap
done = w.branch_overlaps(); app.processEvents()
check(done == [(BR, TR, J)], f"branch_overlaps: the tail off the trunk at J ({done})")
b, t = line(BR), line(TR)
check(b.branch == (TR, 2, "a") and b.derived_points() == {1, 2} and b.derived_segments() == {0, 1},
      f"the tail's part along the trunk marked: {b.branch}")
check(t.junctions == [(2, BR)], f"the trunk knows its J: {t.junctions}")
w.view.set_selection(["/DDR3_A1"], []); app.processEvents()
hk = w.view.index[BR]
check(not [i for _, k, i in w.view.handles if k == hk and i in (1, 2)] and
      [i for _, k, i in w.view.handles if k == hk and i == 3], "no handles on the shared part, the own points have")
check(any(it.data(0) == "junction" for it in w.view.line_items[w.view.index[TR]].items), "a J mark on the trunk")
check(len(crossing_pairs(w.lines)) <= crossings_before, "the shared part's crossings counted once")
tw = w.view._twins_of([(w.view.index[TR], 2)])
check((hk, 2) in [(k, i) for k, i, _ in tw], f"dragging J on the trunk drags the tail's J: {tw}")

# the trunk's edits carry the branch
w.change_paths([("U1.K2", "U6.P7", [(200.0, 80.0), J, (212.5, 77.0)], ["F.Cu"] * 4)]); app.processEvents()
check(line(BR).points()[1] == (212.5, 77.0), "a trunk point before J moved: the tail's too")
w.change_paths([("U1.K2", "U6.P7", [(200.0, 80.0), (210.0, 78.4), (212.5, 77.0)], ["F.Cu"] * 4)]); app.processEvents()
check(w.session.branches[BR] == (TR, (210.0, 78.4)) and line(BR).points()[2] == (210.0, 78.4) and
      line(BR).points()[3] == (209.0, 72.0), "J moved on the trunk: the branch follows, its own part stays")
J = (210.0, 78.4)
w.change_paths([("U1.K2", "U6.P7", [(200.0, 80.0), J, (211.5, 77.5), (212.5, 77.0)], ["F.Cu"] * 5)]); app.processEvents()
b = line(BR)
check(b.points()[1:4] == [(212.5, 77.0), (211.5, 77.5), J] and b.branch[1] == 3, "a point added before J: the tail has it")
# the branch's own edit: its part along the trunk stays the trunk's
w.change_paths([("U6.P7", "RN4.6", [(0.0, 0.0), J, (208.0, 72.0), (212.0, 68.0)], ["B.Cu"] * 5)]); app.processEvents()
b = line(BR)
check(b.points()[1:3] == [(212.5, 77.0), (211.5, 77.5)] and b.points()[4] == (208.0, 72.0) and
      b.seg_layers()[:3] == ["F.Cu"] * 3, f"the tail's own edit: the shared part stays the trunk's ({b.points()[1:5]})")
check(b.seg_layers()[3:] == ["B.Cu"] * 3, "its own segments take the edit")

# undo / redo
w.undo(); app.processEvents()
check(line(BR).points()[4] == (209.0, 72.0), "undo")
w.redo(); app.processEvents()

# session.toml
w.session.save()
txt = open(w.session.path, encoding="utf-8").read()
check("[[branches]]" in txt and 'trunk = "U1.K2|U6.P7"' in txt, "session.toml: [[branches]]")
s2 = Session.load(w.session.path)
check(s2.branches == w.session.branches and s2.paths[BR] == w.session.paths[BR], "read back")

# J gone from the trunk: the branch goes, the route stays
before = list(line(BR).points())
w.change_paths([("U1.K2", "U6.P7", [(200.0, 80.0)], ["F.Cu"] * 2)]); app.processEvents()
check(BR not in w.session.branches and line(BR).points() == before and not line(BR).branch,
      "J gone: unbranched, the tail keeps its route")
check("branch dropped" in w.statusBar().currentMessage(), "and it says so")
w.undo(); app.processEvents()
check(BR in w.session.branches, "undo: the branch is back")

# control channel
cs = ControlServer(w); w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: cs.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
r = ask("routes", key=BR)["result"][0]
check(r["branch"]["trunk"] == TR and r["branch"]["at"] == list(J) and r["branch"]["shared_pad"] == "U6.P7",
      f"routes: branch {r['branch']}")
r = ask("routes", key=TR)["result"][0]
check(r["junctions"] == [{"point": 2, "branch": BR}], "routes: the trunk's junctions")
r = ask("unbranch", line=BR)
check(r["ok"] and BR not in w.session.branches, "control unbranch")
r = ask("branch", line=BR, trunk=TR, x=J[0], y=J[1])
check(r["ok"] and r["result"]["branch"]["trunk"] == TR, "control branch")
r = ask("branch", line=BR, trunk=TR, x=1.0, y=2.0)
check(not r["ok"] and "point of the trunk" in r["error"], "control branch: J not on the trunk refused")
pts = [p["xy"] for p in ask("routes", key=BR)["result"][0]["points"]][1:-1]
r = ask("set_route", a="U6.P7", b="RN4.6", points=[[1, 1], [2, 2], J, [207.0, 72.0], [212.0, 68.0]])
b = line(BR)
check(r["ok"] and b.points()[1:3] == [(212.5, 77.0), (211.5, 77.5)] and b.points()[4] == (207.0, 72.0),
      "set_route on a branch: only its own part taken")
cs.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
