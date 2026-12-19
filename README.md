# Untangler

An interactive sandbox for the topology of dense connections on a KiCad board: a
BGA to a DDR3 chip, a connector to an FPGA bank. You pull a few parts into the
sandbox and see their nets as straight lines pad to pad. You bend the lines,
put segments on layers, add vias, try pin swaps and count crossings. Then you
tune lengths with meanders, couple diff pairs and send the pin swaps back to
KiCad.

![The untangler on a Zynq + DDR3 board](docs/img/01.png)

It is not a router and not a DRC. KiCad stays the source of truth: the board,
the netclasses and their colors are read from it, and the final copper and the
strict DRC are done in KiCad.

## The idea: elastic editing — edit nets, not tracks

A router draws a track from A to B. Here a net's connection line *is* the path
from A to B from the start, and the work is to describe it. We call this
**elastic editing**: a line is an elastic band fixed at its two pads. It never
breaks and is never unrouted. You pull a point and the band stretches after
it; you drag a segment and both of its neighbours follow. Then you add points,
give segments a layer and a width, and a via appears where the layer changes.
Meanders go on segments. The crossings count says how good the topology is.

Everything is per line: a line is pad to pad, taken from the minimum spanning
tree of the net's pads, like KiCad's ratsnest. The session keeps each line's
points under the pad pair, so they survive hiding a net or a footprint.

| Before: KiCad's straight lines | After: the same nets routed in the sandbox |
|---|---|
| ![Straight lines, crossings counted](docs/img/ratsnest.png) | ![Routed](docs/img/overview.png) |

## Running

Windows, Python 3.11+, KiCad 9 (the IPC API: Preferences > Plugins > Enable
KiCad API, for the live board).

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py [PROJECT.kicad_pro] [--file]
```

- No project given: the last one opens. File > Open Project picks another.
- **Board source:** the live board through the API when KiCad's PCB editor has
  this project open, else the `.kicad_pcb` file. `--file` never uses the live
  board. Pull re-reads it.
- **Data:** the tool keeps its data inside the project, in `<project>/untangler/`:
  - `session.toml` — text, diffable: the sandbox, the routes, swaps, pairs,
    meanders, classes;
  - `ui.json` — the window as you left it.

## Features

### Sandbox: parts and nets

- **Import scope:** footprints. Right click > Add to Sandbox. Each item has an
  eye: hide it without removing it.
- **Nets:** the nets to draw, in folders with their own eyes; Ctrl / Shift
  pick several. A net with no pad on a sandbox part is grey.
- **Net classes:** show / hide lines by class, in the project's netclass
  colors.
- **Layers** (floating panel): the Work layers with eyes, and virtual layers
  of your own for drafts.
- **Copper:** the existing KiCad tracks and vias around the sandbox are shown
  for reference. A KiCad via can be suppressed (greyed out) with a right click.
- **Board outline:** the board's Edge.Cuts shapes, as a thin grey line, so you
  see how much room is left to the edge.
- **Pad clearance:** a dashed outline around a KiCad pad at its copper
  clearance, shown only where you work, so a connector or a BGA does not turn
  into a mess: around the other nets' pads near a selected line (on a layer
  they share), at the larger of the pad's and the line's clearance, as KiCad
  takes the two; and around a picked pad. The clearance is KiCad's: the pad's
  own override, else its footprint's, else its net class's, never under the
  board's minimum. Custom rules (`.kicad_dru`) are not read: DRC has the last word.

### Lines: points, layers, vias

![Editing a line](docs/img/edit_line.png)

- **Points** (elastic editing: the line stays connected whatever you do):
  - double click on a line adds a point; double click on a point removes it;
  - drag a point to move it; its two segments stretch after it;
  - drag a segment to move it parallel (both ends go; at a pad a new point is
    made).
- **Segment layer:** set it in the right-click menu or in Properties. A
  segment with a layer is drawn as a track at its real width in the layer's
  color.
- **Vias:** a via appears by itself where two segments are on different
  layers, or where a segment leaves a pad on a layer the pad is not on. It is
  drawn at its real size, with its clearance circle.
- **Selection:** click a point or a segment; Ctrl+click adds more.
  Properties shows and edits what is picked: net, pads with their pin names,
  layer, width, length, meander.
- **Rounded corners:** a point's corner can be an arc, as KiCad's arc tracks.
  Off by default (lines usually turn at 45° anyway); turn it on where you see
  a sharp turn: point menu > Round, then tune the radius in Properties
  (Corner radius). A new rounded corner gets the Project tab's radius.
  - The arc fits the room it has: a plain segment's length (half, when both
    of its ends are rounded) or a meander's lead, so the exit from a meander
    into the next segment can be rounded.
  - Edit > **Round meander joints** rounds every point where a meander
    meets the next segment, on the picked nets or on all lines.
  - Not on a via, a pad, a branch point J or a diff pair's point (single
    lines only, for now): the radius is kept, Properties says why.
  - The length counts the arcs.
- **Undo / redo:** Ctrl+Z / Ctrl+Y; every edit is one step.

| Point menu: via class | Segment menu of a picked pair: swaps, meander |
|---|---|
| ![Point menu](docs/img/menu_point.png) | ![Swap menu](docs/img/menu_swap.png) |

### Widths and via classes

- **Width classes** (Defines tab): for example Default 0.15 and Neck 0.1.
  Each net, or a single segment, can take a class. A neck-down under the BGA
  is just a few segments with Neck.
- **Via classes:** diameter, hole and clearance. Default is in the Project
  tab, others in Defines. A point can take its own class.

| Project | Defines | Diff pairs |
|---|---|---|
| ![Project tab](docs/img/tab_project.png) | ![Defines tab](docs/img/tab_defines.png) | ![Diff pairs tab](docs/img/tab_pairs.png) |

### Length tuning: meanders

![A meander on one segment](docs/img/meander.png)

- **A meander** on a segment adds length. Properties sets:
  - amplitude, spacing, corner (round to square);
  - **bias** — the wave off the segment's center line, up to one-sided;
  - **orientation** — along the segment, or orthogonal (horizontal /
    vertical) for a slanted one.
- **Length:** Properties shows the added length; the net's length counts it.
- **Area:** the meander's copper area is shown, to check the neighbours'
  clearance before it goes on.
- **Suppress:** draws the meander straight but keeps it, to compare.
- **Does not fit:** a meander that cannot be built is marked red, with the
  reason.

### Diff pairs

![A pair meander on DQS0](docs/img/pair_meander.png)

- **Diff pairs tab:** the pairs (P, N, gap). "Find _P / _N" fills them from
  the net names.
- **Coupled runs:** where P and N run within gap + tolerance, a white zigzag
  marks it. A picked net highlights its partner.
- **Pair:** two segments, one of each net, become a pair. They are aligned,
  move together, and carry one **pair meander**, the same shape on both
  halves.

### Branches (J)

![A tail branching off its trunk at J](docs/img/branch.png)

A termination tail leaves its trunk in the middle (the address bus: U1 → U6,
then U6 → the resistor pack). As two pad-to-pad lines, the shared part would
be stored twice, and editing one line would split them into a loop.

- **What a branch does:** the tail's part from the shared pad to J *is* the
  trunk's copper.
  - It is drawn and counted once.
  - J is a magenta diamond on the trunk.
  - J follows when the trunk is edited.
  - If J disappears from the trunk, the branch is dropped and the tail keeps
    its route.
- **Making branches:**
  - Edit > Branch overlapping lines (J) makes every such pair at once;
  - right click on a trunk point > Branch … from here (J) makes one;
  - right click on the J or on a branch segment > Unbranch removes it.

![Point menu on a J](docs/img/menu_branch.png)

### Pin swaps

- **Pick a pair:** Shift+click segments of two nets. Their menu offers "Swap at
  U6: E3 ↔ H3", and "… and reset" to straighten both nets after it.
- **Local first:** the session keeps the swap. The swapped pads get an orange
  ring, the lines keep their points.
- **Apply swaps to KiCad (N):**
  - exchanges the two pins' labels in the schematic, while it is closed in
    KiCad; flat schematics only;
  - gives the copper on the pads the new net, through the API or the file;
    then press F8 in the board.
  - Backups and a journal are written.
- **Discard swaps:** drops all local swaps.

### Pads and numbers

![Pad text](docs/img/pad_text.png)

- **Pad text:** as in KiCad, the number and the net, once the pads are big
  enough on screen.
- **Pads:** in their net class colors, or in their copper layer's colors.
- **Numbers:** lines, crossings in total and per pair of net classes, so a
  swap or a reroute shows at once whether it helped.

![Numbers](docs/img/numbers.png)

### Control channel: an AI assistant in the window

How to use it day to day: [How to work with an AI assistant](#how-to-work-with-an-ai-assistant).

You and the assistant work in the same window on the same data. There is no
second copy to merge.

- **The channel:** the window listens on 127.0.0.1 (a random port and token in
  `%APPDATA%\untangler\control.json`). An assistant such as Claude Code can:
  - **read** everything in numbers: routes point by point, lengths, copper,
    pads, crossings, your selection ("here" is what you picked), screenshots;
  - **show** without changing the design, always allowed: select nets, zoom,
    write a line in the status bar, fold and unfold the folders of the Nets,
    Import scope and Layers panels (`fold`; saved in `ui.json` like your own
    clicks);
  - **edit** while the toolbar's **Claude edits** is on: set a route, a layer,
    a width, a meander, pair segments, branch lines, bring nets in and sort
    them into Nets folders (`move_nets`, `delete_net_folder`).
- **The ding:** when the assistant has finished a task it rings a soft short
  bell (`beep`) and writes what it did in the status bar, so you know you can
  look. The sound is a generated `ding.wav` beside the settings in
  `%APPDATA%\untangler`; put your own `.wav` there to change it.
- **Safety:**
  - every edit of the routes is one undo step, shown in the status bar as
    "Claude: …", so Ctrl+Z takes it back (folders are not undo steps, as in
    the Nets panel);
  - edits are refused while you drag.
- **Client:** `tools/ui.py` is a small command-line client
  (`ui.py describe` lists every command). How an assistant should use them:
  `CLAUDE.md`.

## How to work with an AI assistant

**The idea:** the assistant works in your window, on the same session, in
front of you. You describe the task in words; it reads the routes in numbers,
edits them, and you watch the lines move. Whatever it does is one Ctrl+Z
away.

**Nothing to install or connect.** Any assistant that can read files and run
commands on your machine will do (Claude Code, for example). Tell it in plain
words: "read the documentation in `<path to untangler>`" — `README.md` and
`CLAUDE.md` there tell it how to find the open window and talk to it.

**Which assistant:** use different agents at different stages. Our
experience as of 18.12.2026:

- **GPT Astra 6.3** did very well at routing complex parts of the board;
- **Claude Opus** is ideal for the whole development cycle: schematic, board,
  code and checks.

Both work through the same channel and the same documentation, so you can
hand a task from one to the other mid-project.

**The workflow:**

1. Open your project in the untangler and turn on **Claude edits** in the
   toolbar.
2. Talk to the assistant wherever you usually do: a terminal, an IDE, any
   chat it runs in. Describe the task: "straighten DQ5 and keep it within
   3.5 mm of DQS0", "here" (what you selected) included.
3. Alt+Tab to the untangler window and watch it work: the lines change, the
   status bar says "Claude: …".
4. When it has finished, it rings a soft **ding**. Go back to the chat, read
   its report, and go on: correct it, undo, give the next task.

You can edit in the window yourself in between. A request that comes while
you drag is refused, and the assistant tries again.

**Not decided yet:** whether to build a chat panel into the untangler
itself. It would save the switching, but it is not clear yet how to make it
convenient, so for now the chat stays wherever your assistant lives.

## Not yet

- Copper back to KiCad as tracks; for now this is done by scripts outside
  the tool.
- Constraints that know about the parts ("swap only within a byte").

## Development

- **Code:**
  - `model/` — plain data, no Qt: board, connection lines, session,
    meanders, swaps;
  - `kicad/` — the live and file sources, schematic and board writers;
  - `view/` — PySide6.
- **Design:** `DESIGN.md` has the design; `CLAUDE.md` has the working notes.
- **Checks:** `checks/check_*.py` run offscreen on a copy of a real board. Set
  `UNTANGLER_TEST_BOARD` to a `.kicad_pcb`, or put its path into
  `checks/test_board.txt`.
