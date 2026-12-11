# check_connections.py — connection lines (MST) and crossings on synthetic boards.

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from model.board import Board, Footprint, NetClass, Pad          # noqa: E402
from model.connections import connection_lines, crossing_pairs, crossing_table   # noqa: E402

fails = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(cond, text):
    if not cond:
        fails.append(text)
    print(("ok   " if cond else "FAIL ") + text)


def pad(ref, n, x, y, net):
    return Pad(ref, n, x, y, 0.4, 0.4, 0, "circle", ("F.Cu",), net)


b = Board(netclasses={"Default": NetClass("Default"), "D": NetClass("D", (1, 2, 3))}, net_class={"a": "D", "b": "D"})
b.footprints["A"] = Footprint("A", "", 0, 0, 0, "F", [pad("A", "1", 0, 0, "a"), pad("A", "2", 0, 1, "b"),
                                                       pad("A", "3", 0, 2, "c"), pad("A", "4", 0, 3, "unconnected-x")])
b.footprints["B"] = Footprint("B", "", 10, 0, 0, "F", [pad("B", "1", 10, 1, "a"), pad("B", "2", 10, 0, "b"),
                                                        pad("B", "3", 10, 2, "c"), pad("B", "4", 10, 3, "c")])
L = connection_lines(b, ["A", "B"])
check(len(L) == 4, f"4 lines (a, b, c twice; unconnected skipped): {len(L)}")
check(sorted(l.net for l in L) == ["a", "b", "c", "c"], "nets")
c = [l for l in L if l.net == "c"]
check(sorted(round(((l.x1 - l.x0) ** 2 + (l.y1 - l.y0) ** 2) ** .5, 6) for l in c) == [1.0, 10.0],
      "c: MST = 10 + 1 (not 10 + 10.05)")
P = crossing_pairs(L)
check(len(P) == 1 and {L[P[0][0]].net, L[P[0][1]].net} == {"a", "b"}, f"only a x b cross: {P}")
t = crossing_table(L, P)
check(t["total"] == 1 and t["by_class"] == {("D", "D"): 1}, f"table {t}")
# a shared end and collinear touching do not count; same net does not count
b2 = Board()
b2.footprints["A"] = Footprint("A", "", 0, 0, 0, "F", [pad("A", "1", 0, 0, "x"), pad("A", "2", 0, 0.0, "y")])
b2.footprints["B"] = Footprint("B", "", 0, 0, 0, "F", [pad("B", "1", 5, 5, "x"), pad("B", "2", 5, -5, "y")])
check(crossing_pairs(connection_lines(b2, ["A", "B"])) == [], "lines from one point do not cross")
check(connection_lines(b, ["A"]) == [] or all(l.a.startswith("A") for l in connection_lines(b, ["A"])),
      "one footprint: only its own same-net pads")
print("OK" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
