# defines_tab.py
#
# The "Defines" tab of the top widget: the project's named definitions, in
# sections (one so far). Kept in the project's session.toml.
#
# Track widths: a table of width classes, Name and Width (mm), and how many
# nets use each. "Default" is always the first row: its name is fixed, it
# cannot be removed, its width is the Project tab's default track width (an
# edit here changes that one too). The others: Add (a free name "W1"...,
# the default width), Remove (their nets go back to Default), names and
# widths edited in place (double click / F2). A bad edit (a taken or empty
# name, a width out of range) is refused: the window refills the table.
# Nets get a class in the Nets widget (right click: Width class) or in the
# Selection tab.

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QGroupBox, QHBoxLayout, QHeaderView, QPushButton, QScrollArea,
                               QFrame, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from model.session import DEFAULT_CLASS


class DefinesTab(QWidget):
    width_edited = Signal(str, float)       # class, new width (mm)
    renamed = Signal(str, str)              # old name, new name
    add_requested = Signal()
    remove_requested = Signal(list)         # class names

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

        box = QGroupBox("Track widths")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(4, 4, 4, 4)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Width, mm", "Nets"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._changed)
        self.table.itemSelectionChanged.connect(self._sel)
        bl.addWidget(self.table)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add")
        self.add_btn.clicked.connect(self.add_requested.emit)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.selected_classes()))
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        bl.addLayout(row)
        lay.addWidget(box)
        lay.addStretch(1)
        self._filling = False
        self._sel()

    def set_classes(self, classes, uses):
        """classes: [(name, width mm)], Default first; uses: name -> how many nets."""
        self._filling = True
        self.table.setRowCount(len(classes))
        for r, (name, wd) in enumerate(classes):
            n = QTableWidgetItem(name)
            n.setData(Qt.UserRole, name)
            w = QTableWidgetItem(f"{wd:.3f}")
            w.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            c = QTableWidgetItem(str(uses.get(name, 0)) if name != DEFAULT_CLASS else "rest")
            c.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            c.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if name == DEFAULT_CLASS:
                n.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                n.setToolTip("always there; its width is the Project tab's default track width")
            self.table.setItem(r, 0, n)
            self.table.setItem(r, 1, w)
            self.table.setItem(r, 2, c)
        self._filling = False
        self._sel()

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
        if item.column() == 0:
            self.renamed.emit(name, item.text())
        elif item.column() == 1:
            try:
                wd = float(item.text().strip().replace(",", "."))
            except ValueError:
                wd = -1.0                       # refused by the window: it refills
            self.width_edited.emit(name, wd)
