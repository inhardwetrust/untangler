# section.py
#
# A foldable section of the left column: a header button (arrow + title)
# over its widget. Folded, only the header stays and the section can't be
# made taller (so the splitter gives its room to the others); the window
# keeps the height it had, to give it back when it opens.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QToolButton, QVBoxLayout, QWidget

MAX = 16777215                          # QWIDGETSIZE_MAX


class Section(QWidget):
    toggled = Signal(bool)              # open?

    def __init__(self, title, body, parent=None):
        super().__init__(parent)
        self.title, self.body = title, body
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(1)
        self.header = QToolButton()
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setChecked(True)
        self.header.setAutoRaise(True)
        self.header.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.header.setArrowType(Qt.DownArrow)
        self.header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.header.setStyleSheet("QToolButton { font-weight: bold; text-align: left; border: none; }")
        self.header.toggled.connect(self._toggled)
        lay.addWidget(self.header)
        lay.addWidget(body)

    def is_open(self):
        return self.header.isChecked()

    def set_open(self, on, emit=True):
        if on == self.is_open():
            return
        if not emit:
            self.header.blockSignals(True)
        self.header.setChecked(on)
        self._apply(on)
        if not emit:
            self.header.blockSignals(False)

    def folded_height(self):
        m = self.layout().contentsMargins()
        return self.header.sizeHint().height() + m.top() + m.bottom()

    def _apply(self, on):
        self.header.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.body.setVisible(on)
        self.setMaximumHeight(MAX if on else self.folded_height())

    def _toggled(self, on):
        self._apply(on)
        self.toggled.emit(on)
