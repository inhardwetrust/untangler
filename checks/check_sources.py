# check_sources.py — the file reader and (if KiCad is up) the live reader give the same board.
#
# usage: check_sources.py [board.kicad_pcb]   (default: the test board, see test_board.py)
# The file is copied to a temp dir first; the user's file is never opened for writing.
# With a live KiCad on the same board, footprints, pads (positions, sizes, nets),
# netclasses and colors must agree; tracks and vias agree if the board is saved.

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_board import board_path, board_stem  # noqa: E402
from kicad.pcbfile import load_pcb                           # noqa: E402
from kicad.live import LiveError, load_live                  # noqa: E402

DEFAULT = board_path()
src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
tmp = tempfile.mkdtemp()
stem = os.path.splitext(os.path.basename(src))[0]
for ext in (".kicad_pcb", ".kicad_pro"):
    if os.path.isfile(os.path.splitext(src)[0] + ext):
        shutil.copy(os.path.splitext(src)[0] + ext, os.path.join(tmp, stem + ext))
fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)


f = load_pcb(os.path.join(tmp, stem + ".kicad_pcb"))
print(f"file: {len(f.footprints)} footprints, {sum(len(x.pads) for x in f.footprints.values())} pads, "
      f"{len(f.tracks)} tracks, {len(f.vias)} vias, {len(f.netclasses)} netclasses")
check(len(f.footprints) > 0, "no footprints")
check([L.name for L in f.layers][:4] == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"] and f.layers[0].user_name == "TOP",
      f"copper layers top to bottom with their names: {[L.label for L in f.layers][:4]}")
u6 = f.footprints.get("U6")
if u6:
    b8 = [p for p in u6.pads if p.number == "B8"]
    check(b8 and abs(b8[0].x - 212.75) < 1e-6 and abs(b8[0].y - 86.3) < 1e-6, f"U6.B8 position {b8}")
    check(f.netclass_of("/DDR3_DQ8") == "DDR_data1", f"DQ8 class {f.netclass_of('/DDR3_DQ8')}")
    check(f.netclasses["DDR_data1"].color == (40, 100, 220), f"DDR_data1 color {f.netclasses['DDR_data1'].color}")

try:
    live = load_live()
except LiveError as error:
    live = None
    print("live: skipped:", error)
if live is not None and live.name == f.name:
    print(f"live: {len(live.footprints)} footprints, {len(live.tracks)} tracks, {len(live.vias)} vias")
    check(set(live.footprints) == set(f.footprints), "footprint refs differ")
    worst = 0.0
    for ref, fp in f.footprints.items():
        lpads = live.footprints[ref].pads if ref in live.footprints else []
        for p in fp.pads:
            same = [q for q in lpads if q.number == p.number]      # numbers may repeat (shield pads)
            q = min(same, key=lambda q: abs(q.x - p.x) + abs(q.y - p.y)) if same else None
            if q is None:
                fails.append(f"{ref}.{p.number} missing live"); continue
            d = max(abs(p.x - q.x), abs(p.y - q.y))
            worst = max(worst, d)
            if d > 1e-4:
                fails.append(f"{ref}.{p.number} at {p.x:.4f},{p.y:.4f} file vs {q.x:.4f},{q.y:.4f} live")
            if abs(p.sx - q.sx) > 1e-4 or abs(p.sy - q.sy) > 1e-4:
                fails.append(f"{ref}.{p.number} size {p.sx}x{p.sy} vs {q.sx}x{q.sy}")
            if (p.angle - q.angle) % 180 > 1e-3 and (q.angle - p.angle) % 180 > 1e-3:
                fails.append(f"{ref}.{p.number} angle {p.angle} vs {q.angle}")
            if p.shape != q.shape:
                fails.append(f"{ref}.{p.number} shape {p.shape} vs {q.shape}")
    print(f"pad position: worst difference {worst:.6f} mm")
    nets = {p.net for fp in f.footprints.values() for p in fp.pads if p.net}
    bad = [n for n in nets if f.netclass_of(n) != live.netclass_of(n)]
    check(not bad, f"netclass differs for {bad[:5]}")
    for name, nc in f.netclasses.items():
        check(name in live.netclasses and live.netclasses[name].color == nc.color,
              f"netclass {name} color {nc.color} vs {live.netclasses.get(name)}")
    fl = [(L.name, L.user_name) for L in f.layers]
    ll = [(L.name, L.user_name) for L in live.layers]
    check(fl == ll, f"layers differ:\n  file {fl}\n  live {ll}")
    print("layers:", [L.label for L in live.layers][:6], "...", len(live.layers))
    print("live tracks/vias vs file (equal only if saved):", len(live.tracks), len(f.tracks), len(live.vias), len(f.vias))
elif live is not None:
    print(f"live: another board is open ({live.name}); comparison skipped")

shutil.rmtree(tmp, ignore_errors=True)
for x in fails[:20]:
    print("FAIL", x)
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
