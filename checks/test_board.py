# test_board.py — which KiCad board the checks run on (a copy of it, never the board itself).
#
# Set UNTANGLER_TEST_BOARD to a .kicad_pcb, or write its path into
# checks/test_board.txt (one line; not in git: it is this machine's).
# The board's .kicad_pro must lie beside it.

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def board_path():
    p = os.environ.get("UNTANGLER_TEST_BOARD", "").strip()
    if not p:
        try:
            with open(os.path.join(HERE, "test_board.txt"), encoding="utf-8") as f:
                p = f.read().strip()
        except OSError:
            p = ""
    if not p or not os.path.isfile(p):
        sys.exit("no test board: set UNTANGLER_TEST_BOARD or write a .kicad_pcb path into checks/test_board.txt")
    return p


def board_stem():
    """The board path without .kicad_pcb (the checks copy <stem>.kicad_pcb and <stem>.kicad_pro)."""
    return os.path.splitext(board_path())[0]
