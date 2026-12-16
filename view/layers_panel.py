# layers_panel.py
#
# "Layers": a small panel floating over the Sandbox view (top right).
# A title bar with a fold button; under it a FolderPicker with two folders,
# "Work layers" (with eyes, in their own order, virtual layers too) and
# "Others" (the board's layers not in work, in KiCad's order).
# Drag inside Work layers reorders it: the top of the list is drawn on top.
# A layer is drawn only while it is in Work layers with the eye open: KiCad's
# tracks on it, the pads only on it (a through pad: while any of its layers
# is), a via's slice of it (copper colors), and the nets' segments on it with
# their points (segments without a layer always show). A hidden thing is not
# picked either. A click on an eye only toggles it: no row picked.
#
# It is a child of the view (not of its viewport: the viewport's contents
# scroll, its children would move with them); the view places it again on
# every resize through `place()`.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

from view.scope_tree import FolderPicker

WIDTH, HEIGHT, MARGIN = 250, 340, 8


class LayersPanel(QFrame):
    fold_changed = Signal(bool)         # True: open

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName("layersPanel")
        self.setStyleSheet("#layersPanel { background: rgba(250, 250, 250, 235); border: 1px solid #999;"
                           " border-radius: 4px; }")
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 4)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        self.fold = QToolButton(autoRaise=True)
        self.fold.clicked.connect(lambda: self.set_open(not self.is_open))
        self.title = QLabel("<b>Layers</b>")
        bar.addWidget(self.fold)
        bar.addWidget(self.title)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.picker = FolderPicker("Layer", roots=("Work layers", "Others"), filter_field=False,
                                   reorderable=True)
        lay.addWidget(self.picker)
        self.is_open = True
        self.set_open(True, emit=False)

    def set_open(self, open_, emit=True):
        self.is_open = bool(open_)
        self.picker.setVisible(self.is_open)
        self.fold.setArrowType(Qt.DownArrow if self.is_open else Qt.RightArrow)
        self.fold.setToolTip("fold the layers" if self.is_open else "show the layers")
        self.place()
        if emit:
            self.fold_changed.emit(self.is_open)

    def place(self):
        vp = self.view.viewport().geometry()            # in the view's coordinates (scroll bars excluded)
        w = min(WIDTH, max(120, vp.width() - 2 * MARGIN))
        h = min(HEIGHT, max(60, vp.height() - 2 * MARGIN)) if self.is_open else self.sizeHint().height()
        self.setGeometry(vp.right() - w - MARGIN + 1, vp.top() + MARGIN, w, h)
        self.raise_()
