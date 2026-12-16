# defines_tab.py
#
# The "Defines" tab of the top widget: the project's named definitions, in
# sections. Kept in the project's session.toml.
#
# Each section is a ClassTable: Name, one or more values (mm), and how many
# things use each class. "Default" is always the first row: its name is
# fixed, it cannot be removed, its values are the Project tab's (an edit here
# changes those too). The others: Add (a free name), Remove (their users go
# back to Default), names and values edited in place (double click / F2). A
# bad edit (a taken or empty name, a value out of range) is refused: the
# window refills the table.
#
# - Track widths: Width. Nets get a class in the Nets widget (right click:
#   Width class) or the Selection tab; a segment its own (or "(net)").
# - Vias (through vias): Diameter (copper), Hole, Clearance. A point gets a
#   class in the Selection tab ("" = Default); it is kept on the point even
#   where the point is no via now.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QPushButton,
                               QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from model.session import DEFAULT_CLASS


class ClassTable(QGroupBox):
    value_edited = Signal(str, int, float)  # class, value column (0..), new value (mm; < 0: not a number)
    renamed = Signal(str, str)              # old name, new name
    add_requested = Signal()
    remove_requested = Signal(list)         # class names

    def __init__(self, title, value_labels, uses_label, default_tip, parent=None):
        super().__init__(title, parent)
        self.nvalues = len(value_labels)
        self.default_tip = default_tip
        bl = QVBoxLayout(self)
        bl.setContentsMargins(4, 4, 4, 4)
        self.table = QTableWidget(0, 2 + self.nvalues)
        self.table.setHorizontalHeaderLabels(["Name"] + list(value_labels) + [uses_label])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in range(1, 2 + self.nvalues):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._changed)
        self.table.itemSelectionChanged.connect(self._sel)
        bl.addWidget(self.table)
        self._fit_height()
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.add_btn.clicked.connect(self.add_requested.emit)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.selected_classes()))
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        bl.addLayout(row)
        self._filling = False
        self._sel()

    def set_classes(self, classes, uses):
        """classes: [(name, (value, ...))], Default first; uses: name -> how many users."""
        self._filling = True
        self.table.setRowCount(len(classes))
        last = 1 + self.nvalues
        for r, (name, values) in enumerate(classes):
            n = QTableWidgetItem(name)
            n.setData(Qt.UserRole, name)
            if name == DEFAULT_CLASS:
                n.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                n.setToolTip(self.default_tip)
            self.table.setItem(r, 0, n)
            for c, val in enumerate(values):
                it = QTableWidgetItem(f"{val:.3f}")
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, 1 + c, it)
            u = QTableWidgetItem("rest" if name == DEFAULT_CLASS else str(uses.get(name, 0)))
            u.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            u.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, last, u)
        self._filling = False
        self._fit_height()
        self._sel()

    def _fit_height(self):
        """The table as tall as its rows (no scroll bar of its own): the tab's scroll area scrolls instead,
        and a table is never squeezed to nothing when the tab is short."""
        t = self.table
        h = t.horizontalHeader().height() + 2 * t.frameWidth()
        h += sum(t.rowHeight(r) for r in range(t.rowCount()))
        if t.horizontalScrollBar().isVisible():
            h += t.horizontalScrollBar().height()
        t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        t.setFixedHeight(h + 2)

    def class_names(self):
        return [self.table.item(r, 0).data(Qt.UserRole) for r in range(self.table.rowCount())]

    def selected_classes(self):
        rows = sorted({i.row() for i in self.table.selectedItems()})
        return [self.table.item(r, 0).data(Qt.UserRole) for r in rows
                if self.table.item(r, 0).data(Qt.UserRole) != DEFAULT_CLASS]

    def _sel(self):
        self.remove_btn.setEnabled(bool(self.selected_classes()))

    def _changed(self, item):
        if self._filling:
            return
        name = self.table.item(item.row(), 0).data(Qt.UserRole)
        c = item.column()
        if c == 0:
            self.renamed.emit(name, item.text())
        elif 1 <= c <= self.nvalues:
            try:
                val = float(item.text().strip().replace(",", "."))
            except ValueError:
                val = -1.0                      # refused by the window: it refills
            self.value_edited.emit(name, c - 1, val)


class DefinesTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 4, 4, 4)
        self.widths = ClassTable("Track widths", ["Width, mm"], "Nets",
                                 "always there; its width is the Project tab's default track width")
        self.vias = ClassTable("Vias (through)", ["Diameter", "Hole", "Clearance"], "Points",
                               "always there; its values are the Project tab's default via")
        lay.addWidget(self.widths)
        lay.addWidget(self.vias)
        lay.addStretch(1)
        # the width section's parts by their old names (checks use them)
        self.table, self.add_btn, self.remove_btn = self.widths.table, self.widths.add_btn, self.widths.remove_btn

    def class_names(self):
        return self.widths.class_names()

    def selected_classes(self):
        return self.widths.selected_classes()
