# check_folders.py — Nets: multi-select, subfolders (new / move / drop / eye / rename / delete), saved.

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

from PySide6.QtWidgets import QApplication          # noqa: E402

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


app = QApplication.instance() or QApplication([])
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.show(); app.processEvents()
answers = []
w.ask_text = lambda title, label, text="": answers.pop(0) if answers else None
w.add_to_sandbox(["U1", "U6"])
byte1 = [f"/DDR3_DQ{i}" for i in range(8, 16)]
byte0 = [f"/DDR3_DQ{i}" for i in range(0, 8)]
w.add_nets(byte0 + byte1 + ["/DDR3_A0"]); app.processEvents()
P = w.netpick


def rows(keys):
    return [it for it in P._all() if it.data(0, 0x0100 + 1) in keys]


# multi-select in the tree selects all in the view
for it in rows(byte1[:3]):
    it.setSelected(True)
app.processEvents()
check(w.view.selected == set(byte1[:3]), f"three nets selected in Nets -> in the view: {sorted(w.view.selected)}")
thick = {w.lines[k].net for k, g in enumerate(w.view.line_items) if g.items and g.items[0].pen().widthF() == 3}
check(thick == set(byte1[:3]), "their lines drawn thick")
P.tree.clearSelection(); app.processEvents()
check(w.view.selected == set(), "clearing the tree selection clears the view")

# new folder with the selected nets, via the menu's request
answers.append("byte 1")
P.new_folder_requested.emit(byte1)
check(w.session.folder_names() == ["byte 1"] and all(n.folder == "byte 1" for n in w.session.nets if n.ref in byte1),
      "New folder 'byte 1' holds byte 1")
check(sorted(P.keys("byte 1")) == sorted(byte1) and len(P.keys("sandbox")) == 17, "tree: folder rows, Sandbox counts all")
answers.append("byte 1")
P.new_folder_requested.emit([])
check(w.session.folder_names() == ["byte 1"], "a duplicate folder name is refused")
answers.append("byte 0")
P.new_folder_requested.emit([])
check(w.session.folder_names() == ["byte 1", "byte 0"], "empty folder 'byte 0' made")

# drop: byte 0 nets from the Sandbox onto the folder row; A1 from Others onto it too
P.select_keys(byte0); P._dropped(P.folders["byte 0"])
check(sorted(P.keys("byte 0")) == sorted(byte0), "drag & drop moves byte 0 into its folder")
P.select_keys(["/DDR3_A1"]); P._dropped(P.folders["byte 0"])
check("/DDR3_A1" in P.keys("byte 0") and w.session.net_folder.has("/DDR3_A1"), "a drop from Others onto a folder adds into it")
P.select_keys(["/DDR3_A1"]); P._dropped(P.others)
check(not w.session.net_folder.has("/DDR3_A1") and "/DDR3_A1" in P.keys("others"), "a drop onto Others removes")
P.select_keys(["/DDR3_DQ0"]); P._dropped(P.sandbox)
check(dict((n.ref, n.folder) for n in w.session.nets)["/DDR3_DQ0"] == "", "a drop onto Sandbox moves to its root")
P.move_requested.emit(["/DDR3_DQ0"], "byte 0")

# a folder row selects its nets
P.select_keys([]); P.folders["byte 1"].setSelected(True); app.processEvents()
check(w.view.selected == set(byte1), "selecting the folder row selects its nets")

# folder eye
lines_before = len(w.lines)
P.folder_visibility_requested.emit("byte 1", False); app.processEvents()
check(not any(l.net in byte1 for l in w.lines) and len(w.lines) == lines_before - 8, "folder eye hides its 8 nets")
check(all(n.visible for n in w.session.nets), "the nets' own eyes are untouched")
P.folder_visibility_requested.emit("byte 1", True); app.processEvents()
check(len(w.lines) == lines_before, "folder eye shows them again")

# fold a subfolder; rename keeps nets and the fold
P.folders["byte 0"].setExpanded(False); app.processEvents()
answers.append("byte zero")
P.rename_folder_requested.emit("byte 0")
check(w.session.folder_names() == ["byte 1", "byte zero"] and sorted(P.keys("byte zero")) == sorted(byte0),
      "rename keeps the nets")
check(not P.folders["byte zero"].isExpanded() and "folder:byte zero" in P.folded(), "rename keeps the fold")

# saved and read back (session + ui)
w.close(); app.processEvents()
s = Session.load(Session.path_for(tmp))
check([f.ref for f in s.net_folders] == ["byte 1", "byte zero"] and
      sorted(n.ref for n in s.nets if n.folder == "byte 1") == sorted(byte1), "session.toml keeps folders and membership")
ui = json.load(open(os.path.join(tmp, "untangler", "ui.json"), encoding="utf-8"))
check("folder:byte zero" in ui["folded"]["nets"], "ui.json keeps the folded subfolder")
w = MainWindow(os.path.join(tmp, "b.kicad_pro"), use_live=False)
w.ask_text = lambda *a, **k: None
app.processEvents()
check(not w.netpick.folders["byte zero"].isExpanded() and w.netpick.folders["byte 1"].isExpanded(), "folds back after reopen")

# delete a folder: its nets stay in the Sandbox root
w.netpick.delete_folder_requested.emit("byte 1")
check(w.session.folder_names() == ["byte zero"] and all(n.folder == "" for n in w.session.nets if n.ref in byte1)
      and all(w.session.net_folder.has(n) for n in byte1), "delete folder: nets back in the Sandbox root")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
