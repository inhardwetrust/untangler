# check_corners.py — rounded corners (model/corners.py): off by default; a point rounded with the
# Project's radius (menu / Properties / control), an arc tangent to both pieces, a meander's lead
# included; the length counts it; limited by the room; not on a via; undo; kept in session.toml;
# a point count change without corners drops them; Round meander joints; routes gives the arc.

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
os.environ.pop("UNTANGLER_CONTROL", None)

from PySide6.QtWidgets import QApplication          # noqa: E402

from model.corners import fillet                    # noqa: E402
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


# ---- the arc itself ----
pts, r, st = fillet((0, 0), (10, 0), (10, 10), 1.0, 5, 5)
check(abs(r - 1) < 1e-9 and not st and pts[0] == (9.0, 0.0) and abs(pts[-1][0] - 10) < 1e-9
      and abs(pts[-1][1] - 1) < 1e-9 and all(abs(math.hypot(x - 9, y - 1) - 1) < 1e-9 for x, y in pts),
      "fillet: 90 degrees, tangent points at r, every point on the circle")
pts, r, st = fillet((0, 0), (10, 0), (10, 10), 1.0, 0.5, 5)
check(abs(r - 0.5) < 1e-9 and "limited" in st, f"fillet: no room for r 1, lowered to {r:.3f}")
check(fillet((0, 0), (10, 0), (20, 0), 1.0, 5, 5)[0] is None, "fillet: straight on, nothing to round")

# ---- in the window ----
app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8"]); app.processEvents()
c = ControlServer(w)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
w.act_claude.setChecked(True)


def ask(command, **args):
    r = c.answer(json.dumps({"token": tok, "command": command, "args": args}).encode())
    app.processEvents()
    return r


l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
a, b, key = l.a, l.b, l.key
(ax, ay), (bx, by) = l.points()[0], l.points()[-1]
P1, P2 = (ax + 10.0, ay), (ax + 10.0, ay + 5.0)        # a -> P1 along x, a 90 degree turn at P1, then on to b
TUNE = [0.8, 0.4, 100.0]                                # a meander on a -> P1: its lead 0.4 - its corner 0.2 at P1
r = ask("set_route", a=a, b=b, points=[P1, P2], layers=["F.Cu"] * 3, tunes=[TUNE, None, None])
check(r["ok"] and all("corner" not in p for p in r["result"]["points"]), "a new route: every corner square")
len0 = ask("net", name="/DDR3_DQ8")["result"]["length"]

r = ask("edit", objects=[["pt", key, 1]], corner=True)
p1 = r["result"][0]["points"][1] if r["ok"] else {}
cr = w.session.corner_radius
check(r["ok"] and p1.get("corner", {}).get("radius") == cr and abs(p1["corner"]["applied"] - cr) < 1e-3,
      f"corner=true: the Project's radius {cr}, applied ({p1.get('corner')})")
arc = p1["corner"]["arc"]
check(abs(math.hypot(arc[1][0] - P1[0], arc[1][1] - P1[1]) - cr * (math.sqrt(2) - 1)) < 1e-3
      and abs(arc[0][1] - ay) < 1e-6 and abs(arc[2][0] - P1[0]) < 1e-6,
      "the arc: tangent to the meander's lead and to the next segment, its middle r(sqrt 2 - 1) off P1")
len1 = ask("net", name="/DDR3_DQ8")["result"]["length"]
check(abs((len0 - len1) - cr * (2 - math.pi / 2)) < 2e-3, f"the length counts the arc: {len0} -> {len1}")
seg = ask("routes", key=key, drawn=True)["result"][0]["segments"]
check(len(seg[0]["drawn"]) > 3 and seg[1]["drawn"][0] == arc[1], "routes drawn: the segments meet at the arc's middle")
w.view.set_selection(["/DDR3_DQ8"], [("pt", key, 1)]); app.processEvents()
check(w.corner_text(w.lines[w.view.index[key]], 1).startswith("rounded"), "Properties: rounded")
m = w.point_menu(key, 1)
check(any(a_.text() == "Rounded" and a_.isChecked() for a_ in m.actions()), "point menu: Rounded checked")

n = len(w.undo_stack)
check(ask("undo")["ok"] and len(w.undo_stack) == n - 1 and not w.lines[w.view.index[key]].pt_corners()[1],
      "undo: square again")
ask("redo")

r = ask("edit", objects=[["pt", key, 2]], corner=5)
p2 = r["result"][0]["points"][2]["corner"]
check(r["ok"] and p2["radius"] == 5 and 0 < p2["applied"] < 5 and "limited" in p2["status"],
      f"r 5 at P2: lowered to the room ({p2['applied']}, {p2['status']})")
r = ask("edit", objects=[["pt", key, 0]], corner=True)
check(r["ok"] and "corner" not in r["result"][0]["points"][0], "a pad takes no corner")

# a via at P1: the corner is kept, not drawn
r = ask("edit", objects=[["seg", key, 1]], layer="B.Cu")
p1 = r["result"][0]["points"][1]
check(p1["kind"] == "via" and p1["corner"]["arc"] is None and "via" in p1["corner"]["status"]
      and p1["corner"]["radius"] == cr, "a via: the radius kept, no arc")
ask("edit", objects=[["seg", key, 1]], layer="F.Cu")

# kept in session.toml
s2 = Session.load(w.session.path)
check(s2.path_corners(a, b)[1:3] == [cr, 5.0] and "corners = " in open(w.session.path, encoding="utf-8").read(),
      "saved: corners in session.toml, read back")

# another point count without corners: they go; set_route with corners: taken (pads ignored)
w.change_paths([(a, b, [P1], ["F.Cu"] * 2)])
check(not any(w.lines[w.view.index[key]].pt_corners()), "a point count change without corners: square again")
r = ask("set_route", a=a, b=b, points=[P1, P2], tunes=[TUNE, None, None], corners=[1, 0.15, 0, 1])
check(r["ok"] and w.session.path_corners(a, b) == [0.0, 0.15, 0.0, 0.0], "set_route corners: taken, the pads not")
check(not ask("set_route", a=a, b=b, points=[P1, P2], corners=[0, 0.1])["ok"], "set_route corners: a wrong count refused")

# Round meander joints, with the Project's radius
ask("set_route", a=a, b=b, points=[P1, P2], tunes=[TUNE, None, None], corners=[0, 0, 0, 0])
check(ask("pref", name="corner_radius", value=0.3)["result"]["corner_radius"] == 0.3, "pref corner_radius")
r = ask("round_meander_joints")
check(r["ok"] and r["result"] == [[key, 1]] and w.session.path_corners(a, b)[1] == 0.3,
      f"round_meander_joints: P1 (after the meander), r 0.3 ({r.get('result')})")
r = ask("round_meander_joints")
check(r["ok"] and r["result"] == [], "again: nothing more to round")

c.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
