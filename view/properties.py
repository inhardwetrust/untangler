# properties.py
#
# "Properties": what is selected and its properties, as in KiCad.
# The window gives a summary line and fields; a field holds one value per
# selected object. Equal values show as such; different ones as <mixed>.
# An editable field, changed, emits `edited(name, value)`: the window applies
# the value to every selected object (one undo step).
# Field kinds: "text" (read-only), "float" (a number field), "choice" (a list).
# A float field with a `step` is a spin box (arrows, wheel, up / down keys):
# each step applies at once; <mixed> sits just under its range, so the first
# step up gives the lowest value. The edited field keeps the focus after the
# form is rebuilt, so the arrows can be pressed on.

from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QLabel, QLineEdit, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

MIXED = "<mixed>"


class _WheelGuard(QObject):
    """A spin box / combo box in a scrolling panel: the wheel changes it only once it has the focus
    (click it first); otherwise the panel scrolls."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and not obj.hasFocus():
            p = obj.parentWidget()
            while p is not None and not isinstance(p, QAbstractScrollArea):
                p = p.parentWidget()
            if p is not None:                   # hand the wheel to the panel's scroll bar
                QApplication.sendEvent(p.verticalScrollBar(), event)
            return True
        return False


_guard = None


def wheel_only_focused(w):
    global _guard
    if _guard is None:
        _guard = _WheelGuard()
    w.setFocusPolicy(Qt.StrongFocus)
    w.installEventFilter(_guard)
    return w


@dataclass
class Field:
    name: str                   # the key edited() gives back
    label: str
    kind: str = "text"          # text | float | choice
    values: list = field(default_factory=list)      # one per object
    choices: list = field(default_factory=list)     # choice: [(value, text), ...]
    editable: bool = True
    fmt: str = "{:.3f}"         # float: how a value is shown
    step: float = 0.0           # float: > 0 makes it a spin box with arrows
    lo: float = 0.0             # the spin box's range
    hi: float = 1e6
    decimals: int = 3
    suffix: str = ""

    def common(self):
        """The one value of all objects, or MIXED (no objects: "")."""
        vals = list(dict.fromkeys(self.values))
        return vals[0] if len(vals) == 1 else (MIXED if vals else "")


class PropertiesPanel(QWidget):
    edited = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # everything scrolls: many fields never resize the panel (nor push the widgets under it)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        outer.addWidget(self.scroll)
        inner = QWidget()
        self.scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 2, 4, 2)
        self.summary = QLabel("Nothing selected")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.DontWrapRows)
        lay.addWidget(self.form_host)
        lay.addStretch(1)
        self.widgets = {}               # name -> editor / label (checks use it)
        self.fields = []
        self._refocus = None            # the field edited last: focused again after the rebuild

    def show_fields(self, summary, fields=()):
        self.summary.setText(summary)
        while self.form.rowCount():
            self.form.removeRow(0)      # deletes the row's widgets
        self.widgets, self.fields = {}, list(fields)
        for f in self.fields:
            self.form.addRow(f.label, self._editor(f))
        e = self.widgets.get(self._refocus)
        self._refocus = None
        if isinstance(e, QDoubleSpinBox) and e.isEnabled():
            e.setFocus()

    def _editor(self, f):
        cur = f.common()
        if f.kind == "float" and f.editable and f.step > 0:
            e = QDoubleSpinBox()
            e.setDecimals(f.decimals)
            e.setSingleStep(f.step)
            e.setSuffix(f.suffix)
            e.setKeyboardTracking(False)        # typing applies on Enter / leaving, the arrows at once
            e.setAccelerated(True)
            wheel_only_focused(e)
            if cur == MIXED:
                e.setRange(f.lo - f.step, f.hi)
                e.setSpecialValueText(MIXED)    # shown at the minimum
                e.setValue(f.lo - f.step)
            else:
                e.setRange(f.lo, f.hi)
                e.setValue(float(cur) if cur != "" else f.lo)
            e.valueChanged.connect(lambda value, e=e, f=f: self._spin_done(e, f, value))
        elif f.kind == "float" and f.editable:
            e = QLineEdit()
            v = QDoubleValidator(); v.setNotation(QDoubleValidator.StandardNotation)
            e.setValidator(v)
            shown = "" if cur in (MIXED, "") else f.fmt.format(cur)
            e.setText(shown)
            e.setPlaceholderText(MIXED if cur == MIXED else "")
            e.editingFinished.connect(lambda e=e, f=f, shown=shown: self._float_done(e, f, shown))
        elif f.kind == "choice" and f.editable:
            e = QComboBox()
            # long item texts must not widen the form past the panel (its right edge, the arrows, cut off)
            e.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            e.setMinimumContentsLength(8)
            e.setMinimumWidth(80)               # an explicit minimum: the layout ignores the size hint
            vals = [v for v, _ in f.choices]
            if cur == MIXED:
                e.addItem(MIXED, None)
            for v, text in f.choices:
                e.addItem(text, v)
            e.setCurrentIndex(0 if cur == MIXED else max(0, vals.index(cur) if cur in vals else 0))
            e.activated.connect(lambda i, e=e, f=f: self._choice_done(e, f))
        else:
            if cur == MIXED or cur == "":
                text = cur
            elif f.kind == "float":
                text = f.fmt.format(cur)
            elif f.kind == "choice":
                text = dict(f.choices).get(cur, str(cur))
            else:
                text = str(cur)
            e = QLabel(text)
            e.setWordWrap(True)
            e.setTextInteractionFlags(Qt.TextSelectableByMouse)     # can be copied
        self.widgets[f.name] = e
        return e

    def _float_done(self, e, f, shown):
        text = e.text().strip().replace(",", ".")
        if not text or text == shown:
            return
        try:
            value = float(text)
        except ValueError:
            return
        self._emit(f.name, value)

    def _spin_done(self, e, f, value):
        if value < f.lo - 1e-12:                # back down onto <mixed>: nothing to apply
            return
        if len(set(f.values)) == 1 and abs(f.values[0] - value) < 1e-9:
            return
        self._refocus = f.name
        self._emit(f.name, round(value, f.decimals))

    def _emit(self, name, value):
        # later: the window rebuilds the form, which deletes the editor whose signal runs now
        QTimer.singleShot(0, lambda: self.edited.emit(name, value))

    def _choice_done(self, e, f):
        value = e.currentData()
        if value is None and e.currentText() == MIXED:
            return
        if len(set(f.values)) == 1 and f.values[0] == value:
            return
        self._emit(f.name, value)
