# control.py
#
# The window's control channel: Claude (or a script) asks the open window
# what it shows; the user sees the same. Protocol and lock rules as
# customcst / myCad (their view/control.py), so the same kind of client works:
#   control.json beside the app settings (UNTANGLER_CONTROL overrides):
#     {"port": 51234, "token": "<random hex>", "pid": 1234}
#   request:  one JSON line {"token": ..., "command": "status", "args": {...}}
#   answer:   one JSON line {"ok": true, "result": ...} | {"ok": false, "error": "..."}
# 127.0.0.1 only; a wrong token is refused. The last window opened owns the
# file; closing removes it only if it is still its own.
#
# v0: read-only commands (no lock needed). `pull`, `fit` and `zoom` change
# only what the window shows, not the session or the board.

import hmac
import json
import os
import secrets

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QHostAddress, QTcpServer

from app_settings import settings_path

MAX_LINE = 1 << 20
APP = "untangler"
PROTOCOL = 1


def control_path():
    return os.environ.get("UNTANGLER_CONTROL") or os.path.join(os.path.dirname(settings_path()), "control.json")


class CommandError(Exception):
    """A command that cannot be done now: its text is the answer."""


class ControlServer(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.token = secrets.token_hex(16)
        self.path = control_path()
        self.server = QTcpServer(self)
        self.server.newConnection.connect(self._connected)
        self.error = ""
        if not self.server.listen(QHostAddress.LocalHost, 0):
            self.error = self.server.errorString()
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".part", "w", encoding="utf-8") as f:
                json.dump({"port": self.server.serverPort(), "token": self.token, "pid": os.getpid()}, f)
            os.replace(self.path + ".part", self.path)
        except OSError as error:
            self.error = str(error)

    def close(self):
        self.server.close()
        try:
            with open(self.path, encoding="utf-8") as f:
                mine = json.load(f).get("token") == self.token
        except (OSError, ValueError):
            return
        if mine:
            try:
                os.remove(self.path)
            except OSError:
                pass

    def _connected(self):
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.buffer = b""
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)

    def _read(self, socket):
        socket.buffer += bytes(socket.readAll())
        while b"\n" in socket.buffer:
            line, socket.buffer = socket.buffer.split(b"\n", 1)
            socket.write((json.dumps(self.answer(line), ensure_ascii=False) + "\n").encode("utf-8"))
            socket.flush()
        if len(socket.buffer) > MAX_LINE:
            socket.abort()

    def answer(self, line):
        try:
            request = json.loads(line)
            token, command = str(request.get("token", "")), str(request["command"])
            args = request.get("args") or {}
            if not isinstance(args, dict):
                raise TypeError
        except (ValueError, KeyError, AttributeError, TypeError):
            return {"ok": False, "error": "not a request: one JSON line with token, command, args"}
        if not hmac.compare_digest(token, self.token):
            return {"ok": False, "error": "wrong token"}
        handler = COMMANDS.get(command)
        if handler is None:
            return {"ok": False, "error": f"unknown command {command!r}; known: {', '.join(COMMANDS)}"}
        function, changes = handler
        if changes and not self.window.locked:
            return {"ok": False, "error": "not in control: the window is not locked"}
        try:
            return {"ok": True, "result": function(self.window, **args)}
        except CommandError as error:
            return {"ok": False, "error": str(error)}
        except TypeError as error:
            return {"ok": False, "error": f"{command}: {error}"}


# ---- commands: function(window, **args) -> JSON-able ----

def describe(window):
    """The app, the protocol version, each command with its help line."""
    return {"app": APP, "protocol": PROTOCOL,
            "commands": {n: {"changes": c, "help": (f.__doc__ or "").strip()} for n, (f, c) in COMMANDS.items()}}


def status(window):
    """Source, board counts, the sandbox (refs, eyes), hidden classes, the view box, crossings, the message."""
    b, s = window.board, window.session
    return {
        "app": APP, "project": window.project, "source": window.source, "error": window.error,
        "board": None if b is None else {"name": b.name, "source": b.source, "footprints": len(b.footprints),
                                         "tracks": len(b.tracks), "vias": len(b.vias)},
        "session": s.path, "sandbox": [{"ref": i.ref, "visible": i.visible} for i in s.sandbox],
        "nets": [{"name": i.ref, "visible": i.visible, "folder": i.folder} for i in s.nets],
        "layers": [{"name": l.ref, "visible": l.visible, "virtual": l.virtual, "color": l.color} for l in s.layers],
        "net_folders": [{"name": f.ref, "visible": f.visible} for f in s.net_folders],
        "selected": sorted(window.view.selected),
        "objects": [list(o) for o in sorted(window.view.objects)],
        "swaps": [list(x) for x in window.session.swaps],
        "hidden_classes": s.hidden_classes, "margin": s.margin,
        "copper_shown": window.view.show_copper, "lines_shown": window.view.show_lines,
        "view_box": window.view.visible_box(), "lines": len(window.lines),
        "crossings": _table(window), "locked": window.locked, "busy": {},
        "message": window.statusBar().currentMessage(),
    }


def _table(window):
    t = window.table
    return {"total": t["total"], "by_class": [[a, b, n] for (a, b), n in t["by_class"].items()]}


def screenshot(window, path):
    """window.grab() into a PNG at path (absolute)."""
    path = os.path.abspath(path)
    if not window.grab().save(path):
        raise CommandError(f"cannot write {path}")
    return path


def pull(window):
    """Re-read the board (live KiCad if it has this project open, else the file); the answer is status."""
    err = window.pull()
    if err:
        raise CommandError(err)
    return status(window)


def fit(window):
    """Frame the sandbox."""
    window.view.fit()
    return window.view.visible_box()


def zoom(window, x0, y0, x1, y1):
    """Show the box (mm, board coordinates)."""
    window.view.zoom_box(float(x0), float(y0), float(x1), float(y1))
    return window.view.visible_box()


def lines(window, net=None, netclass=None):
    """The connection lines drawn (optionally one net or one netclass): net, class, ends, pads."""
    out = []
    for l in window.lines:
        if (net and l.net != net) or (netclass and l.netclass != netclass):
            continue
        out.append({"net": l.net, "class": l.netclass, "a": l.a, "b": l.b,
                    "xy": [round(l.x0, 4), round(l.y0, 4), round(l.x1, 4), round(l.y1, 4)]})
    return out


def crossings(window, net=None):
    """Crossing table; with net: the nets that cross it, with counts."""
    if not net:
        return _table(window)
    count = {}
    for i, j in window.pairs:
        a, b = window.lines[i], window.lines[j]
        if a.net == net:
            count[b.net] = count.get(b.net, 0) + 1
        elif b.net == net:
            count[a.net] = count.get(a.net, 0) + 1
    return {"net": net, "total": sum(count.values()), "with": dict(sorted(count.items(), key=lambda kv: -kv[1]))}


COMMANDS = {
    "describe": (describe, False),
    "status": (status, False),
    "screenshot": (screenshot, False),
    "pull": (pull, False),
    "fit": (fit, False),
    "zoom": (zoom, False),
    "lines": (lines, False),
    "crossings": (crossings, False),
}
