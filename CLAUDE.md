# CLAUDE.md — Untangler

Context for Claude sessions. Read this first, then `DESIGN.md`.

Untangler ("интерактивный распутыватель") is a separate, project-independent
window. File > Open Project picks
any KiCad project; the tool keeps its data inside that project, in
`<project dir>/untangler/` (session.toml, ui.json). First use: the Zynq and
DDR3 of a 4-layer board. Pull a few footprints into a Sandbox, see the existing
copper and the connection lines in netclass colors, count crossings; later
draft lines, dumb swaps, and pushing the result back to KiCad.

## How we work

- The user writes in Russian: answer in Russian; code, comments, docs in
  English. Claude writes the code; the user is the UX consultant and the
  domain expert (KiCad, hardware).
- Discuss the architecture before big changes (DESIGN.md), then step by step.
- Validate numerically, never by eye: a check script per feature in
  `checks/`. Checks copy the user's board to a temp dir first and redirect
  the settings (`UNTANGLER_SETTINGS`); never write into the user's files
  from a check. The project's `untangler/session.toml` is written by the
  user's own window only.
- Screenshots only through `window.grab()`, never a screen grab.
- The tool knows nothing about Zynq/DDR rules; those come later as
  constraints (DESIGN.md "Plan" v3).
- Draft copper is 0.1 mm wide (the project's rule for drafts).

## Environment

- Windows 11. Own venv: `.venv` here (PySide6, numpy, kicad-python). Run
  with `.venv/Scripts/python.exe`.
- KiCad 9.0.8 with the IPC API enabled (Preferences -> Plugins). Live
  reading through `kipy` (`kicad/live.py`); the file reader
  (`kicad/pcbfile.py`) must give the same board (`checks/check_sources.py`).
- Git Bash turns arguments starting with `/` (net names like `/DDR3_DQ8`)
  into Windows paths: set `MSYS_NO_PATHCONV=1` before such commands.

## Layout and running

- `.venv/Scripts/python.exe main.py [PROJECT] [--file]` (no PROJECT: the last
  one; --file: never the live KiCad); `--screenshot out.png` renders once
  and quits. The board is live when KiCad has this project's board open.
- Checks (run all after a change): `checks/check_sources.py`,
  `checks/check_connections.py`, `checks/check_window.py [--keep DIR]`,
  `checks/check_paths.py` (selection, points, undo; real mouse events),
  `checks/check_ui.py` (the interface state per project, untangler/ui.json),
  `checks/check_folders.py` (Nets multi-select and subfolders),
  `checks/check_layers.py` (the Layers panel, virtual layers),
  `checks/check_props.py` (segment layers, vias, object selection, Properties),
  `checks/check_swaps.py` (pairs, local swaps, Apply to a project copy + kicad-cli DRC),
  `checks/check_vias.py` (suppressing KiCad vias),
  `checks/check_widths.py` (width classes: Defines tab, net classes, track widths),
  `checks/check_via_classes.py` (via classes: Default in Project, Defines, a point's via, real size),
  `checks/check_pairs.py` (diff pairs: tab, coupling zigzags, partner highlight),
  `checks/check_tunes.py` (length tuning: meander model, a segment's meander, length delta)
  (offscreen; with --keep it saves two screenshots).
- `model/` plain data, no Qt, no kipy: `board.py`, `connections.py`
  (MST lines, crossings), `session.py`.
- `kicad/` sources: `live.py`, `pcbfile.py`.
- `view/` `main_window.py`, `scope_tree.py` (Import scope + Sandbox folder),
  `sandbox_view.py` (QGraphicsView), `control.py` (control channel).
- Driving the open window: `tools/ui.py COMMAND name=value ...`
  (`status`, `screenshot path=...`, `pull`, `fit`, `zoom x0= y0= x1= y1=`,
  `lines [net=|netclass=]`, `crossings [net=]`, `describe`).

## Checks need a board

The checks run on copies of a real KiCad board: set `UNTANGLER_TEST_BOARD`
to a `.kicad_pcb` or write its path into `checks/test_board.txt` (this
machine's, not in git). Its `.kicad_pro` must lie beside it.
