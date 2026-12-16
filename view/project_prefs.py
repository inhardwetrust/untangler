# project_prefs.py
#
# The "Project" tab of the top widget: the project's own preferences, kept in
# its session.toml. For now one: the default track width, the width (mm) a
# segment is drawn with once it has a layer (like a KiCad track: it scales
# with the zoom). A spin box commits on Enter, focus out or the arrows.

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from model.session import DEFAULT_TRACK_WIDTH, TRACK_WIDTH_MAX, TRACK_WIDTH_MIN


class ProjectPrefs(QWidget):
    changed = Signal(str, object)       # preference name, new value

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        form = QFormLayout()
        self.track_width = QDoubleSpinBox()
        self.track_width.setDecimals(3)
        self.track_width.setRange(TRACK_WIDTH_MIN, TRACK_WIDTH_MAX)
        self.track_width.setSingleStep(0.01)
        self.track_width.setSuffix(" mm")
        self.track_width.setKeyboardTracking(False)     # typing does not redraw at every key
        self.track_width.setValue(DEFAULT_TRACK_WIDTH)
        self.track_width.setToolTip("a segment with a layer is drawn this wide (real width, scales with the zoom)")
        self.track_width.valueChanged.connect(lambda v: self.changed.emit("track_width", round(v, 4)))
        form.addRow("Default track width", self.track_width)
        lay.addLayout(form)
        note = QLabel("Kept in the project's untangler/session.toml.")
        note.setStyleSheet("color: #777;")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addStretch(1)

    def set_values(self, session):
        """Show the session's values (no `changed` emitted)."""
        self.track_width.blockSignals(True)
        self.track_width.setValue(session.track_width)
        self.track_width.blockSignals(False)
