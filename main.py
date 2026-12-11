# main.py — Untangler, independent of any project.
#
#   main.py                      the last project (File > Open Project... otherwise)
#   main.py PROJECT              a .kicad_pro, its folder or its .kicad_pcb
#   --file                       do not use the live KiCad: read the board file
#   --screenshot out.png         render once, save, quit (no control channel)
#   --no-control                 no control channel

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QTimer                   # noqa: E402
from PySide6.QtWidgets import QApplication          # noqa: E402

from view.control import ControlServer              # noqa: E402
from view.main_window import MainWindow             # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Untangler")
    ap.add_argument("project", nargs="?", help="a .kicad_pro, its folder or its .kicad_pcb")
    ap.add_argument("--file", action="store_true", help="never the live KiCad: the board file")
    ap.add_argument("--screenshot")
    ap.add_argument("--no-control", action="store_true")
    a = ap.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    w = MainWindow(os.path.abspath(a.project) if a.project else None, use_live=not a.file)
    w.show()
    if a.screenshot:
        def shot():
            w.view.fit()
            w.grab().save(os.path.abspath(a.screenshot))
            w.close()
        QTimer.singleShot(300, shot)
        return app.exec()
    if not a.no_control:
        w.control = ControlServer(w)
        if w.control.error:
            w.statusBar().showMessage(f"control channel off: {w.control.error}")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
