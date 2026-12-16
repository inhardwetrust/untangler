# check_pairs.py — diff pairs: the model (coupled runs, zigzag, finding _P / _N), the Diff
# pairs tab (add, nets, gap, rename, refusals, remove, find), the Project tolerance, the
# zigzag between coupled segments (same layer, within gap + widths / 2 + tolerance), the
# partner highlighted when one net is picked, session.toml.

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

from model.pairs import coupled_runs, find_pairs, zigzag   # noqa: E402
from model.session import Session                   # noqa: E402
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


# ---- model ----
r = coupled_runs((0, 0, 1, 0), (0, 0.25, 0.5, 0.25), 0.3, 0.25)
check(len(r) == 1 and [p for p, _ in r[0]] == [(0, 0), (0.25, 0), (0.5, 0)], "a run: where b is within the limit")
check(zigzag(r[0]) == [(0, 0), (0.25, 0.25), (0.5, 0)], "zigzag a0 b1 a2")
check(coupled_runs((0, 0, 1, 0), (0, 0.5, 1, 0.5), 0.3, 0.25) == [], "too far: none")
check(find_pairs(["/A_P", "/A_N", "/B+", "/B-", "/C_P", "/D_N"], taken={"/B+"}) == [("A", "/A_P", "/A_N")],
      "find: _P/_N, +/- (not taken), a lone one skipped")

app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 800); w.show(); app.processEvents()
T, v = w.pairs_tab, w.view
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQS0_P", "/DDR3_DQS0_N", "/DDR3_DQ0"]); app.processEvents()
check("Diff pairs" in [w.top_tabs.tabText(i) for i in range(w.top_tabs.count())], "a Diff pairs tab")

# the tab: add, nets, gap
T.add_btn.click(); app.processEvents()
check(T.pair_names() == ["DP1"] and w.session.diff_pairs == [["DP1", "", "", 0.1]], f"Add: DP1, no nets, gap 0.1")
box = T.net_box("DP1", 1)
i = box.findData("/DDR3_DQS0_P"); box.setCurrentIndex(i); box.activated.emit(i); app.processEvents()
box = T.net_box("DP1", 2)
i = box.findData("/DDR3_DQS0_P"); box.setCurrentIndex(i); box.activated.emit(i); app.processEvents()
check(w.session.diff_pairs[0][1:3] == ["/DDR3_DQS0_P", ""], "the same net twice refused")
box = T.net_box("DP1", 2)
i = box.findData("/DDR3_DQS0_N"); box.setCurrentIndex(i); box.activated.emit(i); app.processEvents()
check(w.session.diff_pairs[0][1:3] == ["/DDR3_DQS0_P", "/DDR3_DQS0_N"], "both nets chosen")
T.table.item(0, 0).setText("DQS0"); T.table.item(0, 3).setText("0,12"); app.processEvents()
check(w.session.diff_pairs == [["DQS0", "/DDR3_DQS0_P", "/DDR3_DQS0_N", 0.12]], f"renamed, gap {w.session.diff_pairs}")
T.table.item(0, 3).setText("-1"); app.processEvents()
check(w.session.diff_pairs[0][3] == 0.12 and T.table.item(0, 3).text() == "0.120", "a bad gap refused")
T.add_btn.click(); app.processEvents()
box = T.net_box("DP1", 1)
i = box.findData("/DDR3_DQS0_N"); box.setCurrentIndex(i); box.activated.emit(i); app.processEvents()
check(w.session.diff_pairs[1][1] == "", "a net already in a pair refused")
T.table.selectRow(1); T.remove_btn.click(); app.processEvents()
check(T.pair_names() == ["DQS0"], "Remove")
T.find_btn.click(); app.processEvents()
names = T.pair_names()
check(len(names) > 1 and names[0] == "DQS0" and "DDR3_DQS1" in names and "DDR3_DQS0" not in names,
      f"Find _P / _N: the rest added, DQS0 kept ({names})")

# zigzag: two parallel segments on F.Cu, 0.1 wide, centers 0.25 apart: gap 0.12 + 0.1 + tol 0.05 = 0.27 -> coupled
lp = next(l for l in w.lines if l.net == "/DDR3_DQS0_P")
ln = next(l for l in w.lines if l.net == "/DDR3_DQS0_N")
y0 = 70.0
w.change_paths([(lp.a, lp.b, [(190, y0), (196, y0)], ["F.Cu", "F.Cu", "F.Cu"]),
                (ln.a, ln.b, [(190, y0 + 0.25), (196, y0 + 0.25)], ["F.Cu", "F.Cu", "F.Cu"])]); app.processEvents()
def zz():
    """The zigzags of the parallel stretch (near the pads the two lines may meet too)."""
    out = []
    for it in v.pair_items:
        r = it.path().boundingRect()
        if it.data(0) == "coupling" and 189.99 <= r.left() and r.right() <= 196.01 and y0 - 0.01 <= r.top() \
                and r.bottom() <= y0 + 0.26:
            out.append(it)
    return out
most = max((it.path().elementCount() for it in zz()), default=0)
check(most > 20, f"coupled: a zigzag along the 6 mm stretch ({most} points)")
w.prefs.dp_tolerance.setValue(0.0); app.processEvents()
check(not zz(), "tolerance 0: 0.25 > 0.12 + 0.1, not coupled")
w.prefs.dp_tolerance.setValue(0.05); app.processEvents()
check(zz(), "tolerance back: coupled")
w.change_paths([(ln.a, ln.b, [(190, y0 + 0.25), (196, y0 + 0.25)], ["B.Cu", "B.Cu", "B.Cu"])]); app.processEvents()
check(not zz(), "different layers: not coupled")
w.change_paths([(ln.a, ln.b, [(190, y0 + 0.25), (196, y0 + 0.25)], ["F.Cu", "F.Cu", "F.Cu"])]); app.processEvents()

# one net picked: no zigzag, both highlighted
w.select_nets(["/DDR3_DQS0_P"]); app.processEvents()
kn = next(k for k, l in enumerate(v.lines) if l.net == "/DDR3_DQS0_N")
thick = [it for it in v.line_items[kn].items if it.pen().isCosmetic() and it.pen().widthF() == 3]
check(not zz() and thick and "/DDR3_DQS0_N" in v.pair_glow and "/DDR3_DQS0_N" not in v.selected,
      "P picked: no zigzag, N highlighted (not picked)")
check(not [h for h in v.handles if h[1] == kn], "the partner shows no points")
w.select_nets([]); app.processEvents()
check(zz() and not v.pair_glow, "nothing picked: the zigzag back")

# kept
s = Session.load(w.session.path)
check(s.diff_pairs[0] == ["DQS0", "/DDR3_DQS0_P", "/DDR3_DQS0_N", 0.12] and s.dp_tolerance == 0.05,
      "session.toml: pairs and tolerance")
w.close()
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False); w.show(); app.processEvents()
check(w.pairs_tab.pair_names() == names and w.view.diff_pairs, "reopen: the pairs back")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
