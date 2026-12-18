# check_swaps.py — Shift pairs, local schematic swaps (lines keep their points, undo), and
# "Apply swaps to KiCad" on a copy of the project: schematic labels, pads and their copper;
# KiCad's own DRC then finds no short and schematic parity.

import json
import os
import shutil
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from test_board import board_stem                      # noqa: E402

tmp = tempfile.mkdtemp()
os.environ["UNTANGLER_SETTINGS"] = os.path.join(tmp, "settings", "settings.json")

from PySide6.QtWidgets import QApplication             # noqa: E402

from kicad import pcb_swap                             # noqa: E402
from kicad.pcbfile import load_pcb                     # noqa: E402
from kicad.schematic import Schematic                  # noqa: E402
from model.session import Session                      # noqa: E402
from model.swaps import final_nets, rekey_paths        # noqa: E402
from view.main_window import MainWindow                # noqa: E402

SRC = board_stem()
for ext in (".kicad_pcb", ".kicad_pro", ".kicad_sch"):
    shutil.copy(SRC + ext, os.path.join(tmp, "b" + ext))
PCB, SCH = os.path.join(tmp, "b.kicad_pcb"), os.path.join(tmp, "b.kicad_sch")
CLI = r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe"
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


# ---- model ----
paths = {"U1.E2|U6.D7": ("U1.E2", [(1.0, 2.0)], ["F.Cu", "B.Cu"], ["fine", ""]), "U1.H1|U6.B8": ("U6.B8", [], ["In1.Cu"])}
r = rekey_paths(paths, "U6.D7", "U6.B8")
check(r == {"U1.E2|U6.B8": ("U1.E2", [(1.0, 2.0)], ["F.Cu", "B.Cu"], ["fine", ""], [], [], []),
            "U1.H1|U6.D7": ("U6.D7", [], ["In1.Cu"], [], [], [], [])},
      "rekey: the lines keep their points, layers and widths, from the same end")

app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.resize(1300, 850); w.show(); app.processEvents()
byte1 = [f"/DDR3_DQ{i}" for i in range(8, 16)]
w.add_to_sandbox(["U1", "U6"]); w.add_nets(byte1); app.processEvents()
v = w.view

# two lines whose DRAM pads carry only their own copper (no conflict)
kb = w.kicad_board
lines = [l for l in w.lines if l.net in byte1]
free = []
for l in lines:
    end = l.a if l.a.startswith("U6.") else l.b
    if not pcb_swap.chain(kb, end)[2]:
        free.append(l)
check(len(free) >= 2, f"two byte-1 lines with free DRAM pads ({len(free)})")
l1, l2 = free[0], free[1]
p = l1.a if l1.a.startswith("U6.") else l1.b
q = l2.a if l2.a.startswith("U6.") else l2.b
o1 = l1.b if p == l1.a else l1.a
w.change_path(l1.a, l1.b, [((l1.x0 + l1.x1) / 2, (l1.y0 + l1.y1) / 2 - 1)], ["F.Cu", "B.Cu"]); app.processEvents()
k1, k2 = l1.key, l2.key

# Shift: any number of segments, of at most two nets
v._pick(("seg", k1, 0), False)
v._pick_pair(("seg", k2, 0))
check(v.pair() and set(v.pair()) == {("seg", k1, 0), ("seg", k2, 0)} and v.selected == {l1.net, l2.net},
      "click + Shift+click: segments of two nets")
v._pick_pair(("seg", k1, 1))
check(set(v.objects) == {("seg", k1, 0), ("seg", k2, 0), ("seg", k1, 1)} and v.pair(),
      "a second segment of the same net: added, still a pair of nets")
k5 = free[4].key
v._pick_pair(("seg", k5, 0))
check(v.objects == {("seg", k2, 0), ("seg", k5, 0)} and v.selected == {l2.net, free[4].net},
      "a third net: the net picked longest ago goes, all its segments")
v._pick(("seg", k1, 0), False); v._pick_pair(("seg", k1, 1))
check(v.objects == {("seg", k1, 0), ("seg", k1, 1)} and not v.pair() and v.segments_picked(),
      "two segments of one net: picked, not a pair")
mg = w.segment_menu(k1, 0)
check(any("2 segments" in a.text() and "mixed" in a.text() for a in mg.actions())
      and any(a.text().startswith("Clear net") for a in mg.actions()), "their menu: a count (layers mixed), Clear net")
lay = [a for a in mg.actions() if a.isCheckable()]
check(lay and not any(a.isChecked() for a in lay), "layer items, none checked while mixed")
n_undo = len(w.undo_stack)
next(a for a in lay if a.text() == "In1.Cu").trigger(); app.processEvents()
ln = next(l for l in w.lines if l.net == l1.net)
check(ln.seg_layers() == ["In1.Cu", "In1.Cu"] and len(w.undo_stack) == n_undo + 1, "In1.Cu on both, one undo step")
check([a.text() for a in w.segment_menu(k1, 0).actions() if a.isChecked()] == ["In1.Cu"], "now In1.Cu is checked")
w.undo(); app.processEvents()
v._pick_pair(("seg", k2, 0))
check(set(v.pair()) == {("seg", k1, 0), ("seg", k1, 1), ("seg", k2, 0)}, "plus one of another net: a pair")
ms = w.segment_menu(k1, 1)
check(any(a.text().startswith("Swap at U6") for a in ms.actions()), "the swap menu with two segments on one side")
v._pick_pair(("seg", k1, 1))
m = w.segment_menu(k1, 0)
texts = [a.text() for a in m.actions()]
check(not any(a.isCheckable() for a in m.actions()) and not any(t.startswith("Clear net") for t in texts),
      "on a pair: no layer items, no Clear net")
swap_texts = [t for t in texts if t.startswith("Swap at") and not t.endswith("and reset")]
check(len(swap_texts) == 2 and any(t.startswith("Swap at U6") for t in swap_texts), f"swap choices: {swap_texts}")
same = w.swap_choices([("seg", k1, 0), ("seg", k1, 1)])
check(isinstance(same, str), f"two segments of one net: no swap ({same})")

# the local swap
n_undo = len(w.undo_stack)
next(a for a in m.actions() if a.text().startswith("Swap at U6")).trigger(); app.processEvents()
check([set(x) for x in w.session.swaps] == [{p, q}], f"swaps in the session: {w.session.swaps}")
nets = {f"{r}.{x.number}": x.net for r, f in w.board.footprints.items() for x in f.pads}
knets = {f"{r}.{x.number}": x.net for r, f in w.kicad_board.footprints.items() for x in f.pads}
check(nets[p] == l2.net and nets[q] == l1.net and knets[p] == l1.net, "drawn board swapped, KiCad's board as read")
n1 = next(l for l in w.lines if l.net == l1.net)
check({n1.a, n1.b} == {o1, q} and len(n1.mid) == 1 and n1.seg_layers() == ["F.Cu", "B.Cu"],
      "the line keeps its point and layers, now to the other pad")
check(v.objects == {("seg", n1.key, 0), ("seg", next(l for l in w.lines if l.net == l2.net).key, 0)},
      "the pair follows the lines")
check(v.swapped_pads == {p, q}, "the swapped pads are ringed")
check("(1)" in w.act_apply.text() and w.act_apply.isEnabled(), "the Apply button counts 1")
check(len(w.undo_stack) == n_undo + 1, "one undo step")
w.undo(); app.processEvents()
check(w.session.swaps == [] and {next(l for l in w.lines if l.net == l1.net).a, next(l for l in w.lines if l.net == l1.net).b} == {o1, p}
      and not w.act_apply.isEnabled(), "undo: no swap, the line back to its pad")
w.redo(); app.processEvents()
check([set(x) for x in w.session.swaps] == [{p, q}], "redo")
s2 = Session.load(Session.path_for(tmp))
check(s2.swaps == w.session.swaps, "the swap is kept in session.toml")
check(final_nets(w.kicad_board, [(p, q), (p, q)]) == {}, "a swap done twice is no change")

# swap and reset: one side, then both nets straight; one undo step
l3, l4 = free[2], free[3]
w.change_path(l3.a, l3.b, [((l3.x0 + l3.x1) / 2, (l3.y0 + l3.y1) / 2 + 1)], ["F.Cu", "B.Cu"]); app.processEvents()
w.change_path(l4.a, l4.b, [], ["In1.Cu"]); app.processEvents()
v._pick(("seg", l3.key, 1), False); v._pick_pair(("seg", l4.key, 0))
m = w.segment_menu(l3.key, 1)
check(not any(a.text().startswith("Full swap") for a in m.actions()), "no Full swap any more")
rs = [a for a in m.actions() if a.text().endswith("and reset")]
check(len(rs) == 2 and rs[1].text().startswith("Swap at U6"), f"each swap has its 'and reset': {[a.text() for a in rs]}")
p3 = l3.a if l3.a.startswith("U6.") else l3.b
q4 = l4.a if l4.a.startswith("U6.") else l4.b
o3 = l3.b if p3 == l3.a else l3.a
n_undo = len(w.undo_stack)
rs[1].trigger(); app.processEvents()
check(len(w.session.swaps) == 2 and len(w.undo_stack) == n_undo + 1, f"one more swap, one undo step ({w.session.swaps})")
n3 = next(l for l in w.lines if l.net == l3.net)
n4 = next(l for l in w.lines if l.net == l4.net)
check({n3.a, n3.b} == {o3, q4}, "swapped at U6 only: the Zynq ends stay")
check(n3.mid == [] and n3.seg_layers() == [""] and n4.seg_layers() == [""], "both nets reset: straight, no layers")
check(not any(set(k.split("|")) & {p3, q4} for k in w.session.paths), "nothing of them left in the session")
check(v.objects == {("seg", n3.key, 0), ("seg", n4.key, 0)}, "the pair stays picked")
w.undo(); app.processEvents()
r3 = next(l for l in w.lines if l.net == l3.net)
check(len(w.session.swaps) == 1 and {r3.a, r3.b} == {l3.a, l3.b} and len(r3.mid) == 1, "undo: back, with its point")
v.set_selection([], [])

# discard: KiCad's nets, the lines back with their points; undo brings the swaps back
check(w.act_discard.isEnabled(), "Discard swaps enabled")
before = list(w.session.swaps)
w.act_discard.trigger(); app.processEvents()
d1 = next(l for l in w.lines if l.net == l1.net)
check(w.session.swaps == [] and not w.view.swapped_pads and not w.act_discard.isEnabled() and not w.act_apply.isEnabled(),
      "discarded: no swaps, no rings, buttons off")
check({d1.a, d1.b} == {l1.a, l1.b} and len(d1.mid) == 1 and d1.seg_layers() == ["F.Cu", "B.Cu"],
      "the swapped line back to its KiCad pad, with its point and layers")
w.undo(); app.processEvents()
check(w.session.swaps == before, "undo: the swaps back")

# Apply: refused while the schematic is open in KiCad
lock = os.path.join(tmp, "~b.kicad_sch.lck")
open(lock, "w").write("x")
w.tell = lambda *a: None
w.ask_yes = lambda *a: True
sch_before = open(SCH, encoding="utf-8").read()
err = w.apply_swaps_to_kicad()
check(err and "schematic is open" in err and open(SCH, encoding="utf-8").read() == sch_before and w.session.swaps,
      "schematic open in KiCad: refused, nothing written")
os.remove(lock)
w.ask_yes = lambda *a: False
check(w.apply_swaps_to_kicad() == "cancelled" and w.session.swaps, "cancelled: nothing")
w.ask_yes = lambda *a: True
err = w.apply_swaps_to_kicad(); app.processEvents()
check(err == "", f"applied ({err})")
sc = Schematic(open(SCH, encoding="utf-8").read())
check(sc.label_text(p) == l2.net.lstrip("/") and sc.label_text(q) == l1.net.lstrip("/") and
      sc.label_text(o1) == l1.net.lstrip("/"), "schematic: the DRAM pins' labels swapped, the Zynq side as it was")
b2 = load_pcb(PCB, os.path.join(tmp, "b.kicad_pro"))
pn = {f"{r}.{x.number}": x.net for r, f in b2.footprints.items() for x in f.pads}
check(pn[p] == l2.net and pn[q] == l1.net, "board file: the pads have the new nets")
check(w.session.swaps == [] and not w.undo_stack and not w.act_apply.isEnabled(), "the session's swaps are gone")
n1 = next(l for l in w.lines if l.net == l1.net)
check({n1.a, n1.b} == {o1, q} and len(n1.mid) == 1, "after the pull: the line as it was drawn, now from KiCad")
baks = [f for f in os.listdir(tmp) if ".bak_untangler_" in f]
check(len(baks) == 2 and os.path.isfile(os.path.join(tmp, "untangler", "swaps_applied.txt")), f"backups and the journal: {baks}")

# KiCad's DRC: no short, schematic and board agree
w.close(); app.processEvents()
out = os.path.join(tmp, "drc.json")
subprocess.run([CLI, "pcb", "drc", "--schematic-parity", "--format", "json", "--severity-all", "-o", out, PCB],
               capture_output=True)
d = json.load(open(out, encoding="utf-8"))
shorts = [x for x in d["violations"] if x["type"] == "shorting_items"]
check(not shorts and not d["schematic_parity"], f"kicad-cli DRC: shorts {len(shorts)}, parity {len(d['schematic_parity'])}")
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
