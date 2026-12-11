# app_settings.py
#
# Settings of the application itself (not of a project): a small JSON file,
#   Windows: %APPDATA%\untangler\settings.json   (else ~/.config/untangler/)
# or the path in UNTANGLER_SETTINGS (checks redirect it there).
#   {"window": {"x":..,"y":..,"width":..,"height":..,"maximized":..}, "splitter": [w0, w1],
#    "last_source": "live" | "C:/.../board.kicad_pcb"}
# A missing or damaged file gives the defaults; unknown keys are kept.

import json
import os


def settings_path():
    override = os.environ.get("UNTANGLER_SETTINGS")
    if override:
        return override
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "untangler", "settings.json")


def load():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data):
    path = settings_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    except OSError as error:
        return f"{path}: {error}"
    return ""
