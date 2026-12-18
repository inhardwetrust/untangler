# project_prefs.py
#
# The "Project" tab of the top widget: the project's own preferences, kept in
# its session.toml. It scrolls (the top panel is short); the wheel over a
# number box scrolls the tab until the box is clicked (focused).
# - Default track width: the "Default" width class, the width (mm) a segment
#   with a layer is drawn with unless its net or itself has another class.
# - Default via (through): Diameter (copper), Hole, Clearance, mm (KiCad's
#   names): the "Default" via class, for every via point without its own.
# A spin box commits on Enter, focus out or the arrows. A via that would not
# be one (hole >= diameter) is refused: the window shows the values back.
# - Diff pair tolerance: two segments of a pair show coupled while their edges
#   are no farther apart than the pair's gap + this.
# - New meander: the amplitude and spacing a segment's meander starts with
#   (each meander then keeps its own, edited in the Selection tab).
# - Corner radius: the radius a point's corner gets when it is rounded (point
#   menu, Properties, Edit > Round meander joints); a corner keeps its own.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QFrame, QGroupBox, QLabel, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from view.properties import wheel_only_focused

from model.session import (CORNER_RADIUS_MAX, DEFAULT_CORNER_RADIUS, DEFAULT_DP_TOLERANCE, DEFAULT_TRACK_WIDTH,
                           DEFAULT_TUNE, DEFAULT_VIA, TRACK_WIDTH_MAX, TRACK_WIDTH_MIN, VIA_PARAMS)


def _spin(value, tip, lo=TRACK_WIDTH_MIN):
    s = QDoubleSpinBox()
    s.setDecimals(3)
    s.setRange(lo, TRACK_WIDTH_MAX)
    s.setSingleStep(0.01)
    s.setSuffix(" mm")
    s.setKeyboardTracking(False)        # typing does not redraw at every key
    s.setValue(value)
    s.setToolTip(tip)
    wheel_only_focused(s)               # the wheel scrolls the panel, not the value under the mouse
    return s


class ProjectPrefs(QWidget):
    changed = Signal(str, object)       # preference name, new value

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # the top panel is short: everything scrolls (like Defines)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        outer.addWidget(self.scroll)
        inner = QWidget()
        self.scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 4, 4, 4)
        form = QFormLayout()
        self.track_width = _spin(DEFAULT_TRACK_WIDTH,
                                 "a segment with a layer is drawn this wide (real width, scales with the zoom)")
        self.track_width.valueChanged.connect(lambda v: self.changed.emit("track_width", round(v, 4)))
        form.addRow("Default track width", self.track_width)
        lay.addLayout(form)
        box = QGroupBox("Default via (through)")
        vf = QFormLayout(box)
        tips = ("the copper ring's outer diameter", "the drilled hole", "the free space kept around the copper")
        self.via = {}
        for i, (k, label) in enumerate(zip(VIA_PARAMS, ("Diameter", "Hole", "Clearance"))):
            s = _spin(DEFAULT_VIA[i], tips[i], 0.0 if k == "clearance" else TRACK_WIDTH_MIN)
            s.valueChanged.connect(lambda v, k=k: self.changed.emit(f"via_{k}", round(v, 4)))
            vf.addRow(label, s)
            self.via[k] = s
        lay.addWidget(box)
        df = QFormLayout()
        self.dp_tolerance = _spin(DEFAULT_DP_TOLERANCE, "two segments of a diff pair are shown coupled while their "
                                  "edges are no farther apart than the pair's gap + this", 0.0)
        self.dp_tolerance.valueChanged.connect(lambda v: self.changed.emit("dp_tolerance", round(v, 4)))
        df.addRow("Diff pair tolerance", self.dp_tolerance)
        lay.addLayout(df)
        tb = QGroupBox("New meander (length tuning)")
        tf = QFormLayout(tb)
        self.tune = {}
        for i, (k, label, tip) in enumerate((("amplitude", "Amplitude", "the full height across the segment"),
                                             ("spacing", "Spacing", "the step between two neighbouring legs"))):
            s = _spin(DEFAULT_TUNE[i], tip)
            s.setRange(TRACK_WIDTH_MIN, 50.0)
            s.valueChanged.connect(lambda v, k=k: self.changed.emit(f"tune_{k}", round(v, 4)))
            tf.addRow(label, s)
            self.tune[k] = s
        c = _spin(DEFAULT_TUNE[2], "the corners' radius, % of spacing / 2: 0 square, 100 round turns (KiCad's corner radius %)")
        c.setRange(0.0, 100.0); c.setDecimals(0); c.setSingleStep(10); c.setSuffix(" %"); c.setValue(DEFAULT_TUNE[2])
        c.valueChanged.connect(lambda v: self.changed.emit("tune_corner", round(v, 1)))
        tf.addRow("Corner", c)
        self.tune["corner"] = c
        lay.addWidget(tb)
        cf = QFormLayout()
        self.corner_radius = _spin(DEFAULT_CORNER_RADIUS, "a corner rounded (point menu, Properties, Edit > Round "
                                   "meander joints) gets this radius; each corner keeps its own after")
        self.corner_radius.setRange(0.01, CORNER_RADIUS_MAX)
        self.corner_radius.valueChanged.connect(lambda v: self.changed.emit("corner_radius", round(v, 4)))
        cf.addRow("Corner radius", self.corner_radius)
        lay.addLayout(cf)
        note = QLabel("Kept in the project's untangler/session.toml.")
        note.setStyleSheet("color: #777;")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)

    def set_values(self, session):
        """Show the session's values (no `changed` emitted)."""
        boxes = [(self.track_width, session.track_width), (self.dp_tolerance, session.dp_tolerance),
                 (self.corner_radius, session.corner_radius),
                 (self.tune["amplitude"], session.tune_default[0]), (self.tune["spacing"], session.tune_default[1]), (self.tune["corner"], session.tune_default[2])] + \
                [(self.via[k], session.via_default[i]) for i, k in enumerate(VIA_PARAMS)]
        for box, val in boxes:
            box.blockSignals(True)
            box.setValue(val)
            box.blockSignals(False)
