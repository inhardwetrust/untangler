# check_vias.py — KiCad vias suppressed by a right click: grey, see-through; back again; saved.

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

from PySide6.QtCore import QPointF                  # noqa: E402
from PySide6.QtWidgets import QApplication          # noqa: E402

from model.session import Session                   # noqa: E402
from view.main_window import MainWindow             # noqa: E402
from view.sandbox_view import via_key               # noqa: E402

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
w.add_to_sandbox(["U1", "U6"]); app.processEvents()
v = w.view
check(len(v.via_items) > 50, f"KiCad vias drawn: {len(v.via_items)}")

# a via of U6 away from lines: the right click finds it
got = []
v.via_menu.disconnect()
v.via_menu.connect(lambda key, gp: got.append(key))
via, items = next(iter(sorted(v.via_items.values(), key=lambda t: (t[0].x, t[0].y))))
key = via_key(via)
v.zoom_box(via.x - 1, via.y - 1, via.x + 1, via.y + 1); app.processEvents()
v.right_click(QPointF(v.mapFromScene(QPointF(via.x, via.y))))
check(got == [key], f"a right click on the via asks for its menu ({got})")

m = w.via_menu(key)
texts = [a.text() for a in m.actions()]
check(texts[0].startswith("Via") and "Suppress via" in texts, f"menu: {texts}")
opacity0 = items[0].opacity()
next(a for a in m.actions() if a.text() == "Suppress via").trigger(); app.processEvents()
check(key in w.session.suppressed_vias and key in v.suppressed_vias and items[0].opacity() < opacity0,
      "suppressed: in the session, drawn see-through")
pen = items[0].pen() if hasattr(items[0], "pen") else None
col = (pen.color() if pen is not None and pen.style() != 0 else items[0].brush().color())
check(col.red() == col.green() == col.blue(), f"and grey ({col.red()}, {col.green()}, {col.blue()})")

s2 = Session.load(w.session.path)
check(key in s2.suppressed_vias and s2.suppressed_vias[key] == via.net, "saved in session.toml (with its net)")

w.pad_mode.setCurrentIndex(w.pad_mode.findData("copper")); app.processEvents()
_, items2 = v.via_items[key]
check(all(it.opacity() < 1 for it in items2), "copper colors: still suppressed")
w.pad_mode.setCurrentIndex(w.pad_mode.findData("net")); app.processEvents()

m = w.via_menu(key)
texts = [a.text() for a in m.actions()]
check("Unsuppress via" in texts and any(t.startswith("Unsuppress all vias (1)") for t in texts),
      f"menu now: {texts}")
next(a for a in m.actions() if a.text() == "Unsuppress via").trigger(); app.processEvents()
_, items3 = v.via_items[key]
check(key not in w.session.suppressed_vias and all(it.opacity() == 1 for it in items3), "unsuppressed: as before")

keys = list(v.via_items)[:3]
w.suppress_vias(keys, True); app.processEvents()
w.suppress_vias(list(w.session.suppressed_vias), False); app.processEvents()
check(not w.session.suppressed_vias, "Unsuppress all")

# pads connected to nothing in KiCad: see-through; a connected one: not
from view.sandbox_view import NC_OPACITY, Z_PAD, Z_PAD_TEXT, pad_path    # noqa: E402
def pad_opacity(p):
    its = [it for it in v.scene().items(pad_path(p).boundingRect()) if Z_PAD <= it.zValue() <= Z_PAD_TEXT]
    return min(it.opacity() for it in its), len(its)
u6 = {p.number: p for p in w.board.footprints["U6"].pads}
nc = [p for p in w.board.footprints["U6"].pads if p.net.startswith("unconnected-") or not p.net]
check(nc and v.nc_pads and all(pad_opacity(p)[0] == NC_OPACITY for p in nc), f"{len(nc)} NC pads of U6 see-through")
check(pad_opacity(u6["B8"])[0] == 1.0, "a connected pad (B8) not")
w.refresh(); app.processEvents()
check(all(pad_opacity(p)[0] == NC_OPACITY for p in nc), "still after a redraw")

w.close()
shutil.rmtree(tmp, ignore_errors=True)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
