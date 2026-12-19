# Untangler — design

"Интерактивный распутыватель". A separate, project-independent window
(it lives in `!!!new_story/untangler`); File > Open Project picks the KiCad
project it works on (any project; the last one opens at start), where we play with the connections between a few parts (first:
Zynq U1 and DDR3 U6), draw rough lines, try pin swaps, and push a found
solution back to KiCad (copper to the board, swaps to the schematic).

## Goal and non-goals

- Goal: a sandbox for the *topology* of a dense connection: where lines
  go, which pins trade places. What makes it different from KiCad's own
  ratsnest we find out while using it; the first version only shows.
- The tool knows nothing about Zynq or DDR. Rules like "swap only inside a
  byte, never DQS/DM" are a higher layer, added later as constraints on a
  dumb swap.
- KiCad stays the source of truth. Netclasses and their colors come from
  the project and are read only here. The untangler keeps no copy of the
  board between sessions; it pulls the live board when asked.
- Not a router, not a DRC: clearances, widths, zones and the final copper
  stay in KiCad (strict DRC through kicad-cli). Draft copper is 0.1 mm.

## Data sources

- **Live board: KiCad IPC API** (`kicad-python`, module `kipy`; KiCad 9,
  Preferences -> Plugins -> Enable KiCad API). Read: footprints, pads,
  tracks, vias, the board outline (Edge.Cuts shapes, `get_shapes`), nets,
  netclasses with colors (`get_netclass_for_nets`,
  `project.get_net_classes`). Write (later): tracks, vias, net changes in
  one commit (one Ctrl+Z in KiCad).
- **Board file** (`.kicad_pcb` + `.kicad_pro` for netclasses): the same
  snapshot without a running KiCad. The checks use it (they never need
  KiCad); also a fallback. Both sources give the same `Board` model.
- **Schematic** (later): the IPC API has no schematic in KiCad 9. A swap
  rewrites net labels in `.kicad_sch` (closed in KiCad meanwhile); the
  user presses F8 in the board.

## Model (`model/`, numpy + stdlib, no Qt, no kipy)

- `Board`: dataclasses. `Footprint(ref, value, x, y, angle, side, pads)`,
  `Pad(ref, number, x, y, sx, sy, angle, shape, layers, net)`,
  `Track(x0, y0, x1, y1, width, layer, net)`, `Via(x, y, d, net)`,
  `NetClass(name, color)`, net -> netclass. Units: mm, y down (KiCad's).
- **Sandbox**: the footprints pulled into the work area, each with a
  visibility flag (the eye).
- **Existing copper**: tracks and vias inside the bounding box of the
  sandbox footprints plus a margin (default 2 mm), as they are. View only,
  one layer, not editable, not pickable (v0).
- **Connection lines**: straight lines between the pads of the visible
  sandbox footprints, per net of the Nets sandbox (eye open), like KiCad's ratsnest but without looking
  at the copper: the minimum spanning tree of the net's pads (two pads:
  one line). Nets with one visible pad draw nothing. Colored by netclass;
  nets in a class without a color: grey.
- **Crossings**: pairwise intersections of the connection lines, total and
  per pair of netclasses. Generic, no knowledge of the parts.

## The idea: we edit nets, not tracks

Traditional routing draws a path from A to B. Here a net's connection line
*is* already the path from A to B; the work is to describe what happens on
it: the points it passes through (later a point gets properties, first of
all "via"). Lines exist from the start; we move them until the path is
right, and the crossings count tells how good the topology is.

- A line (pad a -> pad b) has `mid` points; the session keeps them per pad
  pair (`[[paths]]`, key "a|b", listed from a). They survive hiding the
  net or the footprint; they come back when the same pad pair is a line
  again.
- Crossings are counted per segment pair (a polyline crossing another
  twice counts twice).
- Undo / redo (Edit menu, Ctrl+Z / Ctrl+Y) of the path edits, per session
  of the window.

### Branches (J)

A line runs pad to pad, so a tail that leaves another line in the middle
(a termination resistor's tail off an address trunk) has to run from the
pad it shares with the trunk back along the trunk to the branch point J,
then on. Kept as two independent routes, the shared run is the same copper
stored twice: an edit of one line makes them part into a loop.

- A branch (`Session.branches`: branch line key -> (trunk key, J);
  session.toml `[[branches]]` line, trunk, x, y) ties them: the branch
  line's part from the shared pad to J is always the trunk's (points,
  segment layers, widths, point vias; no meanders there), rebuilt each
  time either line is set (`Session.set_path`).
- The paths keep the branch line's whole route, so everything that reads
  paths alone (lengths, timing, export, old files) sees the real copper.
- The trunk's edit carries the branch: J moved (same point count: the
  point at J's index; else the nearest new point), a point added or moved
  before J goes into the branch too; J gone: the branch goes and the line
  keeps its route (the status bar says so).
- The branch line's own edit takes only its part after J; whatever it
  gives before J is replaced by the trunk's.
- On screen the shared part is the trunk's only: the branch line draws,
  picks and counts crossings only after J; J is a magenta diamond on the
  trunk; J cannot be removed (double click) while it is one; dragging J on
  the trunk drags the branch's J with it; a branch's segment that starts at
  J does not drag (J is the trunk's).
- Made by: the point menu of a trunk point ("Branch <pad> from here"),
  Edit > "Branch overlapping lines (J)" (every line running from a pad over
  the same points as another line of its net; the longer one is the trunk,
  J the last shared point), control `branch` / `branch_overlaps`. Undone by
  the segment or point menu "unbranch", control `unbranch`.
- Length: a branch line's length still counts its part along the trunk
  (straight: a meander there is the trunk's, not counted for the branch).

### Rounded corners

A point may carry a corner radius (`Line.corners`, one per point of
points(), the ends too; session.toml `corners`, absent: all square). 0 is a
square corner, the default: most turns are 45° and need nothing. Rounded,
the corner is an arc tangent to the two pieces that meet there
(`model/corners.py`), the same arc KiCad stores as start / mid / end.

- The pieces are what is drawn: a plain segment, or a meander's lead (its
  straight run at the end, what its own rounded corner leaves of it), so
  the exit from a meander can be rounded.
- Room: the arc takes r * tan(turn / 2) from each piece; a plain segment
  gives its length, half when both its ends are rounded; a meander gives
  its lead. A larger radius is lowered to what fits (applied < radius, the
  status says so).
- Not drawn (the radius kept, the reason in Properties / `routes`): a pad,
  a via (an arc on two layers), a branch point J, a diff pair's point
  (single lines only for now).
- Drawn and measured from one place: `apply_corners` after `resolve`
  gives each changed segment's polyline (each takes its half of the arc);
  the view draws it, `seg_length` measures it.
- Edits carry the corners like the via classes: a point added gets none,
  a removed point takes its corner with it; an edit that changes the point
  count without giving them drops them.
- The Project tab's corner radius (`corner_radius`) is what a corner gets
  when rounded: point menu > Round, Properties (Corner radius, a spin box),
  Edit > Round meander joints (every point where a single meander meets
  the next segment, on the picked nets or all lines), control `edit
  corner=` / `round_meander_joints`.

## Window (`view/`, PySide6)

Two parts, a splitter:

- **Left column, top: "Import scope"** (footprints) and below it **"Nets"**:
  the same two-folder picker (`view/scope_tree.py` FolderPicker).
  - Folder **Sandbox**: the items pulled in, each with an eye (hide / show
    without removing). Folder **Others**: everything else, natural order,
    filtered by the field above. Both folders fold (kept across refills),
    so the column stays short.
  - Right click -> "Add to Sandbox" / "Remove from Sandbox", on one or
    several selected items (Ctrl / Shift). Double click in Others adds;
    a footprint double clicked in Sandbox is zoomed to.
  - Nets: every net with a pad on the board, with its netclass swatch;
    grey when it has no pad on a sandbox footprint (it would draw nothing).
  - Nets only: several nets are selected with Ctrl / Shift (the view shows
    them all selected; a click in the view selects one net). The Sandbox
    holds subfolders (one level): New folder..., Rename..., Delete folder
    (its nets stay in the Sandbox), Move to ▸, drag and drop (also between
    Others and Sandbox, in both pickers). A folder has its own eye (hides
    its nets without touching their eyes); a folder row selects its nets.
  - **Segment layers and vias.** Each segment of a net's line may have a
    layer (a Work layer, board or virtual; or none). What a point is
    follows from the layers, it is not stored: between two segments on
    different layers it is a via; an end (a pad) is a via when its
    segment's layer is not one of the pad's layers. A segment with a layer
    is drawn as a track: the layer's color (virtual: its own; board:
    KiCad-like defaults), real width in mm (the project's default track
    width, Project tab), so it scales with the zoom like a KiCad track; the
    thin net-colored line stays over it while the track is at least 5 px
    wide on screen (`NET_LINE_PX`); zoomed out further only the layer's
    color shows (the colors would just mix); a picked net keeps its line. A segment without a layer is the
    thin line only. A wide track is picked anywhere on it. A segment on a hidden layer (not in Work layers,
    or its eye closed) is not drawn at all, nor its points, and is not
    picked; it keeps its layer. A segment without a layer always shows.
    A via gets a ring. A new point splits a
    segment (both halves keep the layer); a removed point joins two (the
    first's layer, else the second's). Kept in `[[paths]]` as `layers`.
  - **Top widget: three tabs.** "Selection" (the Properties of what is
    picked), "Project": the project's preferences, kept in `session.toml`
    (`track_width = 0.1`, the default track width, mm), and "Defines":
    named definitions in sections. The tab shown is kept in ui.json.
  - **Width classes** (Defines, section "Track widths"): a table Name /
    Width / Nets. "Default" is always first: fixed name, never removed,
    its width is the Project default (edited from either tab). Add gives
    "W1", "W2"... at the default width; names and widths are edited in
    place (a taken / empty name or a bad width is refused); Remove sends
    the class's nets back to Default. A net's class: Nets widget, right
    click "Width class" (all selected nets), or the Selection tab's "Width
    class" (a net, or the nets of the picked segments / points). A net with
    a class shows it in its Nets row ("[fine 0.080]"). A net's segments
    with a layer are drawn at its class's width. Kept in session.toml as
    `[[width_classes]]` and `[[net_width_class]]`. Not on the undo stack.
  - **Length tuning (meander)** on one segment (model/meander.py): a
    square wave centered on the segment, Amplitude (full height across, so
    +-A/2) and Spacing (leg to leg); a straight lead of one spacing at each
    end; n = floor((L - 2 x spacing) / spacing) steps add exactly n x A. Too
    short (n < 1): drawn straight, adds 0. Corner, % (KiCad's corner
    radius %): the corners' radius as % of spacing / 2, 0 square, 100 round
    U-turns (each corner an arc tangent to both pieces); rounded, the added
    length is measured on the polyline (less than n x A). A new meander
    takes 100 %; an old [amplitude, spacing] one reads as 0 %. Set in the Selection tab
    ("Meander" (none) / meander; with all picked segments tuned: Amplitude,
    Spacing, Corner as spin boxes: the arrows, wheel or up / down keys apply
    each step at once, one undo step each) or the segment menu (Add meander / Remove meander);
    a new one takes the Project tab's "New meander" values. "Length, mm"
    shows the tuned length and the delta ("21.216  (+13.600 mm)"; several
    segments: "Length (sum)", their sum and what their meanders add);
    net length / by layer include it. Drawn as the meander polyline (track,
    net line, pick highlight), picked on its drawn line only (inside the
    band, off the line, the click goes to whatever is there). It travels
    like the width: a new point gives both halves the meander, a removed
    point keeps the first's (else the second's), a segment move keeps it on
    the moved segment (the new short pieces at pads get none); undoable;
    Clear layers keeps it, Clear net drops it. Not yet: diff pairs, two
    meanders meeting, crossings and couplings still see the straight
    segment. Kept in session.toml: `tune_amplitude`, `tune_spacing`, `tune_corner`, and
    `tunes` per segment in `[[paths]]`.
  - **Pairs** (model/tuning.py): two segments, one of each net of a diff
    pair, picked together, are made a pair ("Paired: yes" in Properties,
    "Pair" in the menu, also in the two-net menu under the swaps; control
    `paired`): an explicit link ("PM1"), each segment holds its id. Pairing
    aligns their four ends exactly at the pair's centre distance across the
    centre line through the ends' centres (one undo step; where two pairs
    share a point, a chain, mitred: the offset of the centre polyline); an
    end on a pad stays, its twin goes to the centre distance from it. A
    pair needs no meander. Dragging a point (or a segment) of one half
    takes its twin along (twins of twins in a chain), all lines one undo
    step, then the pairs at the moved points (and their chain) aligned
    exactly again. No points can be added to or removed from paired
    segments (unpair first). Pairing a segment that is already paired
    undoes its old pair; their own single meanders go. "Paired: no" /
    "Unpair" drops the link from both halves, with its meander; the points
    stay. A pair read from a file is not moved until it is touched (paired
    again, or a point of it dragged), so old pairs that only keep the
    tolerance stay as they are. Properties "Pair": the other half and the
    skew. A new point (control `set_route`) keeps the link on the first
    half only. Clear net drops the links of its segments (the other halves
    too).
  - **Pair meander**: "Meander: meander" (or "Add meander") on a paired
    segment is the pair's: one meander on both, its amplitude, spacing,
    corner, bias, suppressed in the link; "(none)" / "Remove meander"
    takes it off, still paired. Drawn while paired, also through drags
    (rebuilt from the moved ends). Built on the centre line between the
    two starts and the two ends, drawn as two lines at the pair's centre
    distance (Diff pairs Gap + the widths), so the gap holds through the
    turns; a corner radius below half the centre distance is raised to it
    (the inner line's radius >= 0). Built only while both are on one
    layer, their ends keep the zigzag rule (edges <= gap + tolerance) and
    spacing leaves the gap between legs (spacing >= gap + centre distance
    + width; a new pair starts at least that wide). Otherwise "broken":
    drawn straight with a red dashed mark, the reason in Properties
    ("Meander status"), kept. Skew: P minus N of the tuned segments
    (rounded corners give a small one). One shape source for all: the
    view draws `resolve()`'s polylines, lengths everywhere use them.
    session.toml: the halves `"PM1"` in `tunes`, the link in
    `[[pair_meanders]]` (`meander = false`: paired, no meander; absent:
    true, as in older files; an older `treat` is ignored).
  - **Bias** (Properties "Bias, %", single and pair meanders; control
    `tune=[a, s, corner, bias]`, `routes` tune.bias): the wave's middle
    moved across the segment (a pair: its centre line), % of A/2, + to
    the side of the first leg: 0 as before (+-A/2), +100 all on the
    first leg's side (0 .. +A), -100 all on the other, between: uneven
    (+50: -A/4 .. +3A/4). The leads stay on the segment. Percent, not mm,
    so a one-sided meander stays one-sided when the amplitude changes.
    A level (crests or troughs) closer to the segment than its two
    corners need (2 x the radius; a pair: at least the centre distance)
    is put onto the segment: no tiny leg, whose corners would loop on a
    pair's offset lines (+90 on a round pair is then one-sided).
    The added length is measured on the polyline (one-sided: about the
    same as centred, +-A by the steps' parity). Kept: a single meander
    `[a, s, corner, off, bias]` (bias 0: as before), a pair's `bias` in
    `[[pair_meanders]]` (absent: 0).
  - **Orientation** (Properties "Orientation", single and pair meanders;
    control `orientation="along" | "orthogonal"`, `routes` tune.orientation):
    "along the segment" (as before) or "orthogonal": along the horizontal
    or the vertical, whichever the segment runs more along (|dx| >= |dy|:
    horizontal), in its direction. The leads lie on that axis at the two
    ends' heights, the legs square to it; the band is centred between the
    ends' heights (Bias moves it); the first and the last leg take the
    height difference, so the phase it ends in does not matter (a first /
    last leg too short for its corners: that step lies on the lead). Does
    not fit ("does not fit: the ends X mm apart across > amplitude A", or
    too short along the axis) while the ends are farther apart across than
    the amplitude: drawn straight, kept. A pair's is built on its centre
    line (short joints from the real ends to its offset lines); its area
    then lies on the axes. Kept: a single meander
    `[a, s, corner, off, bias, 1]`, a pair's `orientation = "orthogonal"`
    in `[[pair_meanders]]` (absent: along).
  - **Meander area** (Properties "Meander area" along x across, "Area
    bounds" x / y min..max; control `routes` tune.box: along, across, 4
    corners, bounds): the rectangle the meander's copper takes, along the
    segment (a pair: its centre line; both lines in one area), legs and
    track width included, clearance not. Measured on the real meander
    (rounded turns leave the run before the first leg), and known also
    while not drawn (suppressed, broken by the ends' gap), to
    see the room it needs. Not drawn on the canvas (numbers only).
  - **Suppress** (single and pair meanders): "Suppress: yes" in Properties
    or "Suppress meander" / "Show meander" in the menu: drawn straight, no
    added length, the meander kept (to move the segment, then back).
    session.toml: a suppressed single meander `[a, s, corner, 1]`; a pair's
    halves `"PM1"` in `tunes`, the link in `[[pair_meanders]]` (`off`).
  - **Diff pairs** (tab "Diff pairs"): a table Name / Net 1 / Net 2 / Gap.
    Gap is KiCad's diff pair gap: the space between the tracks' edges (so
    the centers are gap + (w1 + w2) / 2 apart). Add ("DP1"..., nets to
    choose: a combo over the board's nets, type to search), Remove, Find
    _P / _N (every two nets named alike but for _P / _N or + / -, in no
    pair yet). A net is in one pair at most; the same net twice, a taken
    name or a bad gap are refused. The pair's lines are not drawn as one:
    where a segment of one net and one of the other on the same layer (or
    both without a layer) run with their centers no farther apart than gap
    + (w1 + w2) / 2 + tolerance (Project tab, "Diff pair tolerance", 0.05),
    a see-through zigzag joins them (one sample every center distance,
    a0 -> b1 -> a2 ...: see model/pairs.py). When one net of a pair is
    picked, its partner is drawn highlighted too (thick, no points) and the
    pair's zigzags go. Kept in session.toml: `dp_tolerance`, `[[diff_pairs]]`.
  - **Via classes** (through vias only): Diameter (copper), Hole,
    Clearance, mm (KiCad's names). "Default" is the Project tab's "Default
    via" (0.4 / 0.25 / 0.1, KiCad's netclass defaults), also shown and
    editable as the first row of Defines > Vias; others are added ("V1"...),
    renamed, edited, removed (their points: Default). A via that is none
    (hole >= diameter) is refused. Every point (the ends too) keeps a via
    class ("" = Default), set in the Selection tab ("Via"; "Via here" says
    whether the point is a via now) or by a right click on the point (a
    shown handle, so a point of a picked net): the via classes, the
    current one checked; on one of several picked points, all of them. It is kept whether or not the layers
    change there: a point with no change shows no via but remembers its
    class, and shows it once a change comes. It travels with its point
    (new points get Default; a removed point's class goes). A via point is
    drawn at its real size: the copper ring in two halves (the layers on
    each side), the hole open, a dashed circle at diameter + 2 x clearance.
    Kept in session.toml: `via_diameter / via_drill / via_clearance` (top
    level), `[[via_classes]]`, and `vias` per point in `[[paths]]`.
  - **A segment's own width**: a width class per segment, or "(net)" (""):
    the net's class (Default when the net has none). Set in the Selection
    tab ("Width"; "Width, mm" shows the result) or the segment menu
    ("Width" submenu; for a group: "Width (all of them)"). It travels with
    the segment like its layer: a new point splits it (both halves keep
    it), a removed point joins (the first's, else the second's), a moved
    segment's new short pieces keep it; swaps keep it. Clear layers keeps
    it, Clear net drops it; a removed class gives "(net)", a renamed one is
    renamed on the segments. Undoable (it is part of the path). Kept in
    `[[paths]]` as `widths`.
  - **Selection of objects.** A click on a point or a segment picks it (and
    its net; where several points lie in one place, an end of the picked
    segment, or a picked point, wins; the segment's pick then goes, so a
    drag moves only that point); Ctrl+click adds / takes away, also across nets; a click on
    nothing or Esc clears. The selected nets show all their points; the ends
    (pads) are small grey squares and do not move; picked objects are
    yellow. Selecting in the Nets list selects nets only.
  - Right click (no drag; a right drag pans) on a segment picks it alone and
    opens its menu: the layers right there ((none), the Work layers, the
    current one checked). Several segments: Properties. The same menu has
    "Clear layers of <net>": every segment of the net without a layer, the
    points stay (one undo step), and
    "Clear net": every line of the segment's net back to KiCad's straight
    connection (no points, no layers), one undo step.
  - **Schematic swaps.** Shift+click adds segments: any number, of at most
    two nets (a third net drops the net picked longest ago; a plain click
    before counts as the first; Shift+click on a picked one takes it away).
    Segments of one net only: their menu sets the layer of all of them
    (checked when they share it) and has Clear net. Segments of two nets (one line each) are a swap's pair. A right click on the pair offers, per
    part both lines end on, "Swap at U6: B8 <-> D7" (no layer items there).
    Each swap also comes as "... and reset": the swap, then both nets
    straight (no points, no layers): their old points were drawn to the
    other pad. (A swap at both ends would only rename two lines: left out.)
    "Discard swaps" (toolbar) drops every local swap: KiCad's nets again,
    the lines take their points back to their pads; one undo step.
    A swap is local first: the session keeps it (`[[swaps]]`), the drawn
    board is KiCad's with the swaps applied, the swapped pads get an orange
    ring, each line keeps its points and layers (o -> p becomes o -> q),
    one undo step. The toolbar's "Apply swaps to KiCad (N)" writes them:
    the schematic's labels on the two pins are exchanged (file; refused
    while the schematic is open in KiCad; flat schematics only), and the
    copper hanging on the pads (dogbone, stub: up to another pad) gets the
    new net: in the open board through the API (one commit; then F8 for the
    pads), or in the .kicad_pcb file with the pads. Backups
    (*.bak_untangler_<time>), a journal (untangler/swaps_applied.txt); the
    swaps then leave the session. Code: model/swaps.py, kicad/schematic.py,
    kicad/pcb_swap.py.
  - **Properties** (top of the left column): the selection's properties.
    Segments: Net, From / to (the line's pads with their symbol pin names:
    "U1.E2 (PS_DDR_DQ8_502) -> U6.D7 (DQ8)"; the names come from the
    .kicad_pcb's pinfunction, KiCad 10's API, or the file when KiCad 9's
    API has none), Layer (choice), Length. Points: Net, Kind
    (point / via / pad / pad via), X, Y (editable unless an end), Layers
    around it. Nets only: Net, Class, Points. Different values show
    `<mixed>`; a new value goes to every selected object, one undo step.
    Objects of different kinds: only their count, no properties.
    The panel scrolls: many fields never change its height (nor push the
    widgets under it); read-only values can be selected and copied.
    Routing numbers, of the drawn lines only (not KiCad's copper): a net
    shows Length, By layer ("F.Cu 12.30 · B.Cu 4.10 · (none) 1.00") and
    Vias (points where the layer changes, plus ends on a pad that lacks the
    segment's layer); several nets add a row each (By net, in %), Vias
    mixed when they differ; picked segments / points show the same for
    their net (Net length, Net by layer, Net vias).
    A right click on a KiCad pad picks it and opens its menu: its net
    into the Nets sandbox (root, a subfolder, or a new subfolder), or, when
    it is there already, where it is, Move to (root / folder / new folder)
    and Remove from Sandbox.
    A click on a KiCad pad (no point, no line there) picks the pad
    (outlined yellow): Pad, Pin name, Net (and KiCad's net when a local
    swap changed it), Class, Part, Layers, Size, X / Y; read-only.
  - **Pad clearance** (`SandboxView.pad_clearances`): a dashed outline,
    the pad grown by the clearance (`pad_path(p, grow)`: the corners round
    by it, as KiCad measures; trapezoid / chamfered / custom: their box).
    Shown for a picked pad (its own) and for the other nets' pads within
    PAD_CLEAR_NEAR (0.5 mm, edge to edge) of a selected line's segment on a
    layer the pad has (a draft segment: any), as drawn (meanders, rounded
    corners), at max(pad, line's net class). Redrawn with the handles and
    during a point drag. `Board.pad_clearance(p)`: the pad's `(clearance)`,
    else its footprint's (live: `copper_clearance_override`, footprint
    `overrides.copper_clearance`), else `Board.net_clearance` (the class's,
    Default's, KiCad's 0.2), all at least `min_clearance` (the .kicad_pro's
    Constraints; live reads the same file, the API has no call for it).
    `.kicad_dru` rules are not read.
  - **Pads connected to nothing** in KiCad (no net, "unconnected-...", or
    the only pad of their net on the board) are drawn see-through
    (NC_OPACITY), their text too.
  - **Suppressed vias**: a right click on a KiCad via (no line there):
    Suppress via / Unsuppress via / Unsuppress all vias. A suppressed via
    is drawn grey and see-through; KiCad keeps it (a later button will
    delete the suppressed ones in KiCad). Kept in session.toml
    ([[suppressed_vias]] x, y, net; the key is the position).
  - **Active layer**: the layer picked (selected) in Work layers is drawn
    over the other copper, as in KiCad; nothing picked: the list's order.
    The lines' segments stack the same way: picked nets over all, then
    (in each band) the active layer, then the Work layers' order, then
    segments without a layer; via rings over their band's segments.
  - **Left column sections** (Properties, Import scope, Nets, Net classes,
    Numbers) fold: a click on the header (arrow + title) leaves only the
    header, its room goes to the others; opened, it gets its height back
    (from the tallest open one). Open / folded and the heights: ui.json.
  - **Pad text** (toolbar switch, kept in ui.json): as in KiCad, each pad
    shows its number and under it its net (the part after the last "/";
    none for "unconnected-..."), fitted into the pad, dark on light pads.
    A text shows only once its letters are PAD_TEXT_PX (4) pixels tall,
    so long names appear later than numbers; zooming out hides them.
  - **Pad colors** (toolbar): "net colors" (the netclass colors, as
    before) or "copper colors": pads and KiCad's tracks in their copper
    layer's color (F.Cu red, B.Cu blue...); what joins several layers in
    slices, one per layer (a through-hole pad, a KiCad via as a ring).
    Kept in ui.json. A via point of a line is always a ring in two halves:
    the layers before and after it.
  - **Layers** panel floating over the Sandbox view (top right, folds to
    its title bar): "Work layers" (eyes, own order, virtual layers) and
    "Others" (the board's layers in KiCad's order, with the board's names:
    "F.Cu (TOP)"). Moves both ways like the other pickers; a new session
    starts with the copper layers in Work. Virtual layers (right click on
    Work layers: New / Rename / Delete) exist only in the untangler; a
    board layer's name is refused; Remove keeps them; each has a color
    (Color..., new ones get one not in use). Drag inside Work layers
    reorders it. The existing copper follows the panel: tracks show only
    on Work layers with the eye open, the top of the list drawn on top;
    vias while any copper layer is shown (copper colors: each slice with
    its own layer); a pad while any of its layers is shown (a BGA ball on
    F.Cu goes with the F.Cu eye; hidden pads are not picked). The Copper
    toggle still hides all copper. A click on an eye only toggles it (no
    row picked, so no active layer change). A new session's default list
    (the copper layers) counts as chosen at once: a refill keeps the eyes.
  - **Only the nets in the Nets Sandbox (eye open, folder eye open) draw connection
    lines**; an empty Nets Sandbox draws none. The netclass checkboxes
    filter further.
- **Left column, below**: the numbers (lines, crossings total and per
  netclass pair), the Pull button (re-read the source).
- **Right: the Sandbox view** — QGraphicsScene / QGraphicsView (2D CAD with
  thousands of items: hit testing, z-order, zoom, pan built in; VisPy is
  for 3D and big data). 1 scene unit = 1 mm. Wheel zooms at the cursor,
  middle (or right) drag pans, F / Home fits.
  - Items: pads of the visible footprints (netclass colors, grey without);
    the existing copper as one layer; the connection lines (cosmetic pen,
    1 px).
  - Toggles: existing copper, connection lines.
  - Hover: the pad (ref, number) and net in the status bar.
  - Selection: a click on a line or on a net in Nets selects the net (both
    follow each other): thick lines, its points as white squares. A click
    on nothing or Esc clears.
  - Double click on a line adds a point there (selecting the net); left
    drag moves a point of the selected net; double click on a point
    removes it.
  - Left drag of a line (not on a point) moves that segment parallel: both
    its ends move; an end on a pad stays, and a new point is made there so
    the pad joins the moved segment. Less than 3 px of movement is a click.

## Project and its data folder

- The tool is not part of any project. File > Open Project (a `.kicad_pro`;
  a project folder or its `.kicad_pcb` works too from the command line),
  Recent Projects; the last project opens at start.
- The source of the board: the live KiCad if its PCB editor has *this*
  project's board open (the API's project path), else the project's
  `.kicad_pcb` file. The title says which (live / file); Pull re-reads.
- All the tool's data for a project lives in that project, in its own
  folder `<project dir>/untangler/`:
  - `session.toml`: the sandbox footprints and nets (with eyes, net subfolders), hidden classes, the
    copper margin; later draft lines and pending swaps. Text, read in a
    diff. Nothing computed is saved. Opening the project restores it.
  - `ui.json`: the interface as it was left for this project: window
    geometry, both splitters, folded folders, filter texts, Copper / Lines,
    the camera, the selected net. Written on close and when another
    project is opened; a missing or damaged file changes nothing.

## Control by Claude

The same protocol as customcst / myCad (`view/control.py` there): a
QTcpServer on 127.0.0.1, a free port and a random token in `control.json`
beside the app settings (`UNTANGLER_CONTROL` overrides), one JSON line per
request and per answer, handled in the GUI thread.

- v0 commands (read only, no lock): `describe`, `status` (source, sandbox,
  counts, crossings), `screenshot` (`grab()`, never a screen grab), `pull`,
  `fit`, `zoom x0 y0 x1 y1`, `lines` (the connection lines as data),
  `crossings`.
- Later, commands that change anything (sandbox, swaps, drafts) need
  `lock` (the user only looks) and fail once the user takes it back.

## Environment and layout

- Own venv: `.venv` here (PySide6, numpy, kicad-python).
- App settings redirectable by `UNTANGLER_SETTINGS`; checks redirect it.
- `main.py [PROJECT] [--file] [--screenshot out.png]`
- `model/` board, sandbox, connections, crossings
- `kicad/` sources: `live.py` (kipy), `pcbfile.py` (s-expression)
- `view/` main window, scope tree, sandbox view, control
- `checks/` one script per feature, numbers not eyes; they read copies of
  the user's files, never the originals.

## Plan

1. **v0 — look.** Live or file source; Import scope tree with the Sandbox
   folder and eyes; pads, existing copper, connection lines in netclass
   colors; crossings; session file; control channel.
2. **v1 — sandbox.** Draft lines (polylines, no DRC); dumb swap (drag a
   line's end onto another pad: the two pads trade nets in the sandbox);
   undo; live numbers.
3. **v2 — back to KiCad.** Push draft copper and the net changes (one
   commit); rewrite schematic labels; the swap list.
4. **v3 — constraints and helpers.** Swap groups and fixed pins (from
   netclasses or a rule file); best assignment inside a group for the
   fewest crossings; A* routing of a piece on request (`apiroute.py`).

## Control channel v1: working together

The user's window and Claude share one state: the window. Claude reads
everything in numbers (state, routes point by point and segment by
segment, the user's selection as "here", net stats, pads, KiCad's copper
in a box, crossings, screenshots) and, while the toolbar's "Claude edits"
is on (saved in ui.json, off by default), edits through the same functions
the mouse uses: each request one undo step (Nets folders, as in the panel,
are none), saved to session.toml, shown in
the status bar ("Claude: edit objects=..."). A request while the user drags
a point or a segment is refused ("busy"), to be retried. The commands and
their arguments: view/control.py (`ui.py describe`); how to use them:
CLAUDE.md "Working together in the live window". View-only commands need
no "Claude edits": `fold` (the panels' folders, saved with the look in
ui.json) and `beep`, a soft generated ding (ding.wav beside the settings,
played with QSoundEffect) that tells the user an operation is finished.

