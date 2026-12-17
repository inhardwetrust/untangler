# ANALYSIS.md — how good is the routing already?

Status: ideas, not built. A discussion of what the Untangler could measure so
that "how good is it already" stops being a gut feeling. Read with DESIGN.md.

## The problem

A person looking at a routing judges it at once: tangled or tidy, tight or
roomy, nervous or calm. That judgement is an integral of many small things.
The goal: split it into numbers the tool can compute and show, so that
progress is visible (better / worse after a change) and the worst places
are found without looking for them.

Place-and-route for chips and boards has measured this for decades
(congestion, overflow, detour, crossing number); DDR adds its own (length
groups, bus order, vias per byte). Below: the measures, from hard errors to
soft quality, then how to present them.

## 1. Hard problems (counters, must reach zero)

Not a grade: errors. While any is non-zero, the rest is secondary.

- **Same-layer conflicts.** Two segments that cross on the same layer. A
  crossing between different layers is no problem (that is what layers are
  for); the crossing count we show today mixes both. Cheap: the crossings
  are already computed, add the layer test.
- **Clearance violations** (the Limited mode, DESIGN plan item 2): track to
  track, to pads, to vias, with the real widths and via sizes.
- **Length out of tolerance** within a matching group (a byte lane; the
  address / command group against CK).

## 2. Untangledness (topology): mess or order

- **Bus order inversions.** For a group (a byte: DQ0..7, DM, DQS), take the
  order of its nets where they leave one chip and where they enter the
  other (along the escape direction). The number of inversions between the
  two permutations (Kendall tau distance) is a lower bound on the crossings
  if the group is routed in one layer. Zero: the bus can lie as a ribbon.
  This is what the pin swaps improve; the tool can show it as a number per
  group, before and after a swap.
- **Bundle coherence.** Do the lines of a group run side by side and keep
  their order along the way, or do they mix somewhere? Measure: cut the
  bundle with cross-sections along its path and compare the order on each
  with the order at the ends; also the spread of directions (angle entropy)
  of the group's segments in a window.
- **Crossing density map.** Crossings (or same-layer conflicts) per area:
  where the knot is. A heat map on the board.

## 3. Capacity: will it fit

The main "feeling" of tightness.

- **Cut load.** A cut line between obstacles (between two BGA balls,
  between two parts): the nets that must pass it against how many fit,
  from the free length of the cut and track width + clearance per track
  (per layer). Load / capacity > 1: overflow; the global router's
  "overflow" of a grid cell is the same idea. Interactive: the user draws
  the cut, the tool answers "needs 11, fits 9 on F.Cu + 6 on B.Cu".
- **Congestion map.** A fast estimate of the same over the whole board
  before anything is routed: each net spreads its expected wire length
  uniformly over the bounding box of its pins (RUDY, rectangular uniform
  wire density); summed and compared with the free routing area per cell.
  Shows where it will be tight.

## 4. One net's quality: does it run well

- **Detour ratio.** Path length / the shortest path. Two references: the
  straight line (simple, but blames unavoidable detours) and the shortest
  path around obstacles (fairer: a visibility graph over pads, vias,
  keep-outs). Meanders are left out: they are wanted length, not detour.
- **Vias and layer changes,** and whether they are equal within the
  matching group (a via adds delay the track length does not count and is
  a discontinuity; equal counts cancel out).
- **Bends.** Number of corners, acute angles, segments not at 45 / 90
  degrees, tiny zigzags: a "nervous" line.
- **Tuning headroom.** How much length the net still lacks against the
  longest of its group, and whether there is room for a meander that big
  next to it (free area along its segments with the meander's amplitude).
  A net that needs +8 mm with no room is a problem even if nothing is
  wrong yet.

## 5. Signal integrity: what an experienced router senses

- **Crosstalk estimate.** Parallel run length of two neighbouring nets on
  the same layer, weighted by 1 / gap^2 (rough but useful); the worst
  aggressor per net.
- **Diff pairs.** The share of the length the pair runs coupled (the
  zigzags already drawn), the length mismatch inside the pair.
- **Return path.** A layer change with no ground via near it; a track
  over a split in its reference plane (In2 is power here: splits possible).

## Presenting it

One total score hides what is wrong; a person reads it in three levels:

1. **Red counters** of the hard problems (section 1). Click: go to the next
   one.
2. **Groups panel.** Per matching group (from net classes or user groups):
   length spread with meanders against the tolerance, the shortest / the
   longest net, vias min / max, order inversions, coupled share for pairs.
   The worst group on top.
3. **Maps on the board.** Congestion, crossing density, conflicts; the cut
   line tool on demand.

Per net (Properties / Nets row): detour ratio, vias, bends, headroom.

A change can then be judged by its delta: "conflicts 7 -> 5, byte 1 spread
2.3 -> 0.9 mm, inversions 4 -> 0".

## Suggested order

1. Same-layer conflicts instead of all crossings (almost free).
2. The groups panel: length spread (meanders in), tolerance, vias min /
   max, order inversions.
3. The cut line: load against capacity.
4. Detour ratio per net; then the congestion map.
5. Later, with the Limited mode: clearance violations, crosstalk, return
   path.

All of it should be readable through the control channel too (Claude
uses the same numbers to judge and to propose changes).

## Terms (to search for)

Global routing overflow / GCell congestion; RUDY congestion estimation;
detour ratio; Steiner tree / MST wire length; crossing number; Kendall tau
distance (permutation inversions); escape routing (BGA); length matching /
serpentine tuning; crosstalk parallel run length.
