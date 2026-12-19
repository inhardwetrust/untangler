# sandbox_view.py
#
# The Sandbox: a QGraphicsView of the visible sandbox footprints, the existing
# copper around them (one layer, view only), the board outline (Edge.Cuts)
# and the connection lines.
# 1 scene unit = 1 mm, y down (KiCad's).
#
# Selection: nets (`selected`) and objects of their lines (`objects`): a
# segment ("seg", line key, segment index) or a point ("pt", line key, index
# in points(): 0 = pad a, the last = pad b). The points of the selected nets
# are shown as squares (the ends small and grey: they do not move); a
# selected object is drawn yellow. Any change made here emits
# `selection_changed`.
# Layers: a segment on a hidden layer is not drawn (nor its points, nor
# picked); see layer_shown. KiCad pads on hidden layers go the same way
# (`hidden_pads`, in _apply_copper).
# A segment with a layer is drawn as a track: the layer's color
# (`layer_colors`), real width in mm (`track_width`, the project's default;
# it scales with the zoom like KiCad's tracks), the thin net-colored line
# over it while the track is NET_LINE_PX wide on screen or more (zoomed
# out further: the layer's color alone; a picked net keeps its line); a
# point that is a via (see connections.py) gets a ring.
#
# Mouse:
# - wheel zooms at the cursor; middle or right drag pans; F / Home fits;
# - left click on a point or a line selects it and its net (where several
#   points lie, an end of the picked segment wins, and the segment's pick
#   goes: a drag moves only that point); Ctrl+click adds
#   it to / takes it from the selection; a click on nothing clears;
# - double click on a line adds a point there (the net gets selected);
#   double click on a point removes it;
# - left drag of a point of the selected net moves it; left drag of a line
#   (not on a point) moves that segment parallel, both its ends with it; an
#   end on a pad stays and a new point is made there, so the pad joins the
#   moved segment. On release `path_changed(a, b, points, layers)` (the
#   line's points and segment layers from pad a). A press without a move
#   (< DRAG_PX) only selects;
# - Shift+click on a segment adds it (any number, of at most two nets: a
#   third net drops the net picked longest ago; a plain click before counts
#   as the first); Shift+click on a picked one takes it away. Segments of
#   two nets are what a schematic swap works on;
# - right click (no drag) on a segment picks it alone (on one of a picked
#   pair: the pair stays) and emits
#   `segment_menu(key, segment index, global position)`: the window shows
#   the Layer menu;
# - a click on a KiCad pad (no point, no line there) picks the pad: outlined
#   yellow, its pin and net go to Properties;
# - Esc clears the selection. Hover: the pad and net go to `hovered`.

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView)

from model.board import union_box
from model.corners import apply_corners
from model.tuning import resolve
from model.pairs import coupled_runs, zigzag
from model.connections import (insert_point, join_values, point_inserted, point_removed, points_after_segment_move,
                               remove_point, split_values, tunes_after_segment_move, tunes_join, tunes_split)

BACKGROUND = QColor(0, 16, 35)
LAYER_COLORS = {"F.Cu": (200, 52, 52), "B.Cu": (77, 127, 196)}
OTHER_COPPER = (120, 160, 80)
PAD_DEFAULT = (190, 160, 60)
LINE_DEFAULT = (200, 200, 200)
VIA_COLOR = (170, 170, 170)
PICKED = QColor(255, 230, 0)            # a selected object
SWAPPED = (255, 150, 0)                 # the ring of a pad whose net a local swap changed
THROUGH_PAD = (227, 183, 46)            # a pad on every copper layer, in copper colors (KiCad's "through-hole pads")
TRACK_ALPHA = 200                       # a segment with a layer: its track, in the layer's color
VIA_DEFAULT = (0.4, 0.25, 0.1)          # mm: diameter, drill, clearance when no via_params is given
CLEARANCE_RGB = (200, 200, 200)         # the clearance circle around a via point
PAD_CLEAR_NEAR = 0.5                    # mm: a pad this close to a selected line (edge to edge) shows its clearance
NET_LINE_PX = 5                         # a track narrower than this on screen: no net-colored center line
COUPLED_RGB, COUPLED_ALPHA = (255, 255, 255), 150   # the zigzag between two coupled segments of a pair
JUNCTION_RGB = (255, 0, 255)            # a branch point (J) on a trunk
OUTLINE_RGB = (208, 210, 205)           # the board outline (Edge.Cuts), KiCad's default color
OUTLINE_PX = 1.5                        # its width on screen
PICK_PX = 5                             # how close (pixels) a click must be to a line or a point
HANDLE_PX = 4                           # half size of a point's square
DRAG_PX = 3                             # a segment drag starts after this many pixels

Z_COPPER_B, Z_COPPER_F, Z_VIA, Z_PAD, Z_LINE, Z_SELECTED, Z_HIGHLIGHT, Z_HANDLE, Z_LABEL = 1, 2, 3, 4, 5, 6, 7, 8, 9
Z_PAD_TEXT = Z_PAD + 0.5                # pad number / net: over the pad, under the lines
Z_OUTLINE = 0.5                         # the board outline: under the copper
PAD_TEXT_PX = 4                         # a pad's number / net shows once its letters are this tall on screen
_TEXT_FONT = QFont("Segoe UI")
_TEXT_FONT.setPixelSize(100)            # drawn big, scaled down into the pad (crisp at any zoom)


def _qc(rgb, alpha=255):
    return QColor(rgb[0], rgb[1], rgb[2], alpha)


def pad_path(p, grow=0.0):
    """The pad's outline in scene coordinates; `grow` mm: the outline moved out by that much (a clearance:
    the corners round by it, as KiCad measures). Trapezoid / chamfered / custom: their box."""
    path = QPainterPath()
    if p.shape == "circle":
        r = max(p.sx, p.sy) / 2 + grow
        path.addEllipse(QPointF(p.x, p.y), r, r)
        return path
    rect = QRectF(-p.sx / 2 - grow, -p.sy / 2 - grow, p.sx + 2 * grow, p.sy + 2 * grow)
    if p.shape == "oval":
        r = min(p.sx, p.sy) / 2 + grow
        path.addRoundedRect(rect, r, r)
    elif p.shape == "roundrect":
        r = min(p.sx, p.sy) * p.rratio + grow
        path.addRoundedRect(rect, r, r)
    elif grow > 0:
        path.addRoundedRect(rect, grow, grow)
    else:
        path.addRect(rect)
    t = QTransform()
    t.translate(p.x, p.y)
    t.rotate(-p.angle)                  # KiCad angles turn counter-clockwise on screen (y down)
    return t.map(path)


SUPPRESSED = (140, 140, 140)            # a suppressed KiCad via: grey, see-through
NC_OPACITY = 0.3                        # a pad connected to nothing in KiCad


def via_key(v):
    """A KiCad via's key in the session: its position, "x,y" in mm (two vias never share one)."""
    return f"{v.x:.4f},{v.y:.4f}"


def pie_path(x, y, r, n, i, hole=0.0):
    """Slice i of n of a disc at (x, y) (a ring when hole > 0), starting at the top, clockwise on screen."""
    path = QPainterPath()
    rect = QRectF(x - r, y - r, 2 * r, 2 * r)
    start, span = 90 - 360 * i / n, -360 / n
    path.moveTo(x, y)
    path.arcTo(rect, start, span)
    path.closeSubpath()
    if hole > 0:
        h = QPainterPath()
        h.addEllipse(QPointF(x, y), hole, hole)
        path = path.subtracted(h)
    return path


def _polyline_item(pts):
    path = QPainterPath(QPointF(*pts[0]))
    for p in pts[1:]:
        path.lineTo(QPointF(*p))
    it = QGraphicsPathItem(path)
    it.setBrush(Qt.NoBrush)
    return it


def _box_seg_dist(x0, y0, x1, y1, hw, hh):
    """Distance from the box |x| <= hw, |y| <= hh to the segment (x0, y0)-(x1, y1); 0 when they meet."""
    t0, t1, dx, dy = 0.0, 1.0, x1 - x0, y1 - y0
    for p, q in ((-dx, x0 + hw), (dx, hw - x0), (-dy, y0 + hh), (dy, hh - y0)):     # Liang-Barsky clip
        if p == 0:
            if q < 0:
                break
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
    else:
        if t0 <= t1:
            return 0.0
    out = [math.hypot(max(abs(x) - hw, 0.0), max(abs(y) - hh, 0.0)) for x, y in ((x0, y0), (x1, y1))]
    out += [_seg_dist(cx, cy, x0, y0, x1, y1)[0] for cx in (-hw, hw) for cy in (-hh, hh)]
    return min(out)


def _seg_dist(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - x0 - t * dx, py - y0 - t * dy), t


class SandboxView(QGraphicsView):
    hovered = Signal(str)              # status text for the pad under the cursor ("" when none)
    net_clicked = Signal(str)           # a click selected this net ("" = none)
    selection_changed = Signal()        # nets or objects changed by the mouse / keys
    segment_menu = Signal(str, int, QPoint)   # a right click on a segment: line key, segment, global pos
    pad_menu = Signal(str, QPoint)            # a right click on a KiCad pad (no line there): "U6.B8", global pos
    point_menu = Signal(str, int, QPoint)     # a right click on a point (a shown handle): line key, index in points()
    via_menu = Signal(str, QPoint)            # a right click on a KiCad via (no line there): its key, global pos
    path_changed = Signal(str, str, list, list, list, list, list, list)   # a, b, points, layers, widths, point
                                        # vias, tunes, point corners
    paths_changed = Signal(list)        # [(a, b, points, layers, widths, vias, tunes, corners)]: a drag that moved
                                        # pair twins

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.overlays = []              # panels floating over the view; each has place()
        self.copper_layers = None       # layer names drawn, top first; None = all
        self.active_layer = ""          # the layer picked in the Layers panel: drawn over the others (as KiCad)
        self.setRenderHint(QPainter.Antialiasing)
        self.setBackgroundBrush(BACKGROUND)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        self.setOptimizationFlags(QGraphicsView.DontSavePainterState | QGraphicsView.DontAdjustForAntialiasing)
        self.setMouseTracking(True)
        self.scale(20, 20)
        self.board = None
        self.pads = []                  # the drawn pads (for hover)
        self.lines = []                 # the drawn connection lines
        self.copper_items, self.line_items = [], []
        self.handles = []               # (item, line index, point index)
        self.selected = set()           # the selected nets
        self.pair_glow = set()          # the pair partners of the selected nets: drawn highlighted too
        self.objects = set()            # ("seg" | "pt", line key, index) of the selected nets' lines
        self.layer_colors = {}          # layer name -> (r, g, b): the track of a segment on it
        self.track_width = 0.1          # mm: a segment with a layer is drawn as a track this wide
        self.width_of = None            # f(net) -> mm: the net's width class; None: track_width for all
        self.class_width = None         # f(width class) -> mm: a segment's own class
        self.via_params = None          # f(via class) -> (diameter, drill, clearance) mm; "" = Default
        self.diff_pairs = []            # [(net p, net n, gap mm)]: both nets chosen
        self.pair_tunes = {}            # pair meander links (the session's)
        self.shapes = {}                # (line key, segment) -> tuning.Shape: the meanders as drawn
        self.drawn = {}                 # (line key, segment) -> polyline: a segment a rounded corner changed
        self.corner_info = {}           # (line key, point) -> a rounded corner's facts (model/corners.py)
        self.dp_tolerance = 0.05        # mm: coupled while centers <= gap + (w1 + w2) / 2 + this
        self.pair_items = []            # the zigzags drawn
        self.shown_layers = None        # layers whose outlines are drawn (Work layers, eye open); None = all
        self.layer_order = []           # Work layers, top of the list first: how segments stack
        self.index = {}                 # line key -> line index
        self.swapped_pads = set()       # pad ids ("U6.B8") whose net a local swap changed: ringed
        self.pad_colors = "net"         # "net": the netclass colors; "copper": the pad's copper layer color
        self.picked_pad = ""            # a KiCad pad picked by a click ("U6.B8"), shown in Properties
        self.via_items = {}             # via key -> (Via, its items)
        self.nc_pads = []               # pads connected to nothing in KiCad: drawn see-through
        self.suppressed_vias = set()    # via keys drawn grey and see-through (see via_key)
        self.pad_texts = []             # (text item, "number" | "net", its letters' height in mm, pad)
        self.pad_items = []             # (pad, its items: shape, slices, swap ring, text)
        self.hidden_pads = set()        # id(pad) of the pads on no shown layer (their eyes closed)
        self._cur_pad = None            # while building: the current pad's item list
        self.show_pad_text = True
        self._pad_mark = None
        self.pad_clear_items = []       # the dashed clearances of the pads near the selection
        self._pair = []                 # the segments picked with Shift, in order (at most 2)
        self.show_copper, self.show_lines = True, True
        self.highlight = None
        self.content_box = None
        self._pan = None
        self._drag = None               # [line index, point index, moved] while a point is dragged
        self._seg = None                # a segment press / drag, see _segment_*
        self._pens = {}

    def _pen(self, col, alpha, w, cosmetic=False):
        key = (col, alpha, w, cosmetic)
        if key not in self._pens:
            p = QPen(_qc(col, alpha), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setCosmetic(cosmetic)
            self._pens[key] = p
        return self._pens[key]

    # ---- content ----
    def build(self, board, refs, lines, margin):
        """Draw the footprints `refs` (visible ones), their surrounding copper and `lines`."""
        sc = self.scene()
        sc.clear()
        self._pad_mark = None                   # cleared with the scene
        self.pad_clear_items = []
        self.pair_items = []
        keep_pad = self.picked_pad
        self.board, self.pads, self.pad_texts, self.nc_pads = board, [], [], []
        self.pad_items, self.hidden_pads = [], set()
        self.copper_items, self.line_items, self.handles, self.highlight = [], [], [], None
        fps = [board.footprints[r] for r in refs if r in board.footprints]
        box = union_box((f.bbox() for f in fps), margin)
        self.content_box = box
        self.lines = []
        if box is None:
            sc.setSceneRect(QRectF(-500, -500, 1000, 1000))
            return
        tracks, vias = board.copper_in(box)
        # One small item per track, via, pad and line: the scene's index then draws
        # only what is in the exposed area (big merged paths were ~300 ms a frame).
        pen = self._pen
        for t in tracks:
            col = self._layer_rgb(t.layer) if self.pad_colors == "copper" else \
                board.color_of(t.net) or LAYER_COLORS.get(t.layer, OTHER_COPPER)
            top = t.layer == "F.Cu"
            item = QGraphicsLineItem(t.x0, t.y0, t.x1, t.y1)
            item.setPen(pen(col, 200 if top else 130, t.width))
            item.setZValue(Z_COPPER_F if top else Z_COPPER_B)
            item.setData(0, t.layer)
            sc.addItem(item); self.copper_items.append(item)
        stack = [L.name for L in board.layers if L.kind == "copper"] or ["F.Cu", "B.Cu"]
        self.via_items = {}
        for v in vias:
            items = []
            if self.pad_colors == "copper":     # a ring in slices: one per copper layer it joins
                for i, lay in enumerate(stack):
                    item = QGraphicsPathItem(pie_path(v.x, v.y, v.d / 2, len(stack), i, v.d / 4))
                    item.setPen(Qt.NoPen); item.setData(1, lay)
                    items.append(item)
            else:
                r = v.d * 3 / 8                 # a ring: pen on a circle, no path booleans
                item = QGraphicsEllipseItem(v.x - r, v.y - r, 2 * r, 2 * r)
                item.setBrush(Qt.NoBrush); item.setData(2, v.d / 4)
                items.append(item)
            for item in items:
                item.setZValue(Z_VIA); item.setData(0, "via")
                sc.addItem(item); self.copper_items.append(item)
            self.via_items[via_key(v)] = (v, items)
            self._style_via(via_key(v))
        brushes = {}
        uses = {}                               # net -> pads on the whole board
        for bf in board.footprints.values():
            for bp in bf.pads:
                if bp.net:
                    uses[bp.net] = uses.get(bp.net, 0) + 1
        for f in fps:
            for p in f.pads:
                self.pads.append(p)
                self._cur_pad = []
                self.pad_items.append((p, self._cur_pad))
                if not p.net or p.net.startswith("unconnected-") or uses.get(p.net, 0) < 2:
                    self.nc_pads.append(p)
                if self.pad_colors == "copper" and len(p.layers) > 1:     # on several layers: slices
                    shape = pad_path(p)
                    r = max(p.sx, p.sy)
                    for i, lay in enumerate(p.layers):
                        item = QGraphicsPathItem(shape.intersected(pie_path(p.x, p.y, r, len(p.layers), i)))
                        item.setPen(Qt.NoPen); item.setBrush(QBrush(_qc(self._layer_rgb(lay), 230)))
                        item.setZValue(Z_PAD); item.setData(1, lay)
                        sc.addItem(item); self._cur_pad.append(item)
                    self._swap_ring(f, p)
                    self._pad_text(p, (60, 60, 60))
                    continue
                col = self.pad_color(p, board)
                if col not in brushes:
                    brushes[col] = QBrush(_qc(col, 230))
                if p.shape == "circle":
                    r = max(p.sx, p.sy) / 2
                    item = QGraphicsEllipseItem(p.x - r, p.y - r, 2 * r, 2 * r)
                else:
                    item = QGraphicsPathItem(pad_path(p))
                item.setPen(Qt.NoPen); item.setBrush(brushes[col]); item.setZValue(Z_PAD)
                sc.addItem(item); self._cur_pad.append(item)
                self._swap_ring(f, p)
                self._pad_text(p, col)
        self._cur_pad = None
        self._dim_nc_pads()
        for f in fps:
            x0, y0, _, _ = f.bbox()
            label = QGraphicsSimpleTextItem(f.ref)
            label.setBrush(QColor(230, 230, 230))
            label.setFlag(QGraphicsSimpleTextItem.ItemIgnoresTransformations)
            label.setPos(x0, y0 - 0.2); label.setZValue(Z_LABEL)
            sc.addItem(label)
        self._draw_outline(board)
        self._apply_copper()
        r = QRectF(box[0], box[1], box[2] - box[0], box[3] - box[1])
        sc.setSceneRect(r.adjusted(-300, -300, 300, 300))     # room to pan
        self._pad_mark = None                   # cleared with the scene
        self.pad_clear_items = []
        self.update_pad_text()
        self.pick_pad(keep_pad)
        self.set_lines(lines)

    def _pad_text(self, p, rgb):
        """KiCad-like pad text: the number, and under it the net (its last part), fitted into the pad.
        Shown by zoom: see update_pad_text."""
        box = pad_path(p).boundingRect()
        w, h = box.width(), box.height()
        light = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] > 150
        color = QColor(20, 20, 20) if light else QColor(255, 255, 255)
        net = p.net.rsplit("/", 1)[-1] if p.net and not p.net.startswith("unconnected-") else ""
        rows = [(p.number, 0.42, "number")] + ([(net, 0.26, "net")] if net else [])
        if len(rows) == 1:
            rows = [(p.number, 0.5, "number")]
        cy = box.center().y() - (h * 0.12 if net else 0)
        for text, frac, kind in rows:
            t = QGraphicsSimpleTextItem(text)
            t.setFont(_TEXT_FONT); t.setBrush(color); t.setZValue(Z_PAD_TEXT)
            br = t.boundingRect()
            if br.isEmpty():                    # no text (a mounting pad with no number): nothing to fit
                continue
            sc = min(h * frac / br.height(), w * 0.86 / br.width())
            t.setScale(sc)
            y = cy - br.height() * sc / 2 if kind == "number" else box.center().y() + h * 0.08
            t.setPos(box.center().x() - br.width() * sc / 2, y)
            self.scene().addItem(t)
            self.pad_texts.append((t, kind, br.height() * sc * 0.7, p))   # ~ the letters' height, mm
            if self._cur_pad is not None:
                self._cur_pad.append(t)

    def update_pad_text(self):
        """Pad numbers / nets on or off by the pads' size on screen (and the toolbar's switch)."""
        s = self.transform().m11()
        for t, kind, tall, p in self.pad_texts:
            t.setVisible(self.show_pad_text and tall * s >= PAD_TEXT_PX and id(p) not in self.hidden_pads)
        self.update_center_lines()                      # the same zoom changes call this

    def set_pad_text_visible(self, on):
        self.show_pad_text = bool(on)
        self.update_pad_text()

    def _style_via(self, key):
        """A KiCad via's look: its colors, or grey and see-through when suppressed."""
        v, items = self.via_items[key]
        off = key in self.suppressed_vias
        for it in items:
            if isinstance(it, QGraphicsEllipseItem):
                it.setPen(self._pen(SUPPRESSED if off else VIA_COLOR, 90 if off else 220, it.data(2)))
            else:
                it.setBrush(QBrush(_qc(SUPPRESSED, 90) if off else _qc(self._layer_rgb(it.data(1)), 230)))
            it.setOpacity(0.6 if off else 1.0)

    def set_suppressed_vias(self, keys):
        self.suppressed_vias = set(keys)
        for key in self.via_items:
            self._style_via(key)

    def via_at(self, x, y):
        """The KiCad via under a scene point (a shown one), or None."""
        best, bd = None, 1e9
        for key, (v, items) in self.via_items.items():
            d = math.hypot(v.x - x, v.y - y)
            if d <= v.d / 2 and d < bd and items and items[0].isVisible():
                best, bd = v, d
        return best

    def _dim_nc_pads(self):
        """Pads connected to nothing in KiCad (no net, "unconnected-...", or the only pad of their net):
        their drawing (pad, text, ring: the items between Z_PAD and Z_PAD_TEXT over it) see-through."""
        sc = self.scene()
        for p in self.nc_pads:
            for it in sc.items(pad_path(p).boundingRect()):
                if Z_PAD <= it.zValue() <= Z_PAD_TEXT:
                    it.setOpacity(NC_OPACITY)

    def _draw_outline(self, board):
        """The board outline (Edge.Cuts), the whole of it, a thin line under the copper; not pickable."""
        pen = QPen(_qc(OUTLINE_RGB), OUTLINE_PX)
        pen.setCosmetic(True)
        for pts in board.outline:
            if len(pts) < 2:
                continue
            path = QPainterPath(QPointF(*pts[0]))
            for p in pts[1:]:
                path.lineTo(*p)
            it = QGraphicsPathItem(path)
            it.setPen(pen); it.setBrush(Qt.NoBrush); it.setZValue(Z_OUTLINE)
            it.setData(0, "outline"); it.setAcceptedMouseButtons(Qt.NoButton)
            self.scene().addItem(it)

    def _swap_ring(self, f, p):
        if f"{f.ref}.{p.number}" in self.swapped_pads:      # a local swap: an orange ring
            r = max(p.sx, p.sy) / 2 + 0.08
            ring = QGraphicsEllipseItem(p.x - r, p.y - r, 2 * r, 2 * r)
            ring.setPen(self._pen(SWAPPED, 255, 2, True)); ring.setBrush(Qt.NoBrush)
            ring.setZValue(Z_PAD + 0.1)
            self.scene().addItem(ring)
            if self._cur_pad is not None:
                self._cur_pad.append(ring)

    def _layer_rgb(self, layer):
        return self.layer_colors.get(layer) or LAYER_COLORS.get(layer, OTHER_COPPER)

    def pad_color(self, p, board):
        if self.pad_colors == "copper":
            if len(p.layers) == 1:
                return self.layer_colors.get(p.layers[0]) or LAYER_COLORS.get(p.layers[0], OTHER_COPPER)
            return THROUGH_PAD if p.layers else PAD_DEFAULT
        return board.color_of(p.net) or PAD_DEFAULT

    def set_lines(self, lines):
        """(Re)draw only the connection lines, the selection and its points."""
        sc = self.scene()
        for g in self.line_items:
            for it in g.items:
                sc.removeItem(it)
        self.line_items = []
        self.lines = list(lines)
        self.index = {l.key: k for k, l in enumerate(self.lines)}
        self.recompute_shapes()
        self.pair_glow = self._partners(self.selected)
        self.objects = {o for o in self.objects if self._valid(o)}
        for k, l in enumerate(self.lines):
            self.line_items.append(self._line_items(k))
        self._handles()
        self.draw_couplings()

    # ---- diff pairs ----
    def _partners(self, nets):
        """The other nets of the pairs the given nets are in (not given themselves)."""
        out = set()
        for p, n, _ in self.diff_pairs:
            if p in nets and n not in nets:
                out.add(n)
            if n in nets and p not in nets:
                out.add(p)
        return out

    def draw_couplings(self):
        """Zigzags where two segments of a pair run coupled; not for a pair with a picked net (that one
        is highlighted instead). Only drawn segments count (a hidden layer's do not)."""
        sc = self.scene()
        for it in self.pair_items:
            sc.removeItem(it)
        self.pair_items = []
        if not self.show_lines:
            return
        pen = QPen(_qc(COUPLED_RGB, COUPLED_ALPHA), 1.2)
        pen.setCosmetic(True)
        for p, n, gap in self.diff_pairs:
            if p in self.selected or n in self.selected:
                continue
            segs = {p: [], n: []}
            for l in self.lines:
                if l.net in segs:
                    lay, wid = l.seg_layers(), l.seg_widths()
                    for s, seg in enumerate(l.segments()):
                        if self.layer_shown(lay[s]):
                            segs[l.net].append((seg, lay[s], self.seg_width(l.net, wid[s])))
            for sa, la, wa in segs[p]:
                for sb, lb, wb in segs[n]:
                    if la != lb:
                        continue
                    centers = gap + (wa + wb) / 2
                    for run in coupled_runs(sa, sb, centers + self.dp_tolerance, max(0.05, centers)):
                        pts = zigzag(run)
                        path = QPainterPath(QPointF(*pts[0]))
                        for q in pts[1:]:
                            path.lineTo(QPointF(*q))
                        it = QGraphicsPathItem(path)
                        it.setPen(pen); it.setBrush(Qt.NoBrush)
                        it.setZValue(Z_LINE + 0.44)
                        it.setData(0, "coupling")
                        sc.addItem(it)
                        self.pair_items.append(it)

    def _valid(self, o):
        k = self.index.get(o[1])
        if k is None or self.lines[k].net not in self.selected:
            return False
        n = len(self.lines[k].mid)
        return 0 <= o[2] <= (n if o[0] == "seg" else n + 1)

    def _line_items(self, k):
        l = self.lines[k]
        col = (self.board.color_of(l.net) if self.board else None) or LINE_DEFAULT
        sel = l.net in self.selected or l.net in self.pair_glow     # a picked net's pair partner: highlighted too
        w = 3 if sel else 0
        z = Z_SELECTED if sel else Z_LINE              # picked nets over all; inside each band: by layer
        pen = self._pen(col, 255, w, True)
        out = []
        layers = l.seg_layers()
        widths = l.seg_widths()
        along = l.derived_segments()                    # a branch's part along its trunk: the trunk draws it
        for s, (x0, y0, x1, y1) in enumerate(l.segments()):
            lay = layers[s]
            if not self.layer_shown(lay) or s in along:  # its layer's eye closed: not drawn, not picked
                continue
            zs = z + self.layer_rank(lay)
            tuned = self.shapes.get((l.key, s))         # a meander (single or a pair's half), see model/tuning.py
            cut = self.drawn.get((l.key, s))            # rounded at an end (model/corners.py): drawn as that
            shape = (lambda pts=cut: _polyline_item(pts)) if cut else \
                (lambda pts=tuned.pts: _polyline_item(pts)) if tuned and tuned.meander else \
                (lambda: QGraphicsLineItem(x0, y0, x1, y1))
            if tuned and tuned.status.startswith("broken"):     # kept but not built: a red dashed mark
                bm = QGraphicsLineItem(x0, y0, x1, y1)
                pn = self._pen((255, 60, 60), 230, 2, True); pn.setStyle(Qt.DashLine)
                bm.setPen(pn); bm.setZValue(Z_HIGHLIGHT - 0.1); bm.setData(0, "tune broken")
                out.append(bm)
            if lay:                                     # the track: real width in mm, the layer's color, under the line
                o = shape()
                o.setPen(self._pen(self.layer_colors.get(lay, (160, 160, 160)), TRACK_ALPHA,
                                   self.seg_width(l.net, widths[s])))
                o.setZValue(zs - 0.005)
                out.append(o)
            item = shape()
            item.setPen(pen); item.setZValue(zs)
            if lay and not sel:                         # the net's thin line over a track: by zoom
                item.setData(0, "center")
                item.setData(1, self.seg_width(l.net, widths[s]))
            out.append(item)
            if ("seg", l.key, s) in self.objects:       # picked: a yellow line on top
                h = shape()
                h.setPen(self._pen((255, 230, 0), 255, 3, True)); h.setZValue(Z_HIGHLIGHT)
                out.append(h)
        derived = l.derived_points() - ({l.branch[1]} if l.branch else set())   # J itself: the branch's via
        for idx, ((x, y), kind) in enumerate(zip(l.points(), l.point_kinds())):
            if kind.endswith("via") and self.point_shown(l, layers, idx) and idx not in derived:
                out += self._via_mark(x, y, idx, l, layers, z + 0.45)       # a ring where the layer changes
        for idx, _ in l.junctions:                      # a J: a diamond where a branch leaves
            x, y = l.points()[idx]
            r = 0.22
            path = QPainterPath(QPointF(x, y - r))
            for q in ((x + r, y), (x, y + r), (x - r, y), (x, y - r)):
                path.lineTo(QPointF(*q))
            jm = QGraphicsPathItem(path)
            pn = self._pen(JUNCTION_RGB, 255, 2, True)
            jm.setPen(pn); jm.setBrush(Qt.NoBrush); jm.setZValue(z + 0.46); jm.setData(0, "junction")
            out.append(jm)
        m = self.transform().m11()
        for it in out:
            it.setVisible(self._shown(it, m))
            self.scene().addItem(it)
        return _Group(out)

    def _shown(self, it, m):
        """A line item's visibility: the lines' switch; a track's net-colored center line only while the
        track is at least NET_LINE_PX wide on screen (narrower, the colors would only mix)."""
        if not self.show_lines:
            return False
        return it.data(0) != "center" or it.data(1) * m >= NET_LINE_PX

    def update_center_lines(self):
        m = self.transform().m11()
        for g in self.line_items:
            for it in g.items:
                if it.data(0) == "center":
                    it.setVisible(self._shown(it, m))

    def _via_mark(self, x, y, idx, l, layers, z):
        """A via point at its real size (its via class): the copper ring in two halves, the layers before /
        after it (at a pad: the pad's, the segment's), the hole open, a thin circle at the clearance."""
        last = len(l.mid) + 1
        if idx == 0:
            two = (l.a_layers[0] if l.a_layers else "", layers[0])
        elif idx == last:
            two = (layers[-1], l.b_layers[0] if l.b_layers else "")
        else:
            two = (layers[idx - 1], layers[idx])
        out = []
        cls = l.pt_vias()[idx]
        d, h, cl = self.via_params(cls) if self.via_params else VIA_DEFAULT
        r = (d + h) / 4                         # the ring's middle; the pen covers hole..diameter
        for half, lay in enumerate(two):
            path = QPainterPath()
            path.arcMoveTo(QRectF(x - r, y - r, 2 * r, 2 * r), 90 + 180 * half)
            path.arcTo(QRectF(x - r, y - r, 2 * r, 2 * r), 90 + 180 * half, 180)
            it = QGraphicsPathItem(path)
            pen = QPen(_qc(self._layer_rgb(lay) if lay else (255, 255, 255), 255), (d - h) / 2,
                       Qt.SolidLine, Qt.FlatCap, Qt.RoundJoin)
            it.setPen(pen)
            it.setBrush(Qt.NoBrush); it.setZValue(z)
            it.setData(0, "via ring")
            out.append(it)
        if cl > 0:
            rc = d / 2 + cl
            c = QGraphicsEllipseItem(x - rc, y - rc, 2 * rc, 2 * rc)
            pen = QPen(_qc(CLEARANCE_RGB, 150), 1, Qt.DashLine)
            pen.setCosmetic(True)
            c.setPen(pen); c.setBrush(Qt.NoBrush); c.setZValue(z)
            c.setData(0, "via clearance")
            out.append(c)
        return out

    def net_width(self, net):
        """mm: the track width of a net's segments with a layer."""
        return self.width_of(net) if self.width_of else self.track_width

    def seg_width(self, net, cls):
        """mm: a segment's track width: its own width class, else its net's."""
        return self.class_width(cls) if cls and self.class_width else self.net_width(net)

    def layer_shown(self, lay):
        """A segment on `lay` is drawn: no layer, or a layer in Work layers with the eye open."""
        return not lay or self.shown_layers is None or lay in self.shown_layers

    def point_shown(self, l, layers, i):
        """Point i of line l is drawn when a segment next to it is."""
        return any(self.layer_shown(layers[s]) for s in (i - 1, i) if 0 <= s < len(layers))

    def recompute_shapes(self):
        """The meanders' shapes (single and pairs) and the rounded corners of the lines as they are now."""
        self.shapes = resolve(self.lines, self.pair_tunes, self.diff_pairs, self.dp_tolerance, self.seg_width)
        self.drawn, self.corner_info = apply_corners(self.lines, self.shapes)

    def _redraw_line(self, k):
        """Redraw line k (during an edit); a pair meander's other half follows."""
        key = self.lines[k].key
        before = {sh.partner[0] for (lk, _), sh in self.shapes.items() if lk == key and sh.partner}
        self.recompute_shapes()
        after = {sh.partner[0] for (lk, _), sh in self.shapes.items() if lk == key and sh.partner}
        for kk in [k] + [self.index[p] for p in sorted(before | after) if p in self.index and p != key]:
            for it in self.line_items[kk].items:
                self.scene().removeItem(it)
            self.line_items[kk] = self._line_items(kk)

    def pad_clearances(self):
        """{id(pad): (pad, mm)}: the pads whose clearance shows. A picked pad: its own. Other nets' pads
        near a selected line's segment (on a layer they share, or a draft one): the larger of the pad's
        clearance and the line's net class clearance, as KiCad takes the two (custom rules aside)."""
        out = {}
        b = self.board
        if b is None:
            return out
        if self.picked_pad:
            p = next((p for p in self.pads if f"{p.ref}.{p.number}" == self.picked_pad), None)
            if p is not None and id(p) not in self.hidden_pads:
                out[id(p)] = (p, b.pad_clearance(p)[0])
        if not self.selected or not self.show_lines:
            return out
        segs = []                                       # (polyline, layer, net, half width)
        for l in self.lines:
            if l.net not in self.selected:
                continue
            pts, layers, widths = l.points(), l.seg_layers(), l.seg_widths()
            for s in range(len(pts) - 1):
                if not self.layer_shown(layers[s]):
                    continue
                tuned = self.shapes.get((l.key, s))
                poly = tuned.pts if tuned and tuned.meander else self.drawn.get((l.key, s)) or [pts[s], pts[s + 1]]
                cu = layers[s] if layers[s] and layers[s].endswith(".Cu") else ""
                hw = self.seg_width(l.net, widths[s]) / 2 if cu else 0.0
                segs.append((poly, cu, l.net, hw))
        if not segs:
            return out
        own = {}
        for p in self.pads:
            if id(p) in self.hidden_pads or p.net in self.selected:
                continue
            reach = math.hypot(p.sx, p.sy) / 2 + PAD_CLEAR_NEAR
            c, sn = math.cos(math.radians(p.angle)), math.sin(math.radians(p.angle))
            best = None
            for poly, cu, net, hw in segs:
                if cu and cu not in p.layers:
                    continue
                for (ax, ay), (bx, by) in zip(poly, poly[1:]):
                    if _seg_dist(p.x, p.y, ax, ay, bx, by)[0] > reach + hw:
                        continue
                    # into the pad's frame (KiCad angles turn counter-clockwise on screen, y down)
                    lx0, ly0 = (ax - p.x) * c - (ay - p.y) * sn, (ax - p.x) * sn + (ay - p.y) * c
                    lx1, ly1 = (bx - p.x) * c - (by - p.y) * sn, (bx - p.x) * sn + (by - p.y) * c
                    if _box_seg_dist(lx0, ly0, lx1, ly1, p.sx / 2, p.sy / 2) - hw <= PAD_CLEAR_NEAR:
                        best = max(best or 0.0, b.net_clearance(net))
                        break
            if best is not None:
                if id(p) not in own:
                    own[id(p)] = b.pad_clearance(p)[0]
                out[id(p)] = (p, max(best, own[id(p)], out.get(id(p), (p, 0.0))[1]))
        return out

    def _draw_pad_clearances(self):
        sc = self.scene()
        for it in self.pad_clear_items:
            sc.removeItem(it)
        self.pad_clear_items = []
        for p, mm in self.pad_clearances().values():
            if mm <= 0:
                continue
            it = QGraphicsPathItem(pad_path(p, mm))
            pen = QPen(_qc(CLEARANCE_RGB, 150), 1, Qt.DashLine)
            pen.setCosmetic(True)
            it.setPen(pen); it.setBrush(Qt.NoBrush); it.setZValue(Z_PAD_TEXT + 0.1)
            it.setData(0, "pad clearance")
            sc.addItem(it)
            self.pad_clear_items.append(it)

    def _handles(self):
        self._draw_pad_clearances()
        sc = self.scene()
        for item, _, _ in self.handles:
            sc.removeItem(item)
        self.handles = []
        if not self.selected or not self.show_lines:
            return
        for k, l in enumerate(self.lines):
            if l.net not in self.selected:
                continue
            pts = l.points()
            layers = l.seg_layers()
            along = l.derived_points()                  # a branch's part along its trunk: the trunk's points
            for i, (x, y) in enumerate(pts):
                if not self.point_shown(l, layers, i) or i in along:
                    continue
                end = i in (0, len(pts) - 1)
                hp = HANDLE_PX - 1 if end else HANDLE_PX
                h = QGraphicsRectItem(-hp, -hp, 2 * hp, 2 * hp)
                h.setFlag(QGraphicsRectItem.ItemIgnoresTransformations)
                h.setPos(x, y); h.setZValue(Z_HANDLE)
                picked = ("pt", l.key, i) in self.objects
                h.setBrush(PICKED if picked else QColor(150, 150, 150) if end else QColor(255, 255, 255))
                h.setPen(QPen(QColor(0, 0, 0), 1))
                sc.addItem(h)
                self.handles.append((h, k, i))

    def pick_pad(self, pid):
        """A KiCad pad picked ("U6.B8"; "" = none): outlined yellow; set_selection drops it."""
        if self._pad_mark is not None:
            self.scene().removeItem(self._pad_mark)
            self._pad_mark = None
        self.picked_pad = pid or ""
        p = next((p for p in self.pads if f"{p.ref}.{p.number}" == pid), None) if pid else None
        if p is not None and id(p) not in self.hidden_pads:
            self._pad_mark = QGraphicsPathItem(pad_path(p))
            self._pad_mark.setPen(self._pen((255, 230, 0), 255, 2, True)); self._pad_mark.setBrush(Qt.NoBrush)
            self._pad_mark.setZValue(Z_HIGHLIGHT)
            self.scene().addItem(self._pad_mark)
        self._draw_pad_clearances()

    def set_selection(self, nets, objects=()):
        """Nets and objects (objects of other nets are dropped); redraws what changed. A picked pad goes."""
        if self.picked_pad:
            self.pick_pad("")
        new = {n for n in nets if n}
        objs = set(objects)
        glow = self._partners(new)
        changed = (new ^ self.selected) | (glow ^ self.pair_glow)
        keys = {o[1] for o in objs ^ self.objects}
        self.selected = new
        self.pair_glow = glow
        self.objects = {o for o in objs if self._valid(o)}
        for k, l in enumerate(self.lines):
            if l.net in changed or l.key in keys:
                self._redraw_line(k)
        self._handles()
        if changed and self.diff_pairs:
            self.draw_couplings()

    def select_nets(self, nets):
        """Show `nets` selected (thick lines, their points as squares); empty clears.
        Objects of nets still selected stay."""
        self.set_selection(nets, self.objects)

    def select_net(self, net):
        self.select_nets([net] if net else [])

    def set_copper_visible(self, on):
        self.show_copper = bool(on)
        self._apply_copper()

    def set_copper_layers(self, layers):
        """Draw only the copper on `layers` (top of the list on top); None: all, as on the board."""
        self.copper_layers = None if layers is None else list(layers)
        self._apply_copper()

    def _apply_copper(self):
        order = self.copper_layers
        rank = {} if order is None else {n: i for i, n in enumerate(order)}
        if self.active_layer in rank:                 # the active layer: over all the others
            order = [self.active_layer] + [n for n in order if n != self.active_layer]
            rank = {n: i for i, n in enumerate(order)}
        any_copper = order is None or any(n.endswith(".Cu") for n in order)
        for it in self.copper_items:
            layer = it.data(0)
            if layer == "via":                      # a ring: while any copper shows; a slice: its own layer
                sl = it.data(1)
                it.setVisible(self.show_copper and (any_copper if not sl else order is None or sl in rank))
                continue
            shown = order is None or layer in rank
            it.setVisible(self.show_copper and shown)
            if order is not None and shown:           # between Z_COPPER_B and Z_VIA, the top of the list highest
                it.setZValue(Z_COPPER_B + (len(order) - rank[layer]) / (len(order) + 1) * (Z_VIA - Z_COPPER_B))
        # KiCad pads: hidden when none of their layers is shown (a slice: when its own layer is not)
        self.hidden_pads = set()
        for p, items in self.pad_items:
            off = order is not None and p.layers and not any(n in rank for n in p.layers)
            if off:
                self.hidden_pads.add(id(p))
            for it in items:
                sl = it.data(1)
                it.setVisible(not off and (not sl or order is None or sl in rank))
        if self.picked_pad and self._pad_mark is not None:
            self._pad_mark.setVisible(not any(id(p) in self.hidden_pads for p, _ in self.pad_items
                                              if f"{p.ref}.{p.number}" == self.picked_pad))
        self.update_pad_text()

    def layer_rank(self, lay):
        """Where a segment on `lay` stacks inside its band (0..0.4): the active layer highest, then the
        Work layers' order (top of the list higher), a segment without a layer lowest."""
        order = [n for n in self.layer_order if n != self.active_layer]
        if self.active_layer:
            order.insert(0, self.active_layer)
        if lay not in order:
            return 0.0
        n = len(order)
        return 0.02 + 0.38 * (n - order.index(lay)) / n

    def set_active_layer(self, name):
        self.active_layer = name or ""
        self._apply_copper()
        self.set_lines(self.lines)

    def set_lines_visible(self, on):
        self.show_lines = bool(on)
        m = self.transform().m11()
        for g in self.line_items:
            for it in g.items:
                it.setVisible(self._shown(it, m))
        self._handles()
        self.draw_couplings()

    # ---- picking (in pixels) ----
    def _px(self, x, y):
        p = self.mapFromScene(QPointF(x, y))
        return p.x(), p.y()

    def handle_at(self, pos):
        """(line index, index in points()) of the point under the pixel position, or None.
        Where several points lie: first an end of a picked segment (or a picked point), then
        points between the ends, then the ends (pads: under many other things)."""
        tied = set()                                    # (line key, point index) of the picked objects
        for kind, key, i in self.objects:
            tied |= {(key, i), (key, i + 1)} if kind == "seg" else {(key, i)}

        def rank(h):
            _, k, i = h
            l = self.lines[k]
            return ((l.key, i) not in tied, i in (0, len(l.mid) + 1))
        for _, k, i in sorted(self.handles, key=rank):
            hx, hy = self._px(*self.lines[k].points()[i])
            if abs(hx - pos.x()) <= HANDLE_PX + 1 and abs(hy - pos.y()) <= HANDLE_PX + 1:
                return k, i
        return None

    def line_at(self, pos):
        """(line index, segment index) of the nearest line within PICK_PX, the selected net first; or None."""
        if not self.show_lines:
            return None
        best, bd = None, PICK_PX + 1e-9
        m = self.transform().m11()
        for k, l in enumerate(self.lines):
            pts = [self._px(*p) for p in l.points()]
            layers, widths = l.seg_layers(), l.seg_widths()
            along = l.derived_segments()
            for s in range(len(pts) - 1):
                if not self.layer_shown(layers[s]) or s in along:
                    continue
                d, _ = _seg_dist(pos.x(), pos.y(), *pts[s], *pts[s + 1])
                tuned = self.shapes.get((l.key, s))
                if tuned and tuned.meander:             # a meander: picked on its drawn shape only
                    q = [self._px(*p) for p in tuned.pts]
                    d = min(_seg_dist(pos.x(), pos.y(), *q[j], *q[j + 1])[0] for j in range(len(q) - 1))
                if layers[s]:                           # a wide track: picked anywhere on it
                    d -= max(0.0, self.seg_width(l.net, widths[s]) * m / 2 - PICK_PX)
                d -= 0.5 if l.net in self.selected else 0       # ties go to a selected net
                if d < bd:
                    best, bd = (k, s), d
        return best

    # ---- camera ----
    def fit(self):
        if self.content_box is None:
            return
        x0, y0, x1, y1 = self.content_box
        self.fitInView(QRectF(x0, y0, x1 - x0, y1 - y0).adjusted(-1, -1, 1, 1), Qt.KeepAspectRatio)
        self.update_pad_text()

    def zoom_box(self, x0, y0, x1, y1):
        self.fitInView(QRectF(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)), Qt.KeepAspectRatio)
        self.update_pad_text()

    def visible_box(self):
        r = self.mapToScene(self.viewport().rect()).boundingRect()
        return [round(r.left(), 3), round(r.top(), 3), round(r.right(), 3), round(r.bottom(), 3)]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for w in self.overlays:
            w.place()

    def wheelEvent(self, event):
        f = 1.25 if event.angleDelta().y() > 0 else 1 / 1.25
        s = self.transform().m11()
        if 0.5 < s * f < 5000:
            self.scale(f, f)
            self.update_pad_text()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_F, Qt.Key_Home):
            self.fit()
        elif event.key() == Qt.Key_Escape:
            self._pick(None, False)
        else:
            super().keyPressEvent(event)

    # ---- mouse ----
    def mousePressEvent(self, event):
        if event.button() in (Qt.MiddleButton, Qt.RightButton):
            self._pan = event.position()
            self._pan_from = (event.button(), event.position())     # a right press that does not move: a menu
            self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.LeftButton:
            pos = event.position()
            ctrl = bool(event.modifiers() & Qt.ControlModifier)
            if event.modifiers() & Qt.ShiftModifier:
                hit = self.line_at(pos)
                if hit is not None:
                    self._pick_pair(("seg", self.lines[hit[0]].key, hit[1]))
                return
            h = self.handle_at(pos)
            hit = None if h is not None else self.line_at(pos)
            if h is not None:
                obj = ("pt", self.lines[h[0]].key, h[1])
            elif hit is not None:
                obj = ("seg", self.lines[hit[0]].key, hit[1])
            else:
                obj = None
                pad = None if ctrl else self.pad_at(*(lambda q: (q.x(), q.y()))(self.mapToScene(pos.toPoint())))
                if pad is not None:                     # a click on a KiCad pad: it is picked (Properties)
                    self.set_selection([], [])
                    self.pick_pad(f"{pad.ref}.{pad.number}")
                    self.net_clicked.emit("")
                    self.selection_changed.emit()
                    return
            self._pick(obj, ctrl)
            if ctrl or obj is None:
                return
            k = self.index[obj[1]]
            l = self.lines[k]
            if h is not None:
                if 1 <= h[1] <= len(l.mid):             # the ends (pads) do not move
                    self._drag = [k, h[1], False]       # line, index in points(), moved
                    self._twin_from = (l.mid[h[1] - 1], self._twins_of([(k, h[1])]))
                return
            if {hit[1], hit[1] + 1} & l.derived_points():     # it starts at J: J is the trunk's
                self._say("this segment starts at J (the trunk's point): drag its other point, or J on the trunk")
                return
            self._seg = {"k": k, "s": hit[1], "px": pos, "start": self.mapToScene(pos.toPoint()),
                         "mid": [tuple(p) for p in l.mid], "layers": l.seg_layers(), "widths": l.seg_widths(),
                         "vias": l.pt_vias(), "tunes": l.seg_tunes(), "corners": l.pt_corners(),
                         "moved": False, "twins": self._twins_of([(k, hit[1]), (k, hit[1] + 1)])}
            return
        super().mousePressEvent(event)

    def right_click(self, pos):
        """A right click (not a pan) at a pixel position: on a point (of a picked net), pick it alone (or
        keep the picked points it is one of) and ask for its menu; on a segment, the same for the segment;
        else on a KiCad via or pad, their menus."""
        h = self.handle_at(pos)
        if h is not None:
            k, i = h
            l = self.lines[k]
            obj = ("pt", l.key, i)
            picked = {o for o in self.objects if o[0] == "pt"}
            if not (obj in picked and picked == self.objects):
                self.set_selection([l.net], [obj])
                self.net_clicked.emit(l.net)
                self.selection_changed.emit()
            self.point_menu.emit(l.key, i, self.viewport().mapToGlobal(pos.toPoint()))
            return
        hit = self.line_at(pos)
        if hit is None:
            q = self.mapToScene(pos.toPoint())
            via = self.via_at(q.x(), q.y()) if self.show_copper else None
            if via is not None:
                self.via_menu.emit(via_key(via), self.viewport().mapToGlobal(pos.toPoint()))
                return
            pad = self.pad_at(q.x(), q.y())
            if pad is not None:
                pid = f"{pad.ref}.{pad.number}"
                if self.picked_pad != pid:
                    self.set_selection([], [])
                    self.pick_pad(pid)
                    self.net_clicked.emit("")
                    self.selection_changed.emit()
                self.pad_menu.emit(pid, self.viewport().mapToGlobal(pos.toPoint()))
            return
        k, s = hit
        l = self.lines[k]
        obj = ("seg", l.key, s)
        if obj in self.objects and self.segments_picked():      # on a picked group: it stays
            self.segment_menu.emit(l.key, s, self.viewport().mapToGlobal(pos.toPoint()))
            return
        if self.objects != {obj}:
            self.set_selection([l.net], [obj])
            self.net_clicked.emit(l.net)
            self.selection_changed.emit()
        self.segment_menu.emit(l.key, s, self.viewport().mapToGlobal(pos.toPoint()))

    def _pick_pair(self, obj):
        """Shift+click on a segment: add it (or take it away). Any number of segments, of at most two
        nets: a segment of a third net drops the segments of the net picked longest ago."""
        net = lambda o: self.lines[self.index[o[1]]].net
        pair = [o for o in self._pair if o in self.objects and o[0] == "seg"]
        if obj in pair:
            pair.remove(obj)
        else:
            pair.append(obj)
        while len({net(o) for o in pair}) > 2:
            old = net(pair[0])
            pair = [o for o in pair if net(o) != old]
        self._pair = pair
        self.set_selection({net(o) for o in pair}, pair)
        self.selection_changed.emit()

    def pair(self):
        """The picked segments, in order, when they are of exactly two nets (a swap's pair); else []."""
        objs = [o for o in self._pair if o in self.objects] if set(self._pair) == self.objects else sorted(self.objects)
        if not objs or any(o[0] != "seg" for o in objs):
            return []
        return objs if len({self.lines[self.index[o[1]]].net for o in objs}) == 2 else []

    def segments_picked(self):
        """All picked objects, when they are only segments and more than one; else []."""
        objs = sorted(self.objects)
        return objs if len(objs) > 1 and all(o[0] == "seg" for o in objs) else []

    def _pick(self, obj, ctrl):
        """A click: obj (or None) selected; with Ctrl added / taken away."""
        self._pair = [obj] if obj is not None and obj[0] == "seg" and not ctrl else []
        if obj is None:
            if not ctrl and (self.selected or self.objects):
                self.set_selection([], [])
                self.net_clicked.emit("")
                self.selection_changed.emit()
            return
        net = self.lines[self.index[obj[1]]].net
        if ctrl:
            objs = set(self.objects)
            objs ^= {obj}
            self.set_selection(self.selected | {net}, objs)
        else:
            self.set_selection([net], [obj] if obj not in self.objects or len(self.objects) == 1
                               else self.objects)            # a press on a picked one keeps the group (drag)
            self.net_clicked.emit(net)
        self.selection_changed.emit()

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mouseDoubleClickEvent(event)
        pos = event.position()
        h = self.handle_at(pos)
        if h is not None:                       # remove the point (not an end)
            k, i = h
            l = self.lines[k]
            if 1 <= i <= len(l.mid) and self._in_pair(l, points=[i]):
                self._say("paired: unpair to remove a point of the pair")
                return
            js = [key for idx, key in l.junctions if idx == i]
            if js:
                self._say(f"a branch point (J) of {', '.join(js)}: unbranch first (right-click the point)")
                return
            if 1 <= i <= len(l.mid):
                l.widths = join_values(l.seg_widths(), len(l.mid), i - 1)
                l.vias = point_removed(l.pt_vias(), len(l.mid), i - 1)
                l.corners = point_removed(l.pt_corners(), len(l.mid), i - 1)
                l.tunes = tunes_join(l.seg_tunes(), len(l.mid), i - 1)
                l.mid, l.layers = remove_point(l.mid, l.seg_layers(), i - 1)
                self.objects = set()
                self._commit(k)
                self.selection_changed.emit()
            return
        hit = self.line_at(pos)
        if hit is None:
            return
        k, s = hit
        l = self.lines[k]
        if self._in_pair(l, segments=[s]):
            self._say("paired: unpair to add a point to the pair")
            return
        sp = self.mapToScene(pos.toPoint())
        pts = l.points()
        _, t = _seg_dist(sp.x(), sp.y(), *pts[s], *pts[s + 1])
        x = pts[s][0] + t * (pts[s + 1][0] - pts[s][0])
        y = pts[s][1] + t * (pts[s + 1][1] - pts[s][1])
        # segment s runs from point s to s+1: the new point is mid[s], points()[s + 1]
        l.widths = split_values(l.seg_widths(), len(l.mid), s)
        l.vias = point_inserted(l.pt_vias(), len(l.mid), s)
        l.corners = point_inserted(l.pt_corners(), len(l.mid), s)
        l.tunes = tunes_split(l.seg_tunes(), len(l.mid), s)
        l.mid, l.layers = insert_point(l.mid, l.seg_layers(), s, (x, y))
        self.set_selection([l.net], [("pt", l.key, s + 1)])
        self._commit(k)
        self.net_clicked.emit(l.net)
        self.selection_changed.emit()

    @staticmethod
    def segment_moved(line, s, mid, dx, dy):
        """The points of `line` (original points `mid`) with segment s moved by (dx, dy).
        Segment s runs from point s to point s+1 of [a] + mid + [b]; an end on a pad
        stays and a new point is made beside it."""
        a = (line.x0, line.y0)
        b = (line.x1, line.y1)
        n = len(mid)
        out = [tuple(p) for p in mid]
        if s + 1 <= n:                              # the far end is a point: move it
            x, y = out[s]
            out[s] = (x + dx, y + dy)
        else:                                       # the far end is pad b: a new point before it
            out.append((b[0] + dx, b[1] + dy))
        if s >= 1:                                  # the near end is a point: move it
            x, y = out[s - 1]
            out[s - 1] = (x + dx, y + dy)
        else:                                       # the near end is pad a: a new point after it
            out.insert(0, (a[0] + dx, a[1] + dy))
        return out

    @staticmethod
    def segment_moved_layers(layers, s, n):
        """The segment layers after segment_moved(s) on a line with n points: a point
        made at a pad splits a segment, the new short one keeps the layer."""
        out = list(layers)
        if s + 1 > n:                               # a new point before pad b
            out.insert(s, out[s])
        if s < 1:                                   # a new point after pad a
            out.insert(0, out[0])
        return out

    def _commit(self, k, twins=()):
        l = self.lines[k]
        self._redraw_line(k)
        self._handles()
        if twins:                                   # pair twins moved too: all the lines in one step
            ks = [k] + sorted({kk for kk, _, _ in twins} - {k})
            self.paths_changed.emit([(x.a, x.b, [tuple(p) for p in x.mid], x.seg_layers(), x.seg_widths(),
                                      x.pt_vias(), x.seg_tunes(), x.pt_corners()) for x in (self.lines[kk] for kk in ks)])
            return
        self.path_changed.emit(l.a, l.b, [tuple(p) for p in l.mid], l.seg_layers(), l.seg_widths(), l.pt_vias(),
                               l.seg_tunes(), l.pt_corners())

    # ---- pairs: twins ----
    def _pair_shape(self, key, s):
        """The shape of segment s if it is one half of a pair (with its other half)."""
        sh = self.shapes.get((key, s))
        return sh if sh and sh.kind == "pair" and sh.partner else None

    def _twins_of(self, points):
        """[(line, point, (x, y) now)]: the points of the other halves that move with the given points
        [(line, point index in points())] (pairs, see model/tuning.py)."""
        out, seen = [], set(points)
        todo = list(points)
        while todo:                                 # a chain: twins of twins (never back to the same point)
            k, i = todo.pop()
            l = self.lines[k]
            for idx, key in l.junctions:            # a J: the branch's J moves with it
                k2 = self.index.get(key)
                if idx == i and k2 is not None and self.lines[k2].branch:
                    i2 = self.lines[k2].branch[1]
                    if (k2, i2) not in seen:
                        seen.add((k2, i2))
                        out.append((k2, i2, tuple(self.lines[k2].mid[i2 - 1])))
            for s in (i - 1, i):
                sh = self._pair_shape(l.key, s)
                if sh is None:
                    continue
                k2 = self.index.get(sh.partner[0])
                if k2 is None:
                    continue
                s2 = sh.partner[1]
                start = s == i
                i2 = (s2 + 1 if sh.flip else s2) if start else (s2 if sh.flip else s2 + 1)
                if (k2, i2) not in seen and 1 <= i2 <= len(self.lines[k2].mid):
                    seen.add((k2, i2))
                    out.append((k2, i2, tuple(self.lines[k2].mid[i2 - 1])))
        return out

    def _move_twins(self, twins, dx, dy):
        for k2, i2, (x, y) in twins:
            self.lines[k2].mid[i2 - 1] = (x + dx, y + dy)
        for k2 in {t[0] for t in twins}:
            self._redraw_line(k2)

    def _in_pair(self, l, points=(), segments=()):
        return any(self._pair_shape(l.key, s) for s in segments) or \
            any(self._pair_shape(l.key, s) for i in points for s in (i - 1, i))

    def _say(self, text):
        w = self.window()
        if hasattr(w, "statusBar"):
            w.statusBar().showMessage(text)

    def mouseReleaseEvent(self, event):
        if self._pan is not None and event.button() in (Qt.MiddleButton, Qt.RightButton):
            self._pan = None
            self.unsetCursor()
            button, start = getattr(self, "_pan_from", (None, None))
            self._pan_from = (None, None)
            d = event.position() - start if start is not None else None
            if button == Qt.RightButton == event.button() and d is not None and \
                    abs(d.x()) < DRAG_PX and abs(d.y()) < DRAG_PX:
                self.right_click(event.position())
            return
        if self._seg is not None and event.button() == Qt.LeftButton:
            seg, self._seg = self._seg, None
            if seg["moved"]:
                self._commit(seg["k"], seg["twins"])
                self.selection_changed.emit()
            return
        if self._drag is not None and event.button() == Qt.LeftButton:
            k, _, moved = self._drag
            self._drag = None
            if moved:
                self._commit(k, self._twin_from[1])
                self.selection_changed.emit()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if self._pan is not None:
            d = event.position() - self._pan
            self._pan = event.position()
            # scroll, not translate: the view blits what it has and paints only the new strip
            h, v = self.horizontalScrollBar(), self.verticalScrollBar()
            h.setValue(h.value() - round(d.x())); v.setValue(v.value() - round(d.y()))
            return
        sp = self.mapToScene(event.position().toPoint())
        if self._seg is not None:
            seg = self._seg
            if not seg["moved"]:
                d = event.position() - seg["px"]
                if abs(d.x()) < DRAG_PX and abs(d.y()) < DRAG_PX:
                    return
                seg["moved"] = True
            k = seg["k"]
            l = self.lines[k]
            l.mid = self.segment_moved(l, seg["s"], seg["mid"], sp.x() - seg["start"].x(), sp.y() - seg["start"].y())
            l.layers = self.segment_moved_layers(seg["layers"], seg["s"], len(seg["mid"]))
            l.widths = self.segment_moved_layers(seg["widths"], seg["s"], len(seg["mid"]))
            l.vias = points_after_segment_move(seg["vias"], seg["s"], len(seg["mid"]))
            l.corners = points_after_segment_move(seg["corners"], seg["s"], len(seg["mid"]))
            l.tunes = tunes_after_segment_move(seg["tunes"], seg["s"], len(seg["mid"]))
            s0 = seg["s"] + (1 if seg["s"] == 0 else 0)          # a point was made at pad a: the segment moved on
            self.objects = {("seg", l.key, s0)}
            self._move_twins(seg["twins"], sp.x() - seg["start"].x(), sp.y() - seg["start"].y())
            self._redraw_line(k)
            self._handles()
            return
        if self._drag is not None:
            k, i, _ = self._drag
            self._drag[2] = True
            self.lines[k].mid[i - 1] = (sp.x(), sp.y())
            (fx, fy), twins = self._twin_from
            self._move_twins(twins, sp.x() - fx, sp.y() - fy)
            self._redraw_line(k)
            self._draw_pad_clearances()
            for item, hk, hi in self.handles:
                if (hk, hi) == (k, i):
                    item.setPos(sp)
            return
        self.hover_at(sp)
        super().mouseMoveEvent(event)

    # ---- hover ----
    def pad_at(self, x, y):
        best, bd = None, 1e9
        for p in self.pads:
            if id(p) in self.hidden_pads:
                continue
            r = max(p.sx, p.sy) / 2
            d = math.hypot(p.x - x, p.y - y)
            if d <= r and d < bd:
                best, bd = p, d
        return best

    def hover_at(self, pt):
        p = self.pad_at(pt.x(), pt.y())
        net = p.net if p else None
        if self.highlight is not None and getattr(self.highlight, "net", None) == net:
            return
        if self.highlight is not None:
            self.scene().removeItem(self.highlight)
            self.highlight = None
        if p is None:
            self.hovered.emit("")
            return
        text = f"{p.ref}.{p.number}   {p.net or '(no net)'}"
        if p.net:
            text += f"   [{self.board.netclass_of(p.net)}]"
            path = QPainterPath()
            for q in self.pads:
                if q.net == p.net:
                    path.addPath(pad_path(q))
            for l in self.lines:
                if l.net == p.net:
                    pts = l.points()
                    path.moveTo(*pts[0])
                    for q in pts[1:]:
                        path.lineTo(*q)
            item = QGraphicsPathItem(path)
            pen = QPen(QColor(255, 255, 255), 2); pen.setCosmetic(True)
            item.setPen(pen); item.setZValue(Z_HIGHLIGHT)
            item.net = net
            self.scene().addItem(item)
            self.highlight = item
        self.hovered.emit(text)


class _Group:
    """The segment items of one line."""

    def __init__(self, items):
        self.items = items
