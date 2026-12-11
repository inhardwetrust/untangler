# ui.py — talk to the open Untangler window through its control channel.
#
#   ui.py status
#   ui.py zoom x0=196 y0=80 x1=214 y1=90
#   ui.py screenshot path=C:/.../shot.png
#   ui.py crossings net=/DDR3_DQ8
# Values are read as JSON when they parse (numbers, true/false), else as text.
# Imports nothing of the app; reads control.json (UNTANGLER_CONTROL overrides).

import json
import os
import socket
import sys


def control_path():
    if os.environ.get("UNTANGLER_CONTROL"):
        return os.environ["UNTANGLER_CONTROL"]
    if os.environ.get("UNTANGLER_SETTINGS"):
        return os.path.join(os.path.dirname(os.environ["UNTANGLER_SETTINGS"]), "control.json")
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "untangler", "control.json")


def request(command, args=None, timeout=60):
    with open(control_path(), encoding="utf-8") as f:
        info = json.load(f)
    with socket.create_connection(("127.0.0.1", info["port"]), timeout=timeout) as s:
        s.sendall((json.dumps({"token": info["token"], "command": command, "args": args or {}}) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(1 << 16)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf)


def _value(v):
    try:
        return json.loads(v)
    except ValueError:
        return v


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__ if __doc__ else "ui.py COMMAND [name=value ...]")
    args = dict(a.split("=", 1) for a in sys.argv[2:])
    answer = request(sys.argv[1], {k: _value(v) for k, v in args.items()})
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(answer, indent=1, ensure_ascii=False))
    sys.exit(0 if answer.get("ok") else 1)
