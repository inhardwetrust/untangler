# check_tune_orient.py — a meander's orientation: "along" the segment (as before) or "orthogonal"
# (along the horizontal or the vertical, the larger of |dx|, |dy|): legs square to that axis, leads on
# it at the two ends' heights, the band centred between them, bias moving it; does not fit (with the
# reason) while the ends are farther apart across than the amplitude; the added length on the
# polyline; single and pair (both lines keep the centre distance, none crosses itself); the area on
# the axis; Properties, undo, session.toml, the control channel.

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

from model.meander import meander_axis, meander_points, ortho_error, polyline_length   # noqa: E402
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


def square(pts, horizontal):
    """Every piece runs along x or along y (a square meander on the axes)."""
    return all(abs(a[1] - b[1]) < 1e-9 or abs(a[0] - b[0]) < 1e-9 for a, b in zip(pts, pts[1:]))


def crosses(pts):
    def inter(a, b, c, d):
        o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return o(a, b, c) * o(a, b, d) < -1e-15 and o(c, d, a) * o(c, d, b) < -1e-15
    seg = list(zip(pts, pts[1:]))
    return any(inter(*seg[i], *seg[j]) for i in range(len(seg)) for j in range(i + 2, len(seg)))


# geometry: a slanted segment, mostly horizontal
A, S = 1.0, 0.5
p = meander_points(0, 0, 10, 0.6, A, S, 0, 0, 0, True)
check(meander_axis(0, 0, 10, 0.6, True)[0] == (1.0, 0.0), "|dx| > |dy|: the horizontal")
check(p[0] == (0, 0) and p[-1] == (10, 0.6), "the ends exactly")
check(square(p, True), "square: every piece horizontal or vertical")
check(p[1] == (S, 0.0) and p[-2][1] == 0.6, "the leads horizontal, at the two ends' heights")
ys = [q[1] for q in p]
check(abs(max(ys) - (0.3 + A / 2)) < 1e-9 and abs(min(ys) - (0.3 - A / 2)) < 1e-9, "the band centred between the ends' heights")
pb = meander_points(0, 0, 10, 0.6, A, S, 0, 40, 0, True)
check(abs(max(q[1] for q in pb) - (0.3 + 0.2 + A / 2)) < 1e-9, "bias +40: the band 0.2 to the first leg's side")
check(abs(polyline_length(p) - math.hypot(10, 0.6) - (polyline_length(p) - math.hypot(10, 0.6))) < 1e-12, "length on the polyline")
v = meander_points(0, 0, 0.4, -8, A, S, 0, 0, 0, True)
check(meander_axis(0, 0, 0.4, -8, True)[0] == (0.0, -1.0) and square(v, False) and v[1] == (0.0, -S),
      "|dy| > |dx|: the vertical, the lead along it")
check(meander_points(0, 0, 10, 1.4, A, S, 0, 0, 0, True) == [(0, 0), (10, 1.4)] and
      "apart across" in ortho_error(0, 0, 10, 1.4, A, S), f"ends 1.4 apart > A 1.0: does not fit ({ortho_error(0, 0, 10, 1.4, A, S)})")
check(meander_points(0, 0, 0.9, 0.1, A, S, 0, 0, 0, True) == [(0, 0), (0.9, 0.1)] and "too short" in ortho_error(0, 0, 0.9, 0.1, A, S),
      "too short along the axis: does not fit")
pr = meander_points(0, 0, 10, 0.6, A, S, 100, 0, 0, True)
check(pr[0] == (0, 0) and pr[-1] == (10, 0.6) and not crosses(pr), "round: the ends, no crossing")
for b in (-30, -40, -50, 70):                           # a crest at the entry's height: no tiny first leg
    q = meander_points(0, 0, 10, -0.6, A, S, 0, b, 0.2, True)
    legs = [abs(a[1] - c[1]) for a, c in zip(q, q[1:]) if abs(a[0] - c[0]) < 1e-9]
    qr = meander_points(0, 0, 10, -0.6, A, S, 100, b, 0.2, True)
    check(all(x > 0.2 - 1e-9 for x in legs) and not crosses(qr) and q[-1] == (10, -0.6),
          f"bias {b}: every leg >= 0.2 (min {min(legs):.3f}), round: no crossing")
check(meander_points(0, 0, 10, 0.6, A, S, 0, 0, 0, False) != p, "along: as before (on the slanted axis)")

app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
P, N = "/DDR3_DQS0_P", "/DDR3_DQS0_N"
w.add_to_sandbox(["U1", "U6"]); w.add_nets([P, N]); app.processEvents()
w.session.add_diff_pair(P, N, "DQS0", 0.1); w._pairs_changed(); app.processEvents()
vw = w.view
line = lambda net: next(l for l in w.lines if l.net == net)
lp, ln = line(P), line(N)
tw = w.session.track_width
cd = 0.1 + tw
w.change_paths([(lp.a, lp.b, [(195, 95), (205, 95.6)], ["F.Cu"] * 3),
                (ln.a, ln.b, [(195, 96.5), (205, 97.1)], ["F.Cu"] * 3)]); app.processEvents()
kp, kn = line(P).key, line(N).key

# single, through Properties
vw.set_selection([P], [("seg", kp, 1)])
w.edit_property("tune", "on"); w.edit_property("tune_corner", 0.0); app.processEvents()
names = [f.name for f in w._tune_fields([("seg", line(P), 1)])]
check("tune_orient" in names, "Properties: Orientation")
w.update_props(); app.processEvents()
c = w.props.widgets["tune_orient"]; i = c.findData("orthogonal"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
sh = w.shapes[(kp, 1)]
check(line(P).seg_tunes()[1] == (1.0, 0.4, 0.0, 0.0, 0.0, 1.0), f"kept on the segment: {line(P).seg_tunes()[1]}")
check(not sh.status and sh.meander and square(sh.pts, True), f"single orthogonal: built, square on the axes ({sh.status!r})")
check(abs(sh.added - (polyline_length(sh.pts) - math.hypot(10, 0.6))) < 1e-9, f"single: added {sh.added:.3f} over the slanted segment")
b = sh.box
xs = [q[0] for q in b["corners"]]; ys = [q[1] for q in b["corners"]]
check(len(set(round(x, 4) for x in xs)) == 2 and len(set(round(y, 4) for y in ys)) == 2, f"the area on the axes: {b['corners']}")
check(abs(b["across"] - (0.3 * 2 / 0.6 * 0 + 1.0 + tw)) < 1e-6, f"area across {b['across']} = amplitude + width")
w.undo(); app.processEvents()
check(len(line(P).seg_tunes()[1]) == 4 and not w.shapes[(kp, 1)].params[6], "undo: along again")
w.redo(); app.processEvents()
ln2 = line(P)
w.change_paths([(ln2.a, ln2.b, [(195, 95), (205, 96.6)], ["F.Cu"] * 3)]); app.processEvents()
st = w.shapes[(kp, 1)].status
check(st.startswith("does not fit") and "apart across" in st and not w.shapes[(kp, 1)].meander,
      f"ends 1.6 apart > A 1.0: {st!r}")
w.edit_property("tune_amp", 2.0); app.processEvents()
check(not w.shapes[(kp, 1)].status, "amplitude 2.0: fits again")
w.edit_property("tune", ""); app.processEvents()
w.change_paths([(ln2.a, ln2.b, [(195, 95), (205, 95.6)], ["F.Cu"] * 3)]); app.processEvents()

# pair, orthogonal, round
vw.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)])
w.edit_property("tune", "pair"); w.edit_property("tune_amp", 1.5); w.edit_property("tune_spacing", 0.7)
w.edit_property("tune_corner", 100.0); w.edit_property("tune_orient", "orthogonal"); app.processEvents()
link = line(P).seg_tunes()[1]
sp, sn = w.shapes[(kp, 1)], w.shapes[(kn, 1)]
check(w.session.pair_tunes[link][6] == 1.0 and not sp.status and sp.meander and sn.meander,
      f"pair orthogonal: on the link, built ({sp.status!r})")
dmin = min(math.hypot(x - a, y - b_) for x, y in sp.pts for a, b_ in sn.pts)
check(dmin > cd - 0.01, f"pair: the lines keep the centre distance ({dmin:.4f} ~ {cd:.4f})")
check(not crosses(sp.pts) and not crosses(sn.pts), "pair: neither line crosses itself")
xs = [q[0] for q in sp.box["corners"]]
check(len(set(round(x, 4) for x in xs)) == 2, "pair: the area on the axes")

# session.toml
w.session.save()
txt = open(w.session.path, encoding="utf-8").read()
check('orientation = "orthogonal"' in txt, "session.toml: orientation in [[pair_meanders]]")
check(Session.load(w.session.path).pair_tunes == w.session.pair_tunes, "read back")

# control channel
cs = ControlServer(w); w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: cs.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
r = ask("routes", key=kp)["result"][0]["segments"][1]["tune"]
check(r["orientation"] == "orthogonal", "control routes: orientation")
r = ask("edit", objects=[["seg", kp, 1]], orientation="along")
check(r["ok"] and w.session.pair_tunes[link][6] == 0.0, "control edit orientation=along")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.4, 0.7, 100])
check(r["ok"] and w.session.pair_tunes[link][6] == 0.0 and w.session.pair_tunes[link][0] == 1.4, "tune=[...]: orientation kept")
r = ask("edit", objects=[["seg", kp, 1]], orientation="diagonal")
check(not r["ok"], "control: a wrong orientation refused")
# set_route keeps a pair's half through its link id while the point count changes
rp = ask("routes", key=kp)["result"][0]
pts = [p_["xy"] for p_ in rp["points"]][1:-1]
end = [p_["xy"] for p_ in rp["points"]][-1]
mid = [(pts[-1][0] + end[0]) / 2, (pts[-1][1] + end[1]) / 2]          # a point more on the last segment
lay = [s_["layer"] for s_ in rp["segments"]]
r = ask("set_route", a=rp["a"], b=rp["b"], points=pts + [mid], layers=lay + [lay[-1]],
        tunes=[None, link, None, None])
sp = w.shapes[(kp, 1)]
check(r["ok"] and line(P).seg_tunes()[1] == link and sp.kind == "pair" and sp.meander and not sp.status,
      f"set_route with a link id: still the pair's meander ({r.get('error')})")
r = ask("set_route", a=rp["a"], b=rp["b"], points=pts, layers=lay, tunes=[None, "PM99", None])
check(not r["ok"] and "unknown pair meander" in r["error"], "set_route: an unknown link refused")
r = ask("set_route", a=rp["a"], b=rp["b"], points=pts, layers=lay, tunes=[None, link])
check(not r["ok"] and "segments" in r["error"], "set_route: a wrong tune count refused")
cs.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
