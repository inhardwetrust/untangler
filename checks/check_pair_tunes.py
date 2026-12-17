# check_pair_tunes.py — pairs and their meander: two segments, one of each net of a diff pair, are
# paired ("Paired: yes"); a meander on a paired segment is the pair's, one on both (the link's
# parameters); built on the centre line, both lines at the pair's centre distance; only while the
# ends keep the gap (+ tolerance) and spacing leaves room; broken kept and flagged; suppress (single
# and pair); re-pairing undoes the old pair; meander removed: still paired; unpaired: the meander
# goes; Clear net; undo; session.toml; the control channel.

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

from PySide6.QtWidgets import QApplication, QGraphicsPathItem   # noqa: E402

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


def segd(p, q, r):
    (x0, y0), (x1, y1) = q, r
    dx, dy = x1 - x0, y1 - y0
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - x0) * dx + (p[1] - y0) * dy) / L))
    return math.hypot(p[0] - x0 - t * dx, p[1] - y0 - t * dy)


app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
P, N = "/DDR3_DQS0_P", "/DDR3_DQS0_N"
w.add_to_sandbox(["U1", "U6"]); w.add_nets([P, N, "/DDR3_DQ8"]); app.processEvents()
w.session.add_diff_pair(P, N, "DQS0", 0.1); w._pairs_changed(); app.processEvents()
w.prefs.tune["corner"].setValue(0); app.processEvents()           # square first
v, Pp = w.view, w.props
line = lambda net: next(l for l in w.lines if l.net == net)
lp, ln = line(P), line(N)
cd = 0.1 + w.session.track_width                    # centre to centre: gap + the widths
w.change_paths([(lp.a, lp.b, [(195, 95), (205, 95)], ["F.Cu"] * 3),
                (ln.a, ln.b, [(195, 95 + cd), (205, 95 + cd), (206, 97)], ["F.Cu"] * 4)]); app.processEvents()
kp, kn = line(P).key, line(N).key

# not pairable: two segments of one net, or of nets not in one pair
v.set_selection([P, N], [("seg", kp, 0), ("seg", kp, 1)]); w.update_props(); app.processEvents()
check("paired" not in Pp.widgets, "one net's two segments: no Paired")
dq = line("/DDR3_DQ8")
v.set_selection([P], [("seg", kp, 1), ("seg", dq.key, 0)]); w.update_props()
check("paired" not in Pp.widgets, "a net outside the pair: no Paired")

# pair them through Properties
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)]); w.update_props(); app.processEvents()
c = Pp.widgets.get("paired"); i = c.findData("on") if c else -1
check(i >= 0, "P + N segments: Paired offered")
c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
tp, tn = line(P).seg_tunes()[1], line(N).seg_tunes()[1]
check(isinstance(tp, str) and tp == tn and tp in w.session.pair_tunes, f"one link on both halves: {tp} {tn}")
link = tp
check(w.session.pair_tunes[link][4] == 0.0 and not w.shapes[(kp, 1)].meander and not w.shapes[(kp, 1)].status,
      "paired: no meander yet, straight")
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)]); w.update_props(); app.processEvents()
c = Pp.widgets["tune"]; i = c.findData("on"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
check(w.session.pair_tunes[link][4] == 1.0, "Meander on a paired segment: the pair's")
sa, sb = w.shapes[(kp, 1)], w.shapes[(kn, 1)]
check(sa.kind == "pair" and not sa.status and sa.meander and sb.meander, f"built: {sa.status!r}")
check(abs(sa.added - sb.added) < 1e-6 and abs(sa.skew) < 1e-6, f"square: both add the same {sa.added:.3f} / {sb.added:.3f}")
dmin = min(min(segd(p, q, r) for q, r in zip(sb.pts, sb.pts[1:])) for p in sa.pts[1:-1])
check(abs(dmin - cd) < 1e-6, f"the two lines keep the centre distance ({dmin:.4f} = {cd:.4f})")
paths = [it for it in v.line_items[v.index[kn]].items if isinstance(it, QGraphicsPathItem)]
check(paths and all(it.path().elementCount() == len(sb.pts) for it in paths), "N's half drawn as its own polyline")
check(abs(w.net_stats(P)[0] - sum(w.seg_length(line(P), i)[1] for i in range(3))) < 1e-9, "net length with it")
check(any("with /DDR3_DQS0_N" in t for t in [Pp.widgets["tune_pair"].text()]), f"Pair: {Pp.widgets['tune_pair'].text()}")

# parameters go to the link: both follow
Pp.widgets["tune_amp"].setValue(1.4); app.processEvents()
check(w.session.pair_tunes[link][0] == 1.4 and w.shapes[(kn, 1)].params[0] == 1.4, "amplitude: the link, both halves")
# round corners: the inner line keeps a radius >= 0, a small skew shows
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 1)]); w.update_props()
Pp.widgets["tune_corner"].setValue(100); app.processEvents()
sa = w.shapes[(kp, 1)]
check(not sa.status and abs(sa.skew) < 0.05, f"rounded: skew {sa.skew:+.4f} mm shown")
# spacing too small: broken, kept
Pp.widgets["tune_spacing"].setValue(0.3); app.processEvents()
sa = w.shapes[(kp, 1)]
check(sa.status.startswith("broken: spacing") and not sa.meander and line(P).seg_tunes()[1] == link,
      f"spacing too small: {sa.status}")
check(any(it.data(0) == "tune broken" for it in v.line_items[v.index[kp]].items), "broken: a red dashed mark")
check("tune_status" in Pp.widgets, "Properties: Meander status")
Pp.widgets["tune_spacing"].setValue(0.6); app.processEvents()
check(not w.shapes[(kp, 1)].status, "spacing back: built again")

# the ends drift apart: broken; undo: back
n_undo = len(w.undo_stack)
ln = line(N)
w.change_path(ln.a, ln.b, [(195, 95.6), (205, 95.6), (206, 97)], ["F.Cu"] * 4); app.processEvents()
check(w.shapes[(kp, 1)].status.startswith("broken: the ends"), f"ends apart: {w.shapes[(kp, 1)].status}")
w.undo(); app.processEvents()
check(not w.shapes[(kp, 1)].status and len(w.undo_stack) == n_undo, "undo: paired again")

# suppress: both straight, kept; show again
v.set_selection([P], [("seg", kp, 1)]); w.update_props()
c = Pp.widgets["tune_off"]; i = c.findData("off"); c.setCurrentIndex(i); c.activated.emit(i); app.processEvents()
check(w.shapes[(kp, 1)].status == "off" and w.shapes[(kn, 1)].status == "off" and not w.shapes[(kn, 1)].meander,
      "suppressed: both straight")
check(w.seg_length(line(P), 1)[1] == w.seg_length(line(P), 1)[0], "suppressed: no added length")
m = w.segment_menu(kp, 1)
show = next(a for a in m.actions() if a.text() == "Show meander")
show.trigger(); app.processEvents()
check(w.shapes[(kp, 1)].meander, "menu: Show meander")

# a single meander suppressed too
v.set_selection([P], [("seg", kp, 0)]); w.update_props()
w.edit_property("tune", "on"); app.processEvents()
w.edit_property("tune_off", "off"); app.processEvents()
check(w.shapes[(kp, 0)].status == "off" and line(P).seg_tunes()[0][3] == 1.0, "single meander suppressed, kept")
w.edit_property("tune", ""); app.processEvents()

# kept in the file
txt = open(w.session.path, encoding="utf8").read()
check("[[pair_meanders]]" in txt and f'"{link}"' in txt, "session.toml: the link and the halves")
s2 = Session.load(w.session.path)
check(s2.pair_tunes == w.session.pair_tunes and not s2.error, "read back")

# re-pairing P's half with another N segment undoes the first pair
n_before = list(line(N).mid)
v.set_selection([P, N], [("seg", kp, 1), ("seg", kn, 2)]); w.update_props()
w.edit_property("tune", "pair"); app.processEvents()
t1 = line(N).seg_tunes()
check(t1[1] is None and isinstance(t1[2], str) and t1[2] == line(P).seg_tunes()[1] and link not in w.session.pair_tunes,
      f"re-paired: the old pair undone {t1}")
check(list(line(N).mid) != n_before, "re-paired: the new pair's ends aligned (N's point moved)")
w.undo(); app.processEvents()
check(line(N).seg_tunes()[1] == link and link in w.session.pair_tunes, "undo: the first pair back")

# remove the meander from one half: still paired, no meander on both
v.set_selection([N], [("seg", kn, 1)]); w.update_props()
w.edit_property("tune", ""); app.processEvents()
check(line(P).seg_tunes()[1] == link and w.session.pair_tunes[link][4] == 0.0 and not w.shapes[(kn, 1)].meander,
      "meander removed: still paired, straight")
w.undo(); app.processEvents()
# unpair from one half: both halves, the link and its meander go
w.edit_property("paired", ""); app.processEvents()
check(line(P).seg_tunes()[1] is None and line(N).seg_tunes()[1] is None and not w.session.pair_tunes,
      "unpaired: both halves, the meander gone")
w.undo(); app.processEvents()
check(line(P).seg_tunes()[1] == link and w.session.pair_tunes[link][4] == 1.0, "undo: paired with the meander")

# Clear net: the other half loses it
w.clear_net(N); app.processEvents()
check(line(P).seg_tunes()[1] is None and not w.session.pair_tunes, "Clear net N: P's half dropped too")
w.undo(); app.processEvents()
check(line(P).seg_tunes()[1] == link, "undo")

# the control channel
c = ControlServer(w); w.act_claude.setChecked(True)
tok = json.load(open(control_path(), encoding="utf-8"))["token"]
ask = lambda cmd, **a: c.answer(json.dumps({"token": tok, "command": cmd, "args": a}).encode())
r = ask("routes", key=kp)["result"][0]["segments"][1]["tune"]
check(r["kind"] == "pair" and r["link"] == link and r["partner"] == [kn, 1] and r["paired"] and r["meander"],
      f"routes: the pair {r}")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.0, 0.6, 0])
check(r["ok"] and w.session.pair_tunes[link][:3] == (1.0, 0.6, 0.0), "edit tune=[...] on a half: the link's")
r = ask("edit", objects=[["seg", kp, 1]], tune=False)
check(r["ok"] and w.session.pair_tunes[link][4] == 0.0, "edit tune=false: no meander, still paired")
r = ask("edit", objects=[["seg", kp, 1]], tune=[1.0, 0.6, 0])
check(r["ok"] and w.session.pair_tunes[link][4] == 1.0, "edit tune=[...] on a pair with no meander: turned on")
r = ask("edit", objects=[["seg", kp, 1]], paired=False)
check(r["ok"] and not w.session.pair_tunes and line(P).seg_tunes()[1] is None, "edit paired=false: the pair gone")
r = ask("edit", objects=[["seg", kp, 1], ["seg", kn, 1]], paired=True)
check(r["ok"] and isinstance(line(P).seg_tunes()[1], str) and not w.shapes[(kp, 1)].meander, "edit paired=true: no meander")
r = ask("edit", objects=[["seg", kp, 1]], paired=False)
r = ask("edit", objects=[["seg", kp, 1], ["seg", kn, 1]], tune="pair")
check(r["ok"] and isinstance(line(P).seg_tunes()[1], str), "edit tune=\"pair\"")
c.close()
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
