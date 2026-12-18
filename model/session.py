# session.py
#
# The session: what is pulled into the sandbox. Kept in the KiCad project's
# own data folder of the untangler, <project dir>/untangler/session.toml.
# Text, readable in a diff; nothing computed is saved.
#
#   version = 1
#   margin = 2.0                       # mm of existing copper around the sandbox parts
#   hidden_classes = ["Default"]       # netclasses whose lines are not drawn
#   track_width = 0.1                  # project preference: the "Default" width class (mm)
#
#   [[sandbox]]                        # footprints in the sandbox
#   ref = "U1"
#   visible = true
#
#   [[net_folders]]                    # subfolders of the Nets sandbox (one level), in order
#   name = "byte 1"
#   visible = true
#
#   [[nets]]                           # nets in the sandbox: only these draw lines
#   name = "/DDR3_DQ8"
#   visible = true
#   folder = "byte 1"                  # "" or absent: the Sandbox itself
#
#   layers_set = true                  # (top level) the layer list below was chosen; absent: copper by default
#   [[layers]]                         # "Work layers", in order: board layers and virtual ones
#   name = "F.Cu"                      # a board layer's KiCad name, or a virtual layer's own name
#   visible = true
#   virtual = false                    # true: exists only in the untangler
#   color = [120, 120, 220]            # virtual layers only: their color
#
#   [[width_classes]]                  # Defines: track width classes besides "Default", in order
#   name = "fine"
#   width = 0.08                       # mm
#
#   via_diameter = 0.4                 # (top level) the Default via class: copper diameter, hole, clearance (mm)
#   via_drill = 0.25
#   via_clearance = 0.1
#   [[via_classes]]                    # Defines: via classes besides "Default", in order
#   name = "small"
#   diameter = 0.35
#   drill = 0.2
#   clearance = 0.1
#
#   tune_amplitude = 1.0               # (top level) Project: a new meander's amplitude and spacing (mm)
#   tune_spacing = 0.4
#   tune_corner = 100.0                # % of spacing / 2: 0 square, 100 round
#   dp_tolerance = 0.05                # (top level) Project: how much farther than its gap a pair still couples
#   corner_radius = 0.2                # (top level) Project: the radius a corner gets when rounded (mm)
#   [[diff_pairs]]                     # the Diff pairs tab, in order
#   name = "DQS0"
#   p = "/DDR3_DQS0_P"                 # the two nets ("" = not chosen yet)
#   n = "/DDR3_DQS0_N"
#   gap = 0.1                          # mm, edge to edge (KiCad's diff pair gap)
#
#   [[net_width_class]]                # a net's width class (absent: "Default")
#   net = "/DDR3_DQ8"
#   class = "fine"
#
#   [[swaps]]                          # local schematic swaps, in order, not yet in KiCad
#   a = "U6.B8"                        # the nets of pads a and b exchanged
#   b = "U6.D7"
#
#   [[suppressed_vias]]                # KiCad vias switched off here (grey); KiCad still has them
#   x = 205.1                          # where it is, mm (the key)
#   y = 83.2
#   net = "/DDR3_DQ8"                  # for information
#
#   [[paths]]                          # the points a connection line passes through
#   a = "U1.E2"                        # from pad a ...
#   b = "U6.D7"                        # ... to pad b
#   points = [[200.0, 85.0], [205.5, 86.3]]   # mm, listed from a
#   layers = ["F.Cu", "", "B.Cu"]      # per segment from a ("" = none); absent: none
#   widths = ["", "fine", ""]          # per segment from a: a width class ("" = the net's); absent: all ""
#   vias = ["", "small", "", ""]       # per point from a (the ends too): a via class ("" = Default);
#                                      # kept even where the point is no via now; absent: all ""
#   corners = [0.0, 0.2, 0.0, 0.0]     # per point from a (the ends too): a rounded corner's radius, mm
#                                      # (0 = square; model/corners.py); absent: all square
#   tunes = [[], [1.0, 0.4, 100.0], "PM1"]  # per segment from a: [] or [amplitude, spacing mm, corner %
#                                        # (, 1 = suppressed (, bias % (, 1 = orthogonal)))] (a meander; corner: radius, % of
#                                        # spacing / 2; [a, s] = corner 0; bias: the wave's middle off the
#                                        # segment, % of A/2), or a pair meander's link id
#   [[branches]]                       # a branch point J (see "Branches" below)
#   line = "RN7.7|U6.T7"               # the branch line (its key) ...
#   trunk = "U1.F4|U6.T7"              # ... leaves this line (the trunk; one pad shared) ...
#   x = 213.011                        # ... at this point of it (J)
#   y = 71.8341
#
#   [[pair_meanders]]                  # the links of pairs (model/tuning.py), with their meander
#   id = "PM1"
#   amplitude = 1.0
#   spacing = 0.6
#   corner = 100.0
#   off = false                        # suppressed: drawn straight
#   meander = true                     # false: paired, no meander (absent: true; an old `treat` is ignored)
#   bias = 0.0                         # the wave's middle off the centre line, % of A/2 (absent: 0)
#   orientation = "orthogonal"         # along the horizontal / vertical (absent: "along", the segment)
#
# Branches: a line drawn pad to pad cannot leave another line in the middle
# (a termination tail off a trunk). So the tail runs from the pad it shares
# with the trunk back along the trunk to J, then on: that first part is the
# trunk's copper once more. A branch keeps it so: the tail's part from the
# shared pad to J is always the trunk's (its points, segment layers, widths,
# point vias; no meanders: those are the trunk's), rebuilt whenever either
# line is set. An edit of the tail changes only its own part after J (what
# it gives before J is replaced by the trunk's); the trunk's edit moves J
# with it (J moved: the point that took its place; J gone: the branch goes,
# the tail keeps its route). The paths keep the tails' whole routes, so
# whatever reads paths alone still sees the real copper.
#
# A missing or damaged file gives an empty session (the error is kept to be
# shown); the program must start anyway.

import os
import tomllib
from dataclasses import dataclass, field

FORMAT_VERSION = 1


# the colors given to new virtual layers in turn
VIRTUAL_COLORS = [(255, 200, 0), (0, 220, 120), (255, 90, 160), (120, 160, 255), (255, 140, 40), (180, 110, 255)]


@dataclass
class SandboxItem:
    ref: str                    # a footprint ref, a net name in Session.nets, a folder name in Session.net_folders
    visible: bool = True
    folder: str = ""            # nets: the subfolder ("" = the Sandbox itself)
    virtual: bool = False       # layers: exists only in the untangler, not on the board
    color: tuple = None         # virtual layers: (r, g, b) 0..255


class Folder:
    """The sandbox list of one kind (footprints or nets), over the session's list: order kept, no duplicates."""

    def __init__(self, items):
        self.items = items

    def keys(self):
        return [s.ref for s in self.items]

    def visible(self):
        return [s.ref for s in self.items if s.visible]

    def has(self, key):
        return any(s.ref == key for s in self.items)

    def add(self, keys, folder=""):
        added = [k for k in dict.fromkeys(keys) if not self.has(k)]
        self.items += [SandboxItem(k, True, folder) for k in added]
        return added

    def move(self, keys, folder):
        keys = set(keys)
        for s in self.items:
            if s.ref in keys:
                s.folder = folder

    def remove(self, keys):
        keys = set(keys)
        self.items[:] = [s for s in self.items if s.ref not in keys]

    def set_visible(self, key, visible):
        for s in self.items:
            if s.ref == key:
                s.visible = bool(visible)


DEFAULT_TRACK_WIDTH = 0.1          # mm: the draft width (the final widths come later, in KiCad)
TRACK_WIDTH_MIN, TRACK_WIDTH_MAX = 0.01, 5.0
DEFAULT_VIA = (0.4, 0.25, 0.1)     # mm: diameter (copper), drill (hole), clearance; KiCad's netclass defaults
VIA_PARAMS = ("diameter", "drill", "clearance")
DEFAULT_TUNE = (1.0, 0.4, 100.0)   # a new meander: amplitude (full height), spacing (leg to leg) mm, corner %
DEFAULT_DP_GAP = 0.1               # mm, edge to edge
DEFAULT_DP_TOLERANCE = 0.05        # mm
DEFAULT_CORNER_RADIUS = 0.2        # mm: a corner rounded from the menu / Properties gets this (Project tab)
CORNER_RADIUS_MAX = 50.0
DEFAULT_CLASS = "Default"          # the width class every net has unless given another; its width: track_width


def _fit(values, n, empty):
    """A per-segment / per-point list cut or filled to n."""
    v = list(values or [])[:n]
    return v + [empty] * (n - len(v))


def corner_norm(x):
    """A point's corner radius: 0.0 (square) or a radius in mm, rounded, at most CORNER_RADIUS_MAX."""
    try:
        r = float(x or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return round(min(r, CORNER_RADIUS_MAX), 4) if r > 0 else 0.0


def _at(points, xy, tol=1e-4):
    """The index of the point at xy in points, or None."""
    for i, (x, y) in enumerate(points):
        if abs(x - xy[0]) <= tol and abs(y - xy[1]) <= tol:
            return i
    return None


def tune_error(t):
    """Why (amplitude, spacing[, corner %[, off[, bias %]]]) is no meander, or "" (a link id: "").
    Also takes params()' 6-tuple (its meander flag, 0 / 1, passes the bias range)."""
    if isinstance(t, str):
        return "" if t else "an empty link id"
    a, sp = float(t[0]), float(t[1])
    if not (TRACK_WIDTH_MIN <= a <= 50 and TRACK_WIDTH_MIN <= sp <= 50):
        return f"amplitude and spacing {TRACK_WIDTH_MIN}..50 mm"
    if len(t) > 2 and not 0 <= float(t[2]) <= 100:
        return "corner 0..100 %"
    if any(not -100 <= float(c) <= 100 for c in t[4:]):
        return "bias -100..100 %"
    return ""


def tune_norm(t):
    """A segment's tune entry, normalized: a pair meander's link id (a string) as is; else
    (amplitude, spacing, corner %, off[, bias %[, orthogonal]]): an old two-value meander gets square
    corners, off = 0 (shown); bias / orthogonal only when not 0."""
    if isinstance(t, str):
        return t
    t = tuple(round(float(c), 4) for c in t)
    t = t if len(t) > 2 else t + (0.0,)
    t = t if len(t) > 3 else t + (0.0,)
    t = t[:6]
    while len(t) > 4 and not t[-1]:
        t = t[:-1]
    return t


def _tune_toml(t, q):
    """A tune entry in session.toml: [] | [a, s, corner] | [a, s, corner, 1] (suppressed) |
    [a, s, corner, off, bias] | [a, s, corner, off, bias, 1] (orthogonal) | "PM1"."""
    if not t:
        return "[]"
    if isinstance(t, str):
        return q(t)
    t = tune_norm(t)
    return "[" + ", ".join(repr(c) for c in (t if len(t) > 4 or t[3] else t[:3])) + "]"


def via_error(p):
    """Why (diameter, drill, clearance) is no via, or ""."""
    d, h, c = p
    if not (TRACK_WIDTH_MIN <= h < d <= TRACK_WIDTH_MAX):
        return f"need {TRACK_WIDTH_MIN} <= hole < diameter <= {TRACK_WIDTH_MAX} mm"
    if not 0 <= c <= TRACK_WIDTH_MAX:
        return f"clearance 0..{TRACK_WIDTH_MAX} mm"
    return ""


@dataclass
class Session:
    sandbox: list = field(default_factory=list)          # SandboxItem (footprints), in the order added
    nets: list = field(default_factory=list)             # SandboxItem (net names, with their folder)
    net_folders: list = field(default_factory=list)      # SandboxItem (folder names), in order
    margin: float = 2.0
    track_width: float = DEFAULT_TRACK_WIDTH             # mm: the "Default" width class
    width_classes: dict = field(default_factory=dict)    # name -> mm, besides "Default", in order
    via_default: tuple = DEFAULT_VIA                     # the Default via class (Project tab)
    via_classes: dict = field(default_factory=dict)      # name -> (diameter, drill, clearance), besides Default
    diff_pairs: list = field(default_factory=list)       # [name, net p, net n, gap mm], in order
    pair_tunes: dict = field(default_factory=dict)       # pair link id -> (amplitude, spacing, corner, off, meander,
                                                         # bias, orthogonal)
    dp_tolerance: float = DEFAULT_DP_TOLERANCE           # mm: coupled while no farther than gap + this
    tune_default: tuple = DEFAULT_TUNE                   # a new meander's (amplitude, spacing), Project tab
    corner_radius: float = DEFAULT_CORNER_RADIUS         # a corner rounded gets this radius (mm), Project tab
    net_width: dict = field(default_factory=dict)        # net -> width class name (absent: "Default")
    hidden_classes: list = field(default_factory=list)
    layers: list = field(default_factory=list)           # SandboxItem: the Work layers, in order
    layers_set: bool = False                             # False: not chosen yet (the window puts copper in)
    swaps: list = field(default_factory=list)            # [(pad a, pad b)], in order (see model/swaps.py)
    suppressed_vias: dict = field(default_factory=dict)  # KiCad vias switched off: "x,y" -> net (info)
    paths: dict = field(default_factory=dict)            # path_key(a, b) -> (a, [(x, y)...], [layer], [width class]) per segment
    branches: dict = field(default_factory=dict)         # branch line key -> (trunk line key, (x, y) of J)
    path: str = ""
    error: str = ""

    DATA_DIR = "untangler"          # the tool's folder inside a KiCad project

    @property
    def fps(self):
        return Folder(self.sandbox)

    @property
    def net_folder(self):
        return Folder(self.nets)

    # ---- net subfolders ----
    def folder_names(self):
        return [f.ref for f in self.net_folders]

    def add_net_folder(self, name):
        """A new subfolder; returns an error text or ""."""
        name = name.strip()
        if not name:
            return "empty name"
        if name in self.folder_names():
            return f"a folder {name!r} exists"
        self.net_folders.append(SandboxItem(name))
        return ""

    def rename_net_folder(self, old, new):
        new = new.strip()
        if not new:
            return "empty name"
        if new != old and new in self.folder_names():
            return f"a folder {new!r} exists"
        for f in self.net_folders:
            if f.ref == old:
                f.ref = new
        for n in self.nets:
            if n.folder == old:
                n.folder = new
        return ""

    def delete_net_folder(self, name):
        """The folder goes; its nets stay in the Sandbox itself."""
        self.net_folders = [f for f in self.net_folders if f.ref != name]
        for n in self.nets:
            if n.folder == name:
                n.folder = ""

    def set_folder_visible(self, name, visible):
        for f in self.net_folders:
            if f.ref == name:
                f.visible = bool(visible)

    def visible_nets(self):
        """Nets drawn: the eye open, and their folder's eye open."""
        hidden = {f.ref for f in self.net_folders if not f.visible}
        return [n.ref for n in self.nets if n.visible and n.folder not in hidden]

    # ---- work layers ----
    # ---- width classes (Defines) ----
    def width_class_names(self):
        return [DEFAULT_CLASS] + list(self.width_classes)

    def class_width(self, name):
        return self.track_width if name == DEFAULT_CLASS else self.width_classes.get(name, self.track_width)

    def width_class_of(self, net):
        return self.net_width.get(net, DEFAULT_CLASS)

    def width_of(self, net):
        """mm: the net's track width (its width class's)."""
        return self.class_width(self.width_class_of(net))

    def _class_name_error(self, name, old=None):
        if not name:
            return "empty name"
        if name == DEFAULT_CLASS or (name in self.width_classes and name != old):
            return f"'{name}' exists"
        return ""

    def add_width_class(self, name=None, width=None):
        """A new class (a free name "W1", "W2"... when none given). (name, error)."""
        if name is None:
            n = 1
            while f"W{n}" in self.width_classes:
                n += 1
            name = f"W{n}"
        name = name.strip()
        err = self._class_name_error(name)
        if err:
            return "", err
        self.width_classes[name] = self.track_width if width is None else float(width)
        return name, ""

    def remove_width_class(self, name):
        """Its nets go back to Default; Default itself stays."""
        if name in self.width_classes:
            del self.width_classes[name]
            self.net_width = {n: c for n, c in self.net_width.items() if c != name}
            self._map_seg_widths(lambda c: "" if c == name else c)

    def _map_seg_widths(self, f):
        """Every kept segment width class through f (a removed class: "", a renamed one: the new name)."""
        self._map_paths(3, f)

    def _map_paths(self, idx, f):
        """Every kept per-segment (idx 3: widths) or per-point (idx 4: vias) class through f."""
        for key, v in list(self.paths.items()):
            v = list((tuple(v) + ([], [], [], []))[:7])
            v[idx] = [f(c) for c in v[idx]]
            a, pts, lay, wid, vs, tn, cr = v
            if pts or any(lay) or any(wid) or any(vs) or any(tn) or any(cr):
                self.paths[key] = tuple(v)
            else:
                del self.paths[key]

    # ---- diff pairs (the Diff pairs tab) ----
    def diff_pair_names(self):
        return [d[0] for d in self.diff_pairs]

    def add_diff_pair(self, p="", n="", name=None, gap=DEFAULT_DP_GAP):
        """A new pair (a free name "DP1"... when none given). (name, error)."""
        if name is None:
            k = 1
            while f"DP{k}" in self.diff_pair_names():
                k += 1
            name = f"DP{k}"
        name = name.strip()
        if not name or name in self.diff_pair_names():
            return "", f"'{name}' exists" if name else "empty name"
        for net in (p, n):
            if net and self.pair_of(net) is not None:
                return "", f"{net} is in {self.pair_of(net)[0]} already"
        if p and p == n:
            return "", "two different nets"
        self.diff_pairs.append([name, p, n, float(gap)])
        return name, ""

    def remove_diff_pairs(self, names):
        self.diff_pairs = [d for d in self.diff_pairs if d[0] not in set(names)]

    def pair_of(self, net):
        """The pair [name, p, n, gap] a net is in, or None."""
        return next((d for d in self.diff_pairs if net and net in (d[1], d[2])), None)

    def edit_diff_pair(self, name, what, value):
        """what: "name" | "p" | "n" | "gap". An error text or ""."""
        d = next((d for d in self.diff_pairs if d[0] == name), None)
        if d is None:
            return "no such pair"
        if what == "name":
            value = str(value).strip()
            if value != name and (not value or value in self.diff_pair_names()):
                return f"'{value}' exists" if value else "empty name"
            d[0] = value
        elif what in ("p", "n"):
            value = str(value)
            other = d[2] if what == "p" else d[1]
            if value and value == other:
                return "two different nets"
            if value and self.pair_of(value) not in (None, d):
                return f"{value} is in {self.pair_of(value)[0]} already"
            d[1 if what == "p" else 2] = value
        elif what == "gap":
            if not 0 < float(value) <= TRACK_WIDTH_MAX:
                return f"gap 0..{TRACK_WIDTH_MAX} mm"
            d[3] = float(value)
        else:
            return "unknown field"
        return ""

    # ---- via classes (Defines; Default: the Project tab) ----
    def via_class_names(self):
        return [DEFAULT_CLASS] + list(self.via_classes)

    def via_params(self, name):
        """(diameter, drill, clearance) mm of a via class ("" or Default: the Default one)."""
        return self.via_classes.get(name, self.via_default) if name and name != DEFAULT_CLASS else self.via_default

    def add_via_class(self):
        n = 1
        while f"V{n}" in self.via_classes:
            n += 1
        self.via_classes[f"V{n}"] = tuple(self.via_default)
        return f"V{n}"

    def remove_via_class(self, name):
        if name in self.via_classes:
            del self.via_classes[name]
            self._map_paths(4, lambda c: "" if c == name else c)

    def rename_via_class(self, old, new):
        new = new.strip()
        if old not in self.via_classes:
            return "Default keeps its name" if old == DEFAULT_CLASS else "no such class"
        if new == old:
            return ""
        if not new:
            return "empty name"
        if new == DEFAULT_CLASS or new in self.via_classes:
            return f"'{new}' exists"
        self.via_classes = {(new if k == old else k): v for k, v in self.via_classes.items()}
        self._map_paths(4, lambda c: new if c == old else c)
        return ""

    def set_via_param(self, name, idx, value):
        """One of diameter (0), drill (1), clearance (2) of a class; an error text or ""."""
        cur = list(self.via_params(name))
        cur[idx] = float(value)
        err = via_error(cur)
        if err:
            return err
        if name == DEFAULT_CLASS:
            self.via_default = tuple(cur)
        elif name in self.via_classes:
            self.via_classes[name] = tuple(cur)
        else:
            return "no such class"
        return ""

    def rename_width_class(self, old, new):
        new = new.strip()
        if old not in self.width_classes:
            return "no such class" if old != DEFAULT_CLASS else "Default keeps its name"
        if new == old:
            return ""
        err = self._class_name_error(new, old)
        if err:
            return err
        self.width_classes = {(new if k == old else k): v for k, v in self.width_classes.items()}
        self.net_width = {n: (new if c == old else c) for n, c in self.net_width.items()}
        self._map_seg_widths(lambda c: new if c == old else c)
        return ""

    def set_class_width(self, name, width):
        if not TRACK_WIDTH_MIN <= width <= TRACK_WIDTH_MAX:
            return f"width {TRACK_WIDTH_MIN}..{TRACK_WIDTH_MAX} mm"
        if name == DEFAULT_CLASS:
            self.track_width = float(width)
        elif name in self.width_classes:
            self.width_classes[name] = float(width)
        else:
            return "no such class"
        return ""

    def set_net_width_class(self, nets, name):
        for n in nets:
            if name == DEFAULT_CLASS or name not in self.width_classes:
                self.net_width.pop(n, None)
            else:
                self.net_width[n] = name

    def layer_names(self):
        return [l.ref for l in self.layers]

    def add_layers(self, names):
        have = set(self.layer_names())
        added = [n for n in dict.fromkeys(names) if n not in have]
        self.layers += [SandboxItem(n) for n in added]
        self.layers_set = True
        return added

    def remove_layers(self, names):
        """Board layers go back to Others; virtual ones stay (they are deleted, not removed). Returns those kept."""
        names = set(names)
        kept = [l.ref for l in self.layers if l.ref in names and l.virtual]
        self.layers = [l for l in self.layers if l.ref not in names or l.virtual]
        self.layers_set = True
        return kept

    def move_layers(self, names, target, after=False):
        """Put the Work layers `names` (their order kept) before / after `target`; "" = at the end."""
        names = [n for n in dict.fromkeys(names) if n in self.layer_names() and n != target]
        moving = [l for n in names for l in self.layers if l.ref == n]
        rest = [l for l in self.layers if l.ref not in set(names)]
        idx = len(rest)
        for i, l in enumerate(rest):
            if l.ref == target:
                idx = i + (1 if after else 0)
        self.layers = rest[:idx] + moving + rest[idx:]
        self.layers_set = True

    def layers_shown(self):
        """Every layer drawn (board and virtual): in Work layers with the eye open."""
        return [l.ref for l in self.layers if l.visible]

    def copper_shown(self):
        """The board layers drawn, top of the list first: in Work layers, eye open, not virtual."""
        return [l.ref for l in self.layers if l.visible and not l.virtual]

    def set_layer_visible(self, name, visible):
        for l in self.layers:
            if l.ref == name:
                l.visible = bool(visible)
        self.layers_set = True

    def add_virtual_layer(self, name, taken=()):
        """A new virtual layer at the end of Work layers; `taken`: the board's layer names. Error text or ""."""
        name = name.strip()
        if not name:
            return "empty name"
        if name in self.layer_names() or name in set(taken):
            return f"a layer {name!r} exists"
        used = {l.color for l in self.layers if l.virtual}
        color = next((c for c in VIRTUAL_COLORS if c not in used), VIRTUAL_COLORS[len(used) % len(VIRTUAL_COLORS)])
        self.layers.append(SandboxItem(name, True, "", True, color))
        self.layers_set = True
        return ""

    def rename_virtual_layer(self, old, new, taken=()):
        new = new.strip()
        if not new:
            return "empty name"
        if new != old and (new in self.layer_names() or new in set(taken)):
            return f"a layer {new!r} exists"
        for l in self.layers:
            if l.ref == old and l.virtual:
                l.ref = new
        return ""

    def set_layer_color(self, name, color):
        for l in self.layers:
            if l.ref == name and l.virtual:
                l.color = tuple(int(c) for c in color[:3])

    def delete_virtual_layer(self, name):
        self.layers = [l for l in self.layers if not (l.ref == name and l.virtual)]

    # ---- footprints (short names) ----
    def refs(self):
        return self.fps.keys()

    def visible_refs(self):
        return self.fps.visible()

    def has(self, ref):
        return self.fps.has(ref)

    def add(self, refs):
        return self.fps.add(refs)

    def remove(self, refs):
        self.fps.remove(refs)

    def set_visible(self, ref, visible):
        self.fps.set_visible(ref, visible)

    # ---- paths ----
    def set_path(self, a, b, points, layers=None, widths=None, vias=None, tunes=None, corners=None):
        """The points of the line a -> b (listed from a), its segments' layers and width classes, its
        points' via classes and corner radii; nothing of these = a plain straight line again (nothing kept). A branch line
        (see Branches): only its part after J is taken, the part before is the trunk's."""
        key = "|".join(sorted((a, b)))
        old = self.paths.get(key)
        n = len(points) + 1
        lay = [str(x or "") for x in (layers or [])][:n]
        lay += [""] * (n - len(lay))
        known = set(self.width_class_names())
        wid = [str(x or "") if str(x or "") in known else "" for x in (widths or [])][:n]
        wid += [""] * (n - len(wid))
        vs = [str(x or "") if str(x or "") in self.via_classes else "" for x in (vias or [])][:n + 1]
        vs += [""] * (n + 1 - len(vs))
        tn = [tune_norm(t) if t and not tune_error(t) else None
              for t in (tunes or [])][:n]
        tn += [None] * (n - len(tn))
        cr = [corner_norm(x) for x in (corners or [])][:n + 1]
        cr += [0.0] * (n + 1 - len(cr))
        if key in self.branches:
            if not points:
                self.branches.pop(key)
            else:
                lists = [[tuple(p) for p in points], lay, wid, vs, tn, cr]
                self._sync_branch(key, lists if a == self.branch_pad(key) else [x[::-1] for x in lists])
                return
        if points or any(lay) or any(wid) or any(vs) or any(tn) or any(cr):
            self.paths[key] = (a, [(round(float(x), 4), round(float(y), 4)) for x, y in points], lay, wid, vs, tn,
                               cr)
        else:
            self.paths.pop(key, None)
        self._trunk_changed(key, old)

    # ---- branches ----
    def branch_pad(self, key, trunk=None):
        """The pad a branch line shares with its trunk (or with `trunk`), or ""."""
        trunk = trunk or self.branches.get(key, ("",))[0]
        shared = set(key.split("|")) & set(trunk.split("|")) if trunk else set()
        return next(iter(shared)) if len(shared) == 1 else ""

    def oriented(self, key, start):
        """[mid, layers, widths, vias, tunes, corners] of the kept path `key`, listed from pad `start` (full
        lengths)."""
        v = self.paths.get(key)
        a, pts, lay, wid, vs, tn, cr = (tuple(v) + ([], [], [], [], []))[:7] if v else (start, [], [], [], [], [], [])
        n = len(pts) + 1
        out = [[tuple(p) for p in pts], _fit(lay, n, ""), _fit(wid, n, ""), _fit(vs, n + 1, ""), _fit(tn, n, None),
               _fit(cr, n + 1, 0.0)]
        return out if a == start else [x[::-1] for x in out]

    def junctions(self, trunk):
        """[(branch key, (x, y))] of the branches leaving line `trunk`."""
        return [(k, at) for k, (t, at) in self.branches.items() if t == trunk]

    def branch(self, key, trunk, at):
        """Line `key` becomes a branch of line `trunk` at J = `at` (a point of the trunk). Its part from
        the shared pad: the trunk's to J; its own: what it had after J (J one of its points), else what
        it had beyond the points it shared with the trunk. Returns an error text or ""."""
        pad = self.branch_pad(key, trunk)
        if key == trunk or not pad:
            return "the two lines share no pad"
        t = trunk
        while t in self.branches:
            t = self.branches[t][0]
            if t == key:
                return f"{trunk} is already a branch of {key}"
        tm = self.oriented(trunk, pad)[0]
        j = _at(tm, at)
        if j is None:
            return "J must be a point of the trunk (not a pad)"
        cur = self.oriented(key, pad)
        jj = _at(cur[0], tm[j])
        if jj is None:                          # J is not one of its points: it leaves after the shared ones
            on = {(round(x, 4), round(y, 4)) for x, y in tm[:j + 1]}
            lead = 0
            while lead < len(cur[0]) and (round(cur[0][lead][0], 4), round(cur[0][lead][1], 4)) in on:
                lead += 1
            jj = lead - 1
        if any(cur[4][:jj + 1]):
            return "its part along the trunk has a meander: take it away first"
        self.branches[key] = (trunk, tuple(tm[j]))
        self._sync_branch(key, cur, jj)
        return ""

    def unbranch(self, key):
        """Line `key` is a plain line again (its route as it is now)."""
        self.branches.pop(key, None)

    def _sync_branch(self, key, cur=None, jj=None):
        """The branch line's part up to J made the trunk's; its own part (after J) from cur ([mid, layers,
        widths, vias, tunes, corners] from the shared pad; else the kept one): after J where J is in it, else after
        point jj (else after the point where the kept route has J). J no longer on the trunk: unbranched."""
        trunk, at = self.branches[key]
        pad = self.branch_pad(key)
        tm, tl, tw, tv, tt, tc = self.oriented(trunk, pad)
        j = _at(tm, at)
        if j is None or not pad:
            self.branches.pop(key, None)
            return
        kept = self.oriented(key, pad)
        cur = cur or kept
        k = _at(cur[0], at)
        if k is None:
            k = jj if jj is not None else _at(kept[0], at)
        if k is None:                           # nowhere to cut: the whole own route after J
            k = -1
        m, l, w, v, t = cur[:5]
        c = cur[5] if len(cur) > 5 else _fit([], len(m) + 2, 0.0)
        mid = tm[:j + 1] + [tuple(p) for p in m[k + 1:]]
        old = self.paths.get(key)
        self.paths[key] = (pad, [(round(float(x), 4), round(float(y), 4)) for x, y in mid],
                           tl[:j + 1] + list(l[k + 1:]), tw[:j + 1] + list(w[k + 1:]),
                           tv[:j + 2] + list(v[k + 2:]), [None] * (j + 1) + list(t[k + 1:]),
                           tc[:j + 2] + list(c[k + 2:]))
        self._trunk_changed(key, old)

    def _trunk_changed(self, key, old):
        """Line `key` was set (its kept path before: old): the branches leaving it follow J."""
        for tail, at in self.junctions(key):
            pad = self.branch_pad(tail)
            new = self.oriented(key, pad)[0]
            if _at(new, at) is None:
                before = [tuple(p) for p in (old[1] if old else [])]
                if old and old[0] != pad:
                    before = before[::-1]
                i = _at(before, at)
                moved = None
                if i is not None and len(before) == len(new):
                    moved = new[i]
                else:
                    seen = {(round(x, 4), round(y, 4)) for x, y in before}
                    fresh = [p for p in new if (round(p[0], 4), round(p[1], 4)) not in seen]
                    if fresh:
                        moved = min(fresh, key=lambda p: (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2)
                if moved is None:
                    self.branches.pop(tail, None)
                    continue
                kept_k = _at(self.oriented(tail, pad)[0], at)
                self.branches[tail] = (key, tuple(moved))
                self._sync_branch(tail, None, kept_k)
            else:
                self._sync_branch(tail)

    def path_tunes(self, a, b):
        """The kept segment meanders of the line a -> b, listed from a ([] = none kept)."""
        v = self.paths.get("|".join(sorted((a, b))))
        if not v or len(v) < 6:
            return []
        return list(v[5]) if v[0] == a else list(reversed(v[5]))

    def path_vias(self, a, b):
        """The kept point via classes of the line a -> b, listed from a ([] = none kept)."""
        v = self.paths.get("|".join(sorted((a, b))))
        if not v or len(v) < 5:
            return []
        return list(v[4]) if v[0] == a else list(reversed(v[4]))

    def path_corners(self, a, b):
        """The kept point corner radii of the line a -> b, listed from a ([] = none kept)."""
        v = self.paths.get("|".join(sorted((a, b))))
        if not v or len(v) < 7:
            return []
        return list(v[6]) if v[0] == a else list(reversed(v[6]))

    def path_widths(self, a, b):
        """The kept segment width classes of the line a -> b, listed from a ([] = none kept)."""
        v = self.paths.get("|".join(sorted((a, b))))
        if not v or len(v) < 4:
            return []
        return list(v[3]) if v[0] == a else list(reversed(v[3]))

    def new_pair_tune_id(self):
        used = set(self.pair_tunes) | {t for v in self.paths.values() if len(v) > 5 for t in v[5] if isinstance(t, str)}
        k = 1
        while f"PM{k}" in used:
            k += 1
        return f"PM{k}"

    def branches_copy(self):
        return dict(self.branches)

    def paths_copy(self):
        return {k: (v[0], list(v[1]), list(v[2]), list(v[3]) if len(v) > 3 else [], list(v[4]) if len(v) > 4 else [],
                    list(v[5]) if len(v) > 5 else [], list(v[6]) if len(v) > 6 else []) for k, v in self.paths.items()}

    # ---- file ----
    @staticmethod
    def path_for(project_dir):
        return os.path.join(project_dir, Session.DATA_DIR, "session.toml")

    @classmethod
    def load(cls, path):
        s = cls(path=path)
        if not os.path.isfile(path):
            return s
        try:
            with open(path, "rb") as f:
                d = tomllib.load(f)
            s.margin = float(d.get("margin", 2.0))
            tw = float(d.get("track_width", DEFAULT_TRACK_WIDTH))
            s.track_width = tw if TRACK_WIDTH_MIN <= tw <= TRACK_WIDTH_MAX else DEFAULT_TRACK_WIDTH
            s.hidden_classes = [str(c) for c in d.get("hidden_classes", [])]
            s.sandbox = [SandboxItem(str(it["ref"]), bool(it.get("visible", True))) for it in d.get("sandbox", [])]
            s.net_folders = [SandboxItem(str(it["name"]), bool(it.get("visible", True)))
                             for it in d.get("net_folders", [])]
            names = set(s.folder_names())
            s.nets = [SandboxItem(str(it["name"]), bool(it.get("visible", True)),
                                  str(it.get("folder", "")) if str(it.get("folder", "")) in names else "")
                      for it in d.get("nets", [])]
            s.layers_set = bool(d.get("layers_set", False))
            s.layers = []
            for it in d.get("layers", []):
                virtual = bool(it.get("virtual", False))
                c = it.get("color")
                color = tuple(int(x) for x in c[:3]) if virtual and isinstance(c, list) and len(c) >= 3 else None
                if virtual and color is None:
                    color = VIRTUAL_COLORS[0]
                s.layers.append(SandboxItem(str(it["name"]), bool(it.get("visible", True)), "", virtual, color))
            for it in d.get("width_classes", []):
                name, wd = str(it["name"]).strip(), float(it["width"])
                if name and name != DEFAULT_CLASS and TRACK_WIDTH_MIN <= wd <= TRACK_WIDTH_MAX:
                    s.width_classes[name] = wd
            vd = tuple(float(d.get(f"via_{k}", DEFAULT_VIA[i])) for i, k in enumerate(VIA_PARAMS))
            s.via_default = vd if not via_error(vd) else DEFAULT_VIA
            for it in d.get("via_classes", []):
                name = str(it["name"]).strip()
                vp = tuple(float(it[k]) for k in VIA_PARAMS)
                if name and name != DEFAULT_CLASS and not via_error(vp):
                    s.via_classes[name] = vp
            td = (float(d.get("tune_amplitude", DEFAULT_TUNE[0])), float(d.get("tune_spacing", DEFAULT_TUNE[1])),
                  float(d.get("tune_corner", DEFAULT_TUNE[2])))
            s.tune_default = td if not tune_error(td) else DEFAULT_TUNE
            tol = float(d.get("dp_tolerance", DEFAULT_DP_TOLERANCE))
            s.dp_tolerance = tol if 0 <= tol <= TRACK_WIDTH_MAX else DEFAULT_DP_TOLERANCE
            cr = float(d.get("corner_radius", DEFAULT_CORNER_RADIUS))
            s.corner_radius = cr if 0 < cr <= CORNER_RADIUS_MAX else DEFAULT_CORNER_RADIUS
            for it in d.get("diff_pairs", []):
                name, gap = str(it["name"]).strip(), float(it.get("gap", DEFAULT_DP_GAP))
                if name and name not in s.diff_pair_names() and 0 < gap <= TRACK_WIDTH_MAX:
                    s.diff_pairs.append([name, str(it.get("p", "")), str(it.get("n", "")), gap])
            for it in d.get("net_width_class", []):
                if str(it["class"]) in s.width_classes:
                    s.net_width[str(it["net"])] = str(it["class"])
            s.swaps = [(str(it["a"]), str(it["b"])) for it in d.get("swaps", [])]
            s.suppressed_vias = {f"{float(it['x']):.4f},{float(it['y']):.4f}": str(it.get("net", ""))
                                 for it in d.get("suppressed_vias", [])}
            for it in d.get("pair_meanders", []):
                t = (float(it["amplitude"]), float(it["spacing"]), float(it.get("corner", 0.0)),
                     1.0 if it.get("off") else 0.0, 1.0 if it.get("meander", True) else 0.0,
                     float(it.get("bias", 0.0)), 1.0 if it.get("orientation") == "orthogonal" else 0.0)
                if str(it["id"]) and not tune_error(t):
                    s.pair_tunes[str(it["id"])] = t
            for it in d.get("paths", []):
                s.set_path(str(it["a"]), str(it["b"]), [(float(x), float(y)) for x, y in it.get("points", [])],
                           [str(x) for x in it.get("layers", [])], [str(x) for x in it.get("widths", [])],
                           [str(x) for x in it.get("vias", [])],
                           [tuple(float(v) for v in x) if isinstance(x, list) and 2 <= len(x) <= 6 else
                            x if isinstance(x, str) and x else None for x in it.get("tunes", [])],
                           [float(x) for x in it.get("corners", [])])
            for it in d.get("branches", []):
                key, trunk = str(it["line"]), str(it["trunk"])
                if key in s.paths and trunk in s.paths:
                    s.branch(key, trunk, (float(it["x"]), float(it["y"])))
        except (OSError, ValueError, KeyError, TypeError) as error:     # TOMLDecodeError is a ValueError
            return cls(path=path, error=f"{path}: {error}")
        return s

    def dumps(self):
        q = lambda t: '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'
        b = lambda v: "true" if v else "false"
        out = [f"version = {FORMAT_VERSION}", f"margin = {self.margin!r}", f"track_width = {self.track_width!r}",
               "hidden_classes = [" + ", ".join(q(c) for c in self.hidden_classes) + "]"] + \
              [f"via_{k} = {self.via_default[i]!r}" for i, k in enumerate(VIA_PARAMS)] + \
              [f"dp_tolerance = {self.dp_tolerance!r}", f"tune_amplitude = {self.tune_default[0]!r}",
               f"tune_spacing = {self.tune_default[1]!r}", f"tune_corner = {self.tune_default[2]!r}",
               f"corner_radius = {self.corner_radius!r}"] + \
              (["layers_set = true"] if self.layers_set else []) + [""]
        for it in self.sandbox:
            out += ["[[sandbox]]", f"ref = {q(it.ref)}", f"visible = {b(it.visible)}", ""]
        for it in self.net_folders:
            out += ["[[net_folders]]", f"name = {q(it.ref)}", f"visible = {b(it.visible)}", ""]
        for it in self.nets:
            out += ["[[nets]]", f"name = {q(it.ref)}", f"visible = {b(it.visible)}"] + \
                   ([f"folder = {q(it.folder)}"] if it.folder else []) + [""]
        for it in self.layers:
            out += ["[[layers]]", f"name = {q(it.ref)}", f"visible = {b(it.visible)}", f"virtual = {b(it.virtual)}"] + \
                   ([f"color = [{', '.join(str(int(c)) for c in it.color)}]"] if it.virtual and it.color else []) + [""]
        for name, wd in self.width_classes.items():
            out += ["[[width_classes]]", f"name = {q(name)}", f"width = {wd!r}", ""]
        for name, vp in self.via_classes.items():
            out += ["[[via_classes]]", f"name = {q(name)}"] + [f"{k} = {vp[i]!r}" for i, k in enumerate(VIA_PARAMS)] + [""]
        for name, p, n, gap in self.diff_pairs:
            out += ["[[diff_pairs]]", f"name = {q(name)}", f"p = {q(p)}", f"n = {q(n)}", f"gap = {gap!r}", ""]
        for pid, t in self.pair_tunes.items():
            a_, s_, c_, off, me, bi, orth = (tuple(t) + (0.0,) * 4)[:7]
            out += ["[[pair_meanders]]", f"id = {q(pid)}", f"amplitude = {a_!r}", f"spacing = {s_!r}",
                    f"corner = {c_!r}", f"off = {b(off)}", f"meander = {b(me)}"] + \
                   ([f"bias = {float(bi)!r}"] if bi else []) + (['orientation = "orthogonal"'] if orth else []) + [""]
        for net in sorted(self.net_width):
            out += ["[[net_width_class]]", f"net = {q(net)}", f"class = {q(self.net_width[net])}", ""]
        for a, b2 in self.swaps:
            out += ["[[swaps]]", f"a = {q(a)}", f"b = {q(b2)}", ""]
        for key in sorted(self.suppressed_vias):
            x, y = key.split(",")
            out += ["[[suppressed_vias]]", f"x = {x}", f"y = {y}", f"net = {q(self.suppressed_vias[key])}", ""]
        for key in sorted(self.branches):
            trunk, (x, y) = self.branches[key]
            out += ["[[branches]]", f"line = {q(key)}", f"trunk = {q(trunk)}", f"x = {x!r}", f"y = {y!r}", ""]
        for key in sorted(self.paths):
            a, pts, lay, wid, vs, tn, cr = (tuple(self.paths[key]) + ([], [], [], []))[:7]
            other = key.split("|")[1] if key.split("|")[0] == a else key.split("|")[0]
            out += ["[[paths]]", f"a = {q(a)}", f"b = {q(other)}",
                    "points = [" + ", ".join(f"[{x!r}, {y!r}]" for x, y in pts) + "]"] + \
                   (["layers = [" + ", ".join(q(x) for x in lay) + "]"] if any(lay) else []) + \
                   (["widths = [" + ", ".join(q(x) for x in wid) + "]"] if any(wid) else []) + \
                   (["vias = [" + ", ".join(q(x) for x in vs) + "]"] if any(vs) else []) + \
                   (["tunes = [" + ", ".join(_tune_toml(t, q) for t in tn) + "]"]
                    if any(tn) else []) + \
                   (["corners = [" + ", ".join(repr(float(x)) for x in cr) + "]"] if any(cr) else []) + [""]
        return "\n".join(out)

    def save(self):
        """Atomic write; returns an error text or ""."""
        if not self.path:
            return "no session path"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8", newline="\n") as f:
                f.write(self.dumps())
            os.replace(temp, self.path)
        except OSError as error:
            return f"{self.path}: {error}"
        return ""
