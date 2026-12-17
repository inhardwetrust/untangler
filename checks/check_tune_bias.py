# check_tune_bias.py — a meander's bias (the wave's middle moved across, % of A/2, + to the first
# leg's side): geometry (0 as before; +-100 one-sided, the leads on the segment; uneven between),
# the added length measured on the polyline, single and pair (both lines keep the centre distance),
# the area follows it, Properties, undo, session.toml round trip, control channel.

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

from model.meander import meander_added, meander_points, meander_steps, polyline_length   # noqa: E402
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


# geometry, on the x axis: the first leg goes to +y
L, A, S = 10.0, 1.0, 0.4
ys = lambda b, c=0.0: [p[1] for p in meander_points(0, 0, L, 0, A, S, c, b)]
check(meander_points(0, 0, L, 0, A, S, 0, 0) == meander_points(0, 0, L, 0, A, S, 0), "bias 0: as before")
check(abs(max(ys(0)) - 0.5) < 1e-9 and abs(min(ys(0)) + 0.5) < 1e-9, "bias 0: +-A/2")
check(abs(max(ys(100)) - 1.0) < 1e-9 and abs(min(ys(100))) < 1e-9, "bias +100: 0 .. +A (the first leg's side)")
check(abs(max(ys(-100))) < 1e-9 and abs(min(ys(-100)) + 1.0) < 1e-9, "bias -100: -A .. 0")
check(abs(max(ys(50)) - 0.75) < 1e-9 and abs(min(ys(50)) + 0.25) < 1e-9, "bias +50: -A/4 .. +3A/4")
for b in (100, -100, 50):
    p = meander_points(0, 0, L, 0, A, S, 0, b)
    first_off = next(q[0] for q in p if abs(q[1]) > 1e-9)
    check(p[0] == (0, 0) and p[-1] == (L, 0) and abs(p[1][1]) < 1e-9 and first_off >= S - 1e-9,
          f"bias {b}: the leads stay on the segment")
    check(all(abs(q[0] - r[0]) + abs(q[1] - r[1]) > 1e-9 for q, r in zip(p, p[1:])), f"bias {b}: no point twice")
    check(abs(polyline_length(p) - L - meander_added(L, A, S, 0, b)) < 1e-9, f"bias {b}: added = the polyline's")
    pr = meander_points(0, 0, L, 0, A, S, 100, b)
    check(abs(polyline_length(pr) - L - meander_added(L, A, S, 100, b)) < 1e-9 and max(q[1] for q in pr) <= max(ys(b)) + 1e-9,
          f"bias {b}, round: added = the polyline's, inside the square one")
n = meander_steps(L, S)
check(abs(meander_added(L, A, S, 0, 100) - n * A) < 1.01 * A, f"one-sided adds about n x A ({meander_added(L, A, S, 0, 100):.3f} vs {n * A:.3f})")
check(abs(max(ys(300)) - 1.0) < 1e-9, "bias over 100: clamped")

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

# single
v.set_selection([P], [("seg", kp, 1)])
w.edit_property("tune", "on"); w.edit_property("tune_amp", 1.2); w.edit_property("tune_corner", 0.0)
app.processEvents()
sh0 = w.shapes[(kp, 1)]
names = [f.name for f in w._tune_fields([("seg", line(P), 1)])]
check("tune_bias" in names, "Properties: Bias, %")
w.edit_property("tune_bias", 100.0); app.processEvents()
sh = w.shapes[(kp, 1)]
check(line(P).seg_tunes()[1] == (1.2, 0.4, 0.0, 0.0, 100.0), f"kept on the segment: {line(P).seg_tunes()[1]}")
first = sh.pts[2][1] - 95                     # the first leg's side (y grows down: + or -)
off = [p[1] - 95 for p in sh.pts]
check(abs(first) > 1.19 and all(o * first >= -1e-9 for o in off), "single +100: all on the first leg's side, A deep")
check(abs(sh.box["across"] - (1.2 + tw)) < 1e-6, f"single +100: the area across {sh.box['across']} = A + width")
check(abs(sh.added - (polyline_length(sh.pts) - 10)) < 1e-9 and sh.added != sh0.added,
      f"single +100: added {sh.added:.3f} (bias 0: {sh0.added:.3f})")
w.edit_property("tune_bias", -100.0); app.processEvents()
check(all(o * first <= 1e-9 for o in (p[1] - 95 for p in w.shapes[(kp, 1)].pts)), "single -100: all on the other side")
w.edit_property("tune_bias", 250.0); app.processEvents()
check(line(P).seg_tunes()[1][4] == -100.0, "bias out of -100..100: refused")
w.undo(); app.processEvents()
check(line(P).seg_tunes()[1][4] == 100.0, "undo: back to +100")
w.edit_property("tune_bias", 0.0); app.processEvents()
check(line(P).seg_tunes()[1] == (1.2, 0.4, 0.0, 0.0), "bias 0: the entry as before (4 values)")
w.edit_property("tune_bias", 50.0); w.edit_property("tune_off", "off"); app.processEvents()
check(line(P).seg_tunes()[1] == (1.2, 0.4, 0.0, 1.0, 50.0), "suppressed keeps the bias")
w.edit_property("tune_off", ""); w.edit_property("tune_amp", 1.0); app.processEvents()
check(line(P).seg_tunes()[1] == (1.0, 0.4, 0.0, 0.0, 50.0), "amplitude changed: the bias kept")
w.edit_property("tune", ""); app.processEvents()

# pair
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)])
w.edit_property("tune", "pair"); w.edit_property("tune_amp", 1.5); w.edit_property("tune_spacing", 0.7)
w.edit_property("tune_corner", 0.0); app.processEvents()
link = line(P).seg_tunes()[1]
a0 = w.shapes[(kp, 1)].added
w.edit_property("tune_bias", 100.0); app.processEvents()
sp, sn = w.shapes[(kp, 1)], w.shapes[(kn, 1)]
check(w.session.pair_tunes[link][5] == 100.0 and not sp.status and not sn.status, f"pair +100: on the link, built ({sp.status!r})")
mid = 95 + cd / 2
dev = [p[1] - mid for p in sp.pts + sn.pts]
side = max(dev, key=abs)
check(all(d * math.copysign(1, side) >= -cd / 2 - 1e-6 for d in dev), "pair +100: both lines on one side of the centre line (the inner one at most half the centre distance over)")
check(abs(sp.box["across"] - (1.5 + cd + tw)) < 1e-6, f"pair +100: area across {sp.box['across']}")
dmin = min(math.hypot(x - a, y - b) for x, y in sp.pts for a, b in sn.pts)
check(dmin > cd - 1e-6, f"pair +100: the lines keep the centre distance ({dmin:.4f} >= {cd:.4f})")
check(abs(sp.added - (polyline_length(sp.pts) - 10)) < 0.2, f"pair +100: added {sp.added:.3f} on the polyline (bias 0: {a0:.3f}; even n: the same)")

# a level near the segment (bias 80..95, round, pair): no tiny legs, the lines never cross themselves


def crosses(pts):
    """The polyline crosses itself (two non-neighbouring pieces intersect)."""
    def inter(a, b, c, d):
        o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return o(a, b, c) * o(a, b, d) < -1e-15 and o(c, d, a) * o(c, d, b) < -1e-15
    seg = list(zip(pts, pts[1:]))
    return any(inter(*seg[i], *seg[j]) for i in range(len(seg)) for j in range(i + 2, len(seg)))


w.edit_property("tune_corner", 100.0); w.edit_property("tune_spacing", 0.5); w.edit_property("tune_amp", 1.0)
for b in (80.0, 90.0, 95.0, -90.0):
    w.edit_property("tune_bias", b); app.processEvents()
    sp, sn = w.shapes[(kp, 1)], w.shapes[(kn, 1)]
    check(not sp.status and sp.meander and not crosses(sp.pts) and not crosses(sn.pts),
          f"pair bias {b:+.0f}, round: built, neither line crosses itself")
p = meander_points(0, 0, 10, 0, 1.0, 0.5, 100, 90)
check(min(q[1] for q in p) > -1e-9, "single bias 90, round: the troughs (0.05 off) put onto the segment")
w.edit_property("tune_corner", 0.0); w.edit_property("tune_spacing", 0.7); w.edit_property("tune_amp", 1.5)
w.edit_property("tune_bias", 100.0); app.processEvents()

# session.toml round trip
w.session.save()
s2 = Session.load(w.session.path)
check(s2.pair_tunes[link][5] == 100.0, "session.toml: the pair's bias")
txt = open(w.session.path, encoding="utf-8").read()
check("bias = 100.0" in txt, "session.toml: bias = 100.0 in [[pair_meanders]]")

# control channel
c = ControlServer(w)
w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: c.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
r = ask("routes", key=kp)
check(r["result"][0]["segments"][1]["tune"]["bias"] == 100.0, "control routes: tune.bias")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.5, 0.7, 0.0, -40])
check(r["ok"] and w.session.pair_tunes[link][:3] == (1.5, 0.7, 0.0) and w.session.pair_tunes[link][5] == -40.0,
      f"control edit tune=[a, s, c, bias] on a half: the link's ({w.session.pair_tunes[link]})")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.4, 0.7, 0.0])
check(r["ok"] and w.session.pair_tunes[link][0] == 1.4 and w.session.pair_tunes[link][5] == -40.0,
      "control edit tune=[a, s, c]: the bias kept")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.4, 0.7, 0.0, 120])
check(not r["ok"], "control: bias 120 refused")
c.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
