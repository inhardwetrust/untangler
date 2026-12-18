# check_control.py — the control channel v1: read everything in numbers (state, routes,
# selection, net, pads, copper), edits only with "Claude edits" on, each one undo step,
# refused while the user drags, shown in the status bar; control.json written / removed.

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
os.environ.pop("UNTANGLER_CONTROL", None)

from PySide6.QtWidgets import QApplication          # noqa: E402

from model.meander import meander_added             # noqa: E402
from view.control import ControlServer, control_path, ding_path   # noqa: E402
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
w.add_to_sandbox(["U1", "U6"]); w.add_nets(["/DDR3_DQ8", "/DDR3_DQ9"]); app.processEvents()
c = ControlServer(w)
check(not c.error and os.path.exists(control_path()), "control.json written")
tok = json.load(open(control_path(), encoding="utf-8"))["token"]


def ask(command, **args):
    r = c.answer(json.dumps({"token": tok, "command": command, "args": args}).encode())
    app.processEvents()
    return r


check(not ask("status")["ok"] is False and ask("status")["result"]["edits_allowed"] is False, "edits off by default")
d = ask("describe")["result"]["commands"]
check({"routes", "selection", "state", "pads", "copper", "edit", "set_route"} <= set(d), "v1 commands listed")
st = ask("state")["result"]
check(st["track_width"] == w.session.track_width and "Default" in st["width_classes"] and "F.Cu" in st["copper_layers"],
      "state: settings, classes, layers")

l = next(l for l in w.lines if l.net == "/DDR3_DQ8")
a, b, key = l.a, l.b, l.key
# edits refused while off
r = ask("set_route", a=a, b=b, points=[[195, 70], [205, 70]], layers=["F.Cu"] * 3)
check(not r["ok"] and "Claude edits" in r["error"], f"edits refused while off: {r.get('error')}")
w.act_claude.setChecked(True)
n_undo = len(w.undo_stack)
r = ask("set_route", a=a, b=b, points=[[195, 70], [205, 70]], layers=["F.Cu"] * 3)
check(r["ok"] and [p["xy"] for p in r["result"]["points"][1:3]] == [[195, 70], [205, 70]]
      and len(w.undo_stack) == n_undo + 1, "set_route: one undo step")
check(w.statusBar().currentMessage().startswith("Claude: set_route"), "shown in the status bar")
check(any(i["key"] == key for i in ask("routes", net="/DDR3_DQ8")["result"]), "routes by net")

# edit: a meander + a width class + a via class, one undo step
w.session.add_width_class(); wc = w.session.width_class_names()[-1]
r = ask("edit", objects=[["seg", key, 1]], tune=[0.8, 0.4, 0], width=wc)
seg = r["result"][0]["segments"][1] if r["ok"] else {}
check(r["ok"] and seg.get("tune", {}).get("added") == round(meander_added(10, 0.8, 0.4), 4) and seg["width_class"] == wc,
      f"edit: meander and width {seg}")
check(abs(r["result"][0]["length"] - (r["result"][0]["straight"] + seg["tune"]["added"])) < 1e-3, "length = straight + meander")
check(ask("net", name="/DDR3_DQ8")["result"]["length"] == round(w.net_stats("/DDR3_DQ8")[0], 4), "net length")
r = ask("edit", objects=[["seg", key, 1]], tune=[0, 0.4, 0])
check(not r["ok"], "a bad meander refused")
r = ask("edit", objects=[["seg", key, 1]], width="nope")
check(not r["ok"] and "no width class" in r["error"], "an unknown width class refused")

# select = "here"; the user's selection read back
r = ask("select", objects=[["seg", key, 1]])
check(r["ok"] and r["result"]["objects"][0]["key"] == key and r["result"]["nets"] == ["/DDR3_DQ8"], "select / selection")
w.view.set_selection(["/DDR3_DQ9"], []); app.processEvents()
check(ask("selection")["result"]["nets"] == ["/DDR3_DQ9"], "the user's own selection read")

# undo through the channel
before = len(w.undo_stack)
check(ask("undo")["ok"] and len(w.undo_stack) == before - 1 and not w.lines[w.view.index[key]].seg_tunes()[1], "undo")
# busy while dragging
w.view._drag = [0, 1, False]
r = ask("edit", objects=[["seg", key, 1]], tune=True)
check(not r["ok"] and "busy" in r["error"], "refused while the user drags")
w.view._drag = None

# Nets subfolders: created on the fly, nets moved (and brought in), unknown nets refused, deleted
r = ask("move_nets", nets=["/DDR3_DQ8", "/DDR3_DQ10"], folder="Byte 1")
check(r["ok"] and r["result"]["Byte 1"] == ["/DDR3_DQ8", "/DDR3_DQ10"] and r["result"][""] == ["/DDR3_DQ9"]
      and w.session.folder_names() == ["Byte 1"], f"move_nets: folder made, nets in {r.get('result')}")
check(w.netpick.keys("Byte 1") == ["/DDR3_DQ8", "/DDR3_DQ10"], "the Nets panel shows the folder")
r = ask("fold", folders=["Byte 1", "Others"])
check(r["ok"] and set(r["result"]) == {"Byte 1", "Others"} and not w.netpick.folders["Byte 1"].isExpanded()
      and set(ask("status")["result"]["folded"]["nets"]) == {"Byte 1", "Others"}, f"fold: folded, in status {r.get('result')}")
w.act_claude.setChecked(False)
r = ask("fold", folders="Byte 1", folded=False)
check(r["ok"] and r["result"] == ["Others"] and w.netpick.folders["Byte 1"].isExpanded(), "unfold (allowed with edits off)")
w.act_claude.setChecked(True)
check(ask("fold", panel="layers", folders=["Work layers"])["result"] == ["Work layers"], "fold in the Layers panel")
check(not ask("fold", folders=["nope"])["ok"] and not ask("fold", panel="x", folders=[])["ok"], "unknown folder / panel refused")
w.save_ui()
ui = json.load(open(os.path.join(tmp, "untangler", "ui.json"), encoding="utf-8"))
check("others" in ui["folded"]["nets"] and "sandbox" in ui["folded"]["layers"], "folding saved in ui.json")
r = ask("beep", text="done")
check(r["ok"] and w.statusBar().currentMessage() == "Claude: done" and os.path.getsize(ding_path()) > 10000,
      "beep: a status line, the sound written")
check(ask("beep")["ok"], "beep again")
r = ask("move_nets", nets=["/DDR3_DQ10"], folder="")
check(r["ok"] and r["result"]["Byte 1"] == ["/DDR3_DQ8"] and "/DDR3_DQ10" in r["result"][""], "move_nets back to the Sandbox")
r = ask("move_nets", nets=["/NO_SUCH_NET"], folder="Byte 1")
check(not r["ok"] and "no such nets" in r["error"] and not w.session.net_folder.has("/NO_SUCH_NET"), "unknown net refused")
r = ask("delete_net_folder", name="Byte 1")
check(r["ok"] and w.session.folder_names() == [] and "/DDR3_DQ8" in r["result"][""], "delete_net_folder: nets stay")
check(not ask("delete_net_folder", name="Byte 1")["ok"], "deleting a missing folder refused")

# pads / copper
p = ask("pads", net="/DDR3_DQ8")["result"]
check(len(p) == 2 and {x["ref"] for x in p} == {"U1", "U6"}, "pads of a net")
cu = ask("copper", x0=150, y0=50, x1=250, y1=120)["result"]
check(isinstance(cu["tracks"], list) and isinstance(cu["vias"], list), f"copper in a box: {len(cu['tracks'])} tracks")
check(ask("note", text="hi")["ok"] and w.statusBar().currentMessage() == "Claude: hi", "note")
check(not c.answer(json.dumps({"token": "x", "command": "status"}).encode())["ok"], "a wrong token refused")

c.close()
check(not os.path.exists(control_path()), "control.json removed")
w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
