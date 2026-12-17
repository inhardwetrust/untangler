# check_tune_box.py — the meander's area (Shape.box): the drawn copper (points +- half a track, a
# pair's both lines) fills it exactly along and across, single and pair, square and round; known
# while suppressed / in pair mode; None when it does not fit; Properties and the control channel;
# the first open uses the session's widths (measured = drawn, as after a refresh).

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

from PySide6.QtWidgets import QApplication          # noqa: E402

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
P, N = "/DDR3_DQS0_P", "/DDR3_DQS0_N"
w.add_to_sandbox(["U1", "U6"]); w.add_nets([P, N]); app.processEvents()
w.session.add_diff_pair(P, N, "DQS0", 0.1); w._pairs_changed(); app.processEvents()
v = w.view
line = lambda net: next(l for l in w.lines if l.net == net)
lp, ln = line(P), line(N)
tw = w.session.track_width
cd = 0.1 + tw
w.change_paths([(lp.a, lp.b, [(195, 95), (205, 95)], ["F.Cu"] * 3),
                (ln.a, ln.b, [(195, 95 + cd), (205, 95 + cd)], ["F.Cu"] * 3)]); app.processEvents()
kp, kn = line(P).key, line(N).key


def extents(sh, polylines, half):
    """The copper in the box's frame +- half a track: (along min, along max of the legs, i.e. the
    points off the straight centre run; across min, max of all), and the box's size (along, across)."""
    (x0, y0), (x1, y1), _, (x3, y3) = sh.box["corners"]
    L, H = math.hypot(x1 - x0, y1 - y0), math.hypot(x3 - x0, y3 - y0)
    ux, uy, vx, vy = (x1 - x0) / L, (y1 - y0) / L, (x3 - x0) / H, (y3 - y0) / H
    uv = [((x - x0) * ux + (y - y0) * uy, (x - x0) * vx + (y - y0) * vy) for pts in polylines for x, y in pts]
    runs = {round(v_, 4) for pts in polylines for v_ in [(pts[0][0] - x0) * vx + (pts[0][1] - y0) * vy]}
    legs = [u for u, v_ in uv if all(abs(v_ - r) > 1e-4 for r in runs)]
    return (min(legs) - half, max(legs) + half, min(v_ for _, v_ in uv) - half, max(v_ for _, v_ in uv) + half,
            L, H)


# single, square then round
for corner in (0.0, 100.0):
    v.set_selection([P], [("seg", kp, 1)])
    w.edit_property("tune", "on"); w.edit_property("tune_amp", 1.2); w.edit_property("tune_spacing", 0.6)
    w.edit_property("tune_corner", corner); app.processEvents()
    sh = w.shapes[(kp, 1)]
    u0, u1, vmin, vmax, L, H = extents(sh, [sh.pts], tw / 2)
    check(abs(vmin) < 1e-3 and abs(vmax - H) < 1e-3 and abs(H - (1.2 + tw)) < 1e-3,
          f"single corner {corner:.0f}: across {H:.4f} = amplitude + width, the copper fills it ({vmin:.4f}..{vmax:.4f})")
    check(abs(u0) < 1e-3 and abs(u1 - L) < 1e-3, f"single corner {corner:.0f}: along {L:.4f}, the copper fills it ({u0:.4f}..{u1:.4f})")
w.edit_property("tune_off", "off"); app.processEvents()
check(w.shapes[(kp, 1)].box is not None, "suppressed: the area still known")
w.edit_property("tune", ""); app.processEvents()

# pair
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)])
w.edit_property("tune", "pair"); w.edit_property("tune_amp", 1.5); w.edit_property("tune_spacing", 0.7)
app.processEvents()
sp, sn = w.shapes[(kp, 1)], w.shapes[(kn, 1)]
check(sp.box is sn.box and sp.box is not None, "pair: one area for both halves")
u0, u1, vmin, vmax, L, H = extents(sp, [sp.pts, sn.pts], tw / 2)
check(abs(u0) < 1e-3 and abs(u1 - L) < 1e-3, f"pair: along {L:.4f}, both lines fill it ({u0:.4f}..{u1:.4f})")
check(abs(vmin) < 1e-3 and abs(vmax - H) < 1e-3 and abs(H - (1.5 + cd + tw)) < 0.005,   # round turns: chords, a hair under the arc
      f"pair: across {H:.4f} = amplitude + centre distance + width, both lines fill it")
w.edit_property("tune_treat", "on"); app.processEvents()
check(w.shapes[(kp, 1)].box == sp.box, "pair mode: the area still known")
w.edit_property("tune_treat", ""); app.processEvents()

# Properties
w.update_props(); app.processEvents()
names = [f.name for f in w._tune_fields([("seg", line(P), 1), ("seg", line(N), 1)])]
check("tune_box" in names and "tune_bounds" in names, "Properties: Meander area, Area bounds")

# does not fit
w.edit_property("tune_spacing", 20.0); app.processEvents()
check(w.shapes[(kp, 1)].box is None, "does not fit: no area")
w.edit_property("tune_spacing", 0.7); app.processEvents()

# control channel
c = ControlServer(w)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
r = c.answer(json.dumps({"token": tok, "command": "routes", "args": {"key": kp}}).encode())
b = r["result"][0]["segments"][1]["tune"]["box"]
check(b and len(b["corners"]) == 4 and len(b["bounds"]) == 4 and b["across"] == sp.box["across"], f"control: box {b}")
c.close()

# the first open measures the meanders with the session's widths (not the defaults): equal to a refresh
w.session.track_width = 0.15; w.session.save(); w.close(); app.processEvents()
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False); w.show(); app.processEvents()
first = {k: (round(sh.added, 6), sh.box) for k, sh in w.shapes.items()}
w.refresh(); app.processEvents()
again = {k: (round(sh.added, 6), sh.box) for k, sh in w.shapes.items()}
check(first and first == again, f"first open = refresh (track width 0.15): {sorted(first.values())[:1]}")
check(w.shapes is w.view.shapes, "one set of shapes: measured = drawn")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
