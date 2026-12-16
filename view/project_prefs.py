# project_prefs.py
#
# The "Project" tab of the top widget: the project's own preferences, kept in
# its session.toml.
# - Default track width: the "Default" width class, the width (mm) a segment
#   with a layer is drawn with unless its net or itself has another class.
# - Default via (through): Diameter (copper), Hole, Clearance, mm (KiCad's
#   names): the "Default" via class, for every via point without its own.
# A spin box commits on Enter, focus out or the arrows. A via that would not
# be one (hole >= diameter) is refused: the window shows the values back.
# - Diff pair tolerance: two segments of a pair show coupled while their edges
#   are no farther apart than the pair's gap + this.

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout, QWidget

from model.session import (DEFAULT_DP_TOLERANCE, DEFAULT_TRACK_WIDTH, DEFAULT_VIA, TRACK_WIDTH_MAX, TRACK_WIDTH_MIN,
                           VIA_PARAMS)


def _spin(value, tip, lo=TRACK_WIDTH_MIN):
    s = QDoubleSpinBox()
    s.setDecimals(3)
    s.setRange(lo, TRACK_WIDTH_MAX)
    s.setSingleStep(0.01)
    s.setSuffix(" mm")
    s.setKeyboardTracking(False)        # typing does not redraw at every key
    s.setValue(value)
    s.setToolTip(tip)
    return s


class ProjectPrefs(QWidget):
    changed = Signal(str, object)       # preference name, new value

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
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
        note = QLabel("Kept in the project's untangler/session.toml.")
        note.setStyleSheet("color: #777;")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)

    def set_values(self, session):
        """Show the session's values (no `changed` emitted)."""
        boxes = [(self.track_width, session.track_width), (self.dp_tolerance, session.dp_tolerance)] + \
                [(self.via[k], session.via_default[i]) for i, k in enumerate(VIA_PARAMS)]
        for box, val in boxes:
            box.blockSignals(True)
            box.setValue(val)
            box.blockSignals(False)
