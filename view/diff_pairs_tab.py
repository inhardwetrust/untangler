# diff_pairs_tab.py
#
# The "Diff pairs" tab of the top widget: a table of the project's
# differential pairs, kept in its session.toml. A row: Name (edited in
# place), the two nets (Net 1 / Net 2: a combo box over the board's nets,
# type to search), Gap (mm, edited in place) — KiCad's diff pair gap: the
# space between the two tracks' edges, not their centers.
# Add makes "DP1"..., with no nets yet; Remove drops the selected rows;
# "Find _P / _N" adds a pair for every two nets named alike but for a
# trailing _P / _N (or +/-) that are in no pair yet.
# A net is in one pair at most; a bad edit is refused and the window refills.
# The pairs are not drawn together: the Sandbox marks where two of their
# segments run coupled (see sandbox_view.py), and picking one net of a pair
# highlights both.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QCompleter, QHBoxLayout, QHeaderView, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

NAME, NET1, NET2, GAP = range(4)


class DiffPairsTab(QWidget):
    edited = Signal(str, str, object)       # pair name, "name" | "p" | "n" | "gap", value
    add_requested = Signal()
    remove_requested = Signal(list)         # pair names
    find_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Net 1", "Net 2", "Gap, mm"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(NAME, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(NET1, QHeaderView.Stretch)
        h.setSectionResizeMode(NET2, QHeaderView.Stretch)
        h.setSectionResizeMode(GAP, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._changed)
        self.table.itemSelectionChanged.connect(self._sel)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.add_btn.clicked.connect(self.add_requested.emit)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.selected_pairs()))
        self.find_btn = QPushButton("Find _P / _N")
        self.find_btn.setToolTip("a pair for every two nets named alike but for a trailing _P / _N (or + / -), "
                                 "not in a pair yet")
        self.find_btn.clicked.connect(self.find_requested.emit)
        for b in (self.add_btn, self.remove_btn, self.find_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self._filling = False
        self.nets = []
        self._sel()

    def _net_box(self, name, col, current):
        box = QComboBox()
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.NoInsert)
        box.addItem("", "")
        for n in self.nets:
            box.addItem(n, n)
        if current and current not in self.nets:
            box.addItem(current, current)       # not on the board (any more): shown, kept
        box.setCurrentIndex(max(0, box.findData(current)))
        c = box.completer()
        c.setFilterMode(Qt.MatchContains)
        c.setCaseSensitivity(Qt.CaseInsensitive)
        c.setCompletionMode(QCompleter.PopupCompletion)
        box.activated.connect(lambda i, box=box: self._net_chosen(name, col, box))
        box.lineEdit().editingFinished.connect(lambda box=box: self._net_typed(name, col, box))
        box.setProperty("current_net", current)
        return box

    def set_pairs(self, pairs, nets):
        """pairs: [[name, p, n, gap]]; nets: the board's net names (the choices)."""
        self._filling = True
        self.nets = list(nets)
        self.table.setRowCount(len(pairs))
        for r, (name, p, n, gap) in enumerate(pairs):
            it = QTableWidgetItem(name)
            it.setData(Qt.UserRole, name)
            self.table.setItem(r, NAME, it)
            for col, net in ((NET1, p), (NET2, n)):
                ph = QTableWidgetItem()
                ph.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.table.setItem(r, col, ph)
                self.table.setCellWidget(r, col, self._net_box(name, col, net))
            g = QTableWidgetItem(f"{gap:.3f}")
            g.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, GAP, g)
        self._filling = False
        self._sel()

    def pair_names(self):
        return [self.table.item(r, NAME).data(Qt.UserRole) for r in range(self.table.rowCount())]

    def net_box(self, name, col):
        r = self.pair_names().index(name)
        return self.table.cellWidget(r, col)

    def selected_pairs(self):
        rows = sorted({i.row() for i in self.table.selectedItems()} |
                      {i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.table.item(r, NAME).data(Qt.UserRole) for r in rows]

    def _sel(self):
        self.remove_btn.setEnabled(bool(self.selected_pairs()))

    def _net_chosen(self, name, col, box):
        net = box.currentData() if box.currentData() is not None else box.currentText().strip()
        if net != box.property("current_net"):
            self.edited.emit(name, "p" if col == NET1 else "n", net)

    def _net_typed(self, name, col, box):
        text = box.currentText().strip()
        if text == (box.property("current_net") or ""):
            return
        i = box.findText(text, Qt.MatchFixedString)
        self.edited.emit(name, "p" if col == NET1 else "n", box.itemData(i) if i >= 0 else text)

    def _changed(self, item):
        if self._filling:
            return
        name = self.table.item(item.row(), NAME).data(Qt.UserRole)
        if item.column() == NAME:
            self.edited.emit(name, "name", item.text())
        elif item.column() == GAP:
            try:
                val = float(item.text().strip().replace(",", "."))
            except ValueError:
                val = -1.0                      # refused by the window: it refills
            self.edited.emit(name, "gap", val)
