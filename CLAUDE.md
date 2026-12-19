# CLAUDE.md — Untangler

Context for Claude sessions. Read this first, then `DESIGN.md`; `ANALYSIS.md`
holds the ideas for routing quality measures (not built yet).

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
  `checks/check_tunes.py` (length tuning: meander model, a segment's meander, length delta),
  `checks/check_control.py` (the control channel: reads in numbers, edits, undo, busy),
  `checks/check_pair_tunes.py` (pairs and their meander: link, centre line, broken, suppress, re-pair, unpair),
  `checks/check_pair_mode.py` (pairs: alignment, mitred chains, pads, twin drags (real mouse), old pairs kept),
  `checks/check_tune_box.py` (the meander's area against the drawn copper),
  `checks/check_tune_bias.py` (bias: one-sided / uneven meanders, single and pair),
  `checks/check_tune_orient.py` (orientation along / orthogonal, single and pair),
  `checks/check_branches.py` (branch points J: trunk edits carry the branch, unbranch, toml, control),
  `checks/check_corners.py` (rounded corners: the arc, room, via, undo, toml, control, meander joints),
  `checks/check_pad_clearance.py` (pad clearance: pad / footprint / class / minimum, shown near the selection)
  (offscreen; with --keep it saves two screenshots).
- `model/` plain data, no Qt, no kipy: `board.py`, `connections.py`
  (MST lines, crossings), `session.py`.
- `kicad/` sources: `live.py`, `pcbfile.py`.
- `view/` `main_window.py`, `scope_tree.py` (Import scope + Sandbox folder),
  `sandbox_view.py` (QGraphicsView), `control.py` (control channel).
- Driving the open window: `tools/ui.py COMMAND name=value ...`, see
  "Working together in the live window" below.

## Checks need a board

The checks run on copies of a real KiCad board: set `UNTANGLER_TEST_BOARD`
to a `.kicad_pcb` or write its path into `checks/test_board.txt` (this
machine's, not in git). Its `.kicad_pro` must lie beside it.

## Working together in the live window

The user works in their window; Claude works in the same window through
the control channel (`view/control.py`, client `tools/ui.py`). There is no
second copy of the data: the window owns session.toml, Claude's edits go
through it (one undo step each, saved like the user's own, shown in the
status bar as "Claude: ..."). Never write the project's session.toml
directly while the window runs.

- `ui.py COMMAND name=value ...`; values are JSON when they parse
  (`objects='[["seg","U1.E2|U6.D7",1]]'`). Set `MSYS_NO_PATHCONV=1` for
  net names starting with `/`. `ui.py describe` lists every command with
  its help line. No control.json: the window is not running (ask the user).
- "Here" / "this" = the user's selection: start with `selection`.
- Read (always allowed), all in mm, board coordinates, y down:
  - `state`: track width, via / tune defaults, width and via classes
    (Default included), nets' width classes, diff pairs, copper layers;
  - `routes [net=|netclass=|key=]`: every line in full: points (0 = pad a,
    last = pad b; kind, via class and size) and segments (layer, width
    class and mm, length, straight length, meander and what it adds);
  - `selection`, `net name=` (length with meanders, by layer, vias, width
    class, pair), `pads [ref=|net=|box]` (with `clearance`, `clearance_from`), `copper x0= y0= x1= y1=` (KiCad's
    tracks and vias there), `crossings [net=]`, `status`;
  - `screenshot path=` (the user's window as it is), `zoom`, `fit`,
    `note text=` (a status bar line for the user),
    `fold folders= [panel=nets|scope|layers folded=false]` (fold / unfold
    a panel's folders: subfolder names or the roots' titles, "Sandbox",
    "Others", "Work layers"; `status` gives `folded`; saved in ui.json),
    `beep [text=]` (a soft ding, and a status line: call it once when a
    whole operation is done, so the user hears it is finished).
- Edit (only while the toolbar's "Claude edits" is on; the user decides;
  refused while the user drags: wait, retry):
  - `select nets= objects=` (show the user what is meant),
  - `set_route a= b= points= [layers= widths= vias= tunes= corners=]` (a
    line's whole route from pad a; corners: per point, pads included, mm,
    0 = square),
  - `edit objects= [layer= width= via= tune= tune_off= paired= orientation= x= y= corner=]` (several
    properties, one undo step; tune: `[amplitude, spacing, corner %
    (, bias %)]` (on a pair's half: the link's; bias: the wave's middle
    off the segment, % of A/2, + to the first leg's side, +-100 one-sided;
    left out: kept; a pair with no meander: turned on), true = a meander
    with the Project's default (a paired segment: the pair's, on both),
    false = none (a pair stays paired), "pair" = paired + the pair's
    meander at once; paired: true = the two given segments (P and N of one
    diff pair) become a pair, aligned (their own meanders go), false =
    unpaired (its meander goes; `pair_mode` is the old name); tune_off:
    true = suppressed (straight, kept); orientation: "along" (the
    segment) / "orthogonal" (the horizontal or the vertical, the larger of
    |dx|, |dy|; does not fit while the ends are farther apart across than
    the amplitude); a point moved through `edit` does
    not take its twin: move both lines with `set_route`); `routes` shows a
    segment's tune kind, meander, orientation, status, link, partner, skew, paired,
    bias, box (the meander's copper area: along,
    across, corners, bounds; clearance not included: check neighbours
    against bounds + clearance before turning a meander on),
  - rounded corners (off by default; model/corners.py): `edit
    objects=[["pt", key, i]] corner=true` (the Project's `corner_radius`) /
    a radius in mm / false; `round_meander_joints` (every point where a
    meander meets the next segment, on the selected nets or all lines);
    `pref name=corner_radius value=`; `routes` gives a rounded point's
    `corner` (radius, applied: what fits, arc [start, mid, end] as KiCad
    stores an arc, status: why not drawn), and with `drawn=true` each
    segment's polyline as drawn (meander, arc halves): what to export;
  - `branch line= trunk= x= y=` (line, a key, becomes a branch of trunk
    at J, a trunk point; they share a pad), `unbranch line=`,
    `branch_overlaps` (all lines that run from a pad over another line's
    points); `routes` gives a line's `branch` (trunk, j, at, shared_pad,
    along: the segments that are the trunk's) and a trunk's `junctions`;
  - `net_width_class nets= name=`, `add_nets names=`, `pref name= value=`,
  - `move_nets nets= folder=` (into a Nets subfolder, made if new; "" = the
    Sandbox itself; nets not in the sandbox are brought in),
    `delete_net_folder name=` (its nets stay); folders are no undo step,
    `undo`, `redo`.
- After an edit: read the numbers back (`routes` / `net`), then a
  `screenshot` to look; tell the user what changed (they can Ctrl+Z it);
  the last request of the whole operation: `beep`.
- Several requests: a Python script is easier than many ui.py calls:
  `sys.path.insert(0, "tools"); from ui import request`, then
  `request("routes", {"key": key})["result"]` and so on (answers are
  `{"ok": ..., "result" | "error": ...}`).
- `set_route` traps:
  - `points` are the points between the pads only; in `routes` point 0 is
    pad a, so route point i is `points[i - 1]`;
  - `layers` / `widths` / `tunes` (per segment) and `vias` / `corners` (per point, pads
    included): left out (or null), each is kept while the number of points
    stays; given, it must be the whole list: a short list leaves the rest
    empty, so other segments lose their meanders / widths. Build it from
    `routes` and change only the entry meant. `tunes` entries: null,
    `[a, s, corner (, off (, bias (, orthogonal)))]`, or a pair meander's
    link id (`routes` tune.link, e.g. "PM1"): the segment stays that pair's
    half, so a paired line can take a new point count (unknown links and a
    count other than the segments' are refused);
  - `edit x= y=` gives every picked point the same value: to move a
    segment (both ends, a via with them) use `set_route`;
  - a branch line (`routes` branch): only its points after J count, the
    part before J is the trunk's whatever is sent; to move the shared run
    or J itself, `set_route` the trunk (J follows: same point count keeps
    J's index).
- Recipes (one undo step each):
  - move a segment by dx: `routes key=`, add dx to points i and i + 1 of
    segment i (not a pad: ends 0 and last stay), `set_route` with the
    new points (the rest left out: kept);
  - change a meander: `edit objects=[["seg", key, i]] tune=[a, s, corner]`
    (one segment), or the whole `tunes` list in `set_route` together with
    a move;
  - match a length: `net name=` for each net, then raise the meander's
    amplitude (the added length grows with it, about steps x amplitude
    when square) and read `net` again until it fits.

