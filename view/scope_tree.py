# scope_tree.py
#
# A two-folder picker, used for "Import scope" (footprints) and "Nets":
# - folder Sandbox: the items pulled in, each with an eye (column 1, click to
#   hide / show it in the sandbox without removing it). With subfolders on
#   (Nets), Sandbox may hold folders (one level), each with its own eye;
# - folder Others: everything else, filtered by the field above.
# Folders fold; their folded state survives a refill (and is saved by the
# window in ui.json).
# Several items are selected with Ctrl / Shift; a subfolder row selects its
# items. Right click: Add to Sandbox / Remove from Sandbox / Move to ▸ /
# New folder... / Rename... / Delete folder. Drag and drop moves the selected
# items between Others, Sandbox and its folders. Double click: in Others
# adds; in Sandbox emits `activated`.
# The widget only shows; it asks for changes through signals, the window
# changes the session and calls `fill` again.

from dataclasses import dataclass

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLineEdit, QMenu, QStyle, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

KEY_ROLE = Qt.UserRole + 1
VISIBLE_ROLE = Qt.UserRole + 2
KIND_ROLE = Qt.UserRole + 3            # "root" (Sandbox / Others) | "folder" | "item"
FOLDER_PREFIX = "folder:"              # the fold key of a subfolder


@dataclass
class Entry:
    key: str                    # the ref or the net name
    text: str                   # what the row shows
    color: tuple = None         # a swatch (netclass color), or None
    dim: bool = False           # greyed (e.g. a net with no pad on the sandbox parts)
    tooltip: str = ""
    missing: bool = False       # in the sandbox but no longer on the board


def eye_icon(open_=True):
    pm = QPixmap(18, 18)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor(40, 40, 40) if open_ else QColor(150, 150, 150)
    p.setPen(QPen(col, 1.4))
    path = QPainterPath()
    path.moveTo(2, 9); path.quadTo(9, 2, 16, 9); path.quadTo(9, 16, 2, 9)
    p.drawPath(path)
    if open_:
        p.setBrush(col)
        p.drawEllipse(QPointF(9, 9), 2.4, 2.4)
    else:
        p.drawLine(3, 15, 15, 3)
    p.end()
    return QIcon(pm)


def swatch_icon(rgb):
    pm = QPixmap(10, 10)
    pm.fill(QColor(*rgb) if rgb else Qt.transparent)
    return QIcon(pm)


class _Tree(QTreeWidget):
    """Drops are not done by the tree: they become a request (the window refills)."""
    dropped = Signal(object, bool)      # the target item (None = nowhere), dropped on its lower half

    def mousePressEvent(self, event):
        """A click on an eye (column 1) toggles it and leaves the selection alone (the window refills
        the tree on a toggle: the row under the mouse goes, so no press / release pair either)."""
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if (event.button() == Qt.LeftButton and item is not None and self.columnAt(pos.x()) == 1
                and not event.modifiers() and item.data(1, VISIBLE_ROLE) is not None):
            event.accept()
            self.itemClicked.emit(item, 1)
            return
        super().mousePressEvent(event)

    def dropEvent(self, event):
        pos = event.position().toPoint()
        target = self.itemAt(pos)
        after = target is not None and pos.y() > self.visualItemRect(target).center().y()
        event.setDropAction(Qt.CopyAction)       # nothing is removed by the view itself
        event.accept()
        self.dropped.emit(target, after)


class FolderPicker(QWidget):
    add_requested = Signal(list, str)           # keys, target folder ("" = Sandbox itself)
    remove_requested = Signal(list)
    move_requested = Signal(list, str)          # keys already in the sandbox -> folder
    reorder_requested = Signal(list, str, bool)  # keys -> before (False) / after (True) the key; "" = the end
    visibility_requested = Signal(str, bool)
    folder_visibility_requested = Signal(str, bool)
    new_folder_requested = Signal(list)         # keys to move into the new folder (may be empty)
    rename_folder_requested = Signal(str)
    delete_folder_requested = Signal(str)
    activated = Signal(str)                     # double click in Sandbox
    selection_changed = Signal(list)            # the selected items' keys (a folder row: its items)

    def __init__(self, title, placeholder="filter", subfolders=False, roots=("Sandbox", "Others"),
                 filter_field=True, reorderable=False, parent=None):
        super().__init__(parent)
        self.subfolders = subfolders
        self.roots = roots              # the two folders' titles
        self.reorderable = reorderable  # (no subfolders) a drop inside the Sandbox folder reorders it
        self.menu_hook = None           # f(menu, item kind, item key, inside keys): extra actions
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.filter = QLineEdit(placeholderText=placeholder)
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        self.tree = _Tree()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([title, ""])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 26)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.setDropIndicatorShown(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setDefaultDropAction(Qt.CopyAction)
        self.tree.dropped.connect(self._dropped)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.itemSelectionChanged.connect(self._selection)
        self.tree.itemExpanded.connect(lambda it: self._folded.discard(self._fold_key(it)))
        self.tree.itemCollapsed.connect(lambda it: self._folded.add(self._fold_key(it)))
        lay.addWidget(self.filter)
        self.filter.setVisible(filter_field)
        lay.addWidget(self.tree)
        self.eye_on, self.eye_off = eye_icon(True), eye_icon(False)
        self.sandbox = self.others = None
        self.folders = {}                 # name -> item
        self._folded = set()              # "sandbox" / "others" / "folder:<name>"

    # ---- filling ----
    def fill(self, sandbox, others, folders=()):
        """sandbox: [(Entry, visible, folder)] (folder "" = Sandbox itself), others: [Entry],
        folders: [(name, visible)]. Selection, folding, scroll kept."""
        selected = {(it.data(0, KIND_ROLE), it.data(0, KEY_ROLE)) for it in self.tree.selectedItems()}
        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        bold = QFont(); bold.setBold(True)
        dir_icon = self.style().standardIcon(QStyle.SP_DirIcon)
        self.sandbox = QTreeWidgetItem(self.tree, [f"{self.roots[0]} ({len(sandbox)})"])
        self.others = QTreeWidgetItem(self.tree, [f"{self.roots[1]} ({len(others)})"])
        for f, key in ((self.sandbox, "sandbox"), (self.others, "others")):
            f.setIcon(0, dir_icon); f.setFont(0, bold)
            f.setFlags(Qt.ItemIsEnabled | Qt.ItemIsDropEnabled)
            f.setData(0, KEY_ROLE, key); f.setData(0, KIND_ROLE, "root")
        self.folders = {}
        count = {}
        for _, _, folder in sandbox:
            count[folder] = count.get(folder, 0) + 1
        for name, visible in folders:
            f = QTreeWidgetItem(self.sandbox, [f"{name} ({count.get(name, 0)})"])
            f.setIcon(0, dir_icon)
            f.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDropEnabled | Qt.ItemIsDragEnabled)
            f.setData(0, KEY_ROLE, name); f.setData(0, KIND_ROLE, "folder")
            f.setIcon(1, self.eye_on if visible else self.eye_off)
            f.setData(1, VISIBLE_ROLE, bool(visible))
            f.setToolTip(1, "hide the folder's nets" if visible else "show the folder's nets")
            self.folders[name] = f
        for e, visible, folder in sandbox:
            it = self._item(self.folders.get(folder, self.sandbox), e)
            it.setIcon(1, self.eye_on if visible else self.eye_off)
            it.setData(1, VISIBLE_ROLE, bool(visible))
            it.setToolTip(1, "hide in the sandbox" if visible else "show in the sandbox")
        for e in others:
            self._item(self.others, e)
        for it in [self.sandbox, self.others] + list(self.folders.values()):
            it.setExpanded(self._fold_key(it) not in self._folded)
        for it in self._all(with_folders=True):
            if (it.data(0, KIND_ROLE), it.data(0, KEY_ROLE)) in selected:
                it.setSelected(True)
        self.tree.blockSignals(False)
        self._apply_filter()
        self.tree.verticalScrollBar().setValue(scroll)

    def _item(self, parent, e):
        it = QTreeWidgetItem(parent, [e.text])
        it.setData(0, KEY_ROLE, e.key); it.setData(0, KIND_ROLE, "item")
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
        if e.color is not None:
            it.setIcon(0, swatch_icon(e.color))
        if e.tooltip:
            it.setToolTip(0, e.tooltip)
        if e.missing:
            it.setForeground(0, QColor(160, 60, 60))
        elif e.dim:
            it.setForeground(0, QColor(150, 150, 150))
        return it

    @staticmethod
    def _fold_key(item):
        kind, key = item.data(0, KIND_ROLE), item.data(0, KEY_ROLE)
        return FOLDER_PREFIX + key if kind == "folder" else key

    def _all(self, with_folders=False):
        """Every item row (and the subfolder rows)."""
        out = []
        for f in [self.sandbox, self.others] + list(self.folders.values()):
            if f is None:
                continue
            for i in range(f.childCount()):
                c = f.child(i)
                if c.data(0, KIND_ROLE) == "item" or (with_folders and c.data(0, KIND_ROLE) == "folder"):
                    out.append(c)
        return out

    def keys(self, folder):
        """Keys in "sandbox" (all, folders included), "others", or a subfolder's name."""
        if folder == "others":
            f = self.others
            return [f.child(i).data(0, KEY_ROLE) for i in range(f.childCount())] if f else []
        if folder == "sandbox":
            return [it.data(0, KEY_ROLE) for it in self._all() if self._in_sandbox(it)]
        f = self.folders.get(folder)
        return [f.child(i).data(0, KEY_ROLE) for i in range(f.childCount())] if f else []

    # ---- folding ----
    def folded(self):
        return sorted(self._folded)

    def set_folded(self, keys):
        """Fold the listed folders ("sandbox", "others", "folder:<name>"), unfold the others."""
        self._folded = {k for k in keys if isinstance(k, str)}
        self.tree.blockSignals(True)
        for it in [self.sandbox, self.others] + list(self.folders.values()):
            if it is not None:
                it.setExpanded(self._fold_key(it) not in self._folded)
        self.tree.blockSignals(False)

    # ---- selection ----
    def _in_sandbox(self, item):
        p = item.parent()
        return p is self.sandbox or (p is not None and p.data(0, KIND_ROLE) == "folder")

    def selected_keys(self):
        """The selected items; a selected subfolder row stands for its items. Order kept, no repeats."""
        out = []
        for it in self.tree.selectedItems():
            kind = it.data(0, KIND_ROLE)
            if kind == "item" and not it.isHidden():
                out.append(it.data(0, KEY_ROLE))
            elif kind == "folder":
                out += [it.child(i).data(0, KEY_ROLE) for i in range(it.childCount())]
        return list(dict.fromkeys(out))

    def _selection(self):
        self.selection_changed.emit(self.selected_keys())

    def select_keys(self, keys):
        """Select the rows of `keys` (no signal); empty clears."""
        keys = set(keys or ())
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        first = None
        for it in self._all():
            if it.data(0, KEY_ROLE) in keys:
                it.setSelected(True)
                first = first or it
        if first is not None and first.parent().isExpanded() and \
                (first.parent().parent() is None or first.parent().parent().isExpanded()):
            self.tree.scrollToItem(first)              # scrollToItem would unfold a folded folder
        self.tree.blockSignals(False)

    def select_key(self, key):
        self.select_keys([key] if key else [])

    # ---- filter ----
    def _apply_filter(self):
        text = self.filter.text().strip().lower()
        if self.others is None:
            return
        for i in range(self.others.childCount()):
            it = self.others.child(i)
            it.setHidden(bool(text) and text not in it.text(0).lower())

    # ---- requests ----
    def _split(self):
        """Selected keys outside / inside the sandbox (subfolder rows give their items)."""
        outside, inside = [], []
        for it in self.tree.selectedItems():
            kind = it.data(0, KIND_ROLE)
            if kind == "item" and not it.isHidden():
                (inside if self._in_sandbox(it) else outside).append(it.data(0, KEY_ROLE))
            elif kind == "folder":
                inside += [it.child(i).data(0, KEY_ROLE) for i in range(it.childCount())]
        return list(dict.fromkeys(outside)), list(dict.fromkeys(inside))

    def _target_folder(self, item):
        """A drop / menu target -> ("sandbox", folder) | ("others", None) | (None, None)."""
        if item is None:
            return None, None
        kind = item.data(0, KIND_ROLE)
        if kind == "root":
            return ("others", None) if item is self.others else ("sandbox", "")
        if kind == "folder":
            return "sandbox", item.data(0, KEY_ROLE)
        p = item.parent()
        if p is self.others:
            return "others", None
        return "sandbox", (p.data(0, KEY_ROLE) if p.data(0, KIND_ROLE) == "folder" else "")

    def _dropped(self, target, after=False):
        where, folder = self._target_folder(target)
        outside, inside = self._split()
        if where == "sandbox" and self.reorderable:
            key = target.data(0, KEY_ROLE) if target.data(0, KIND_ROLE) == "item" else ""
            if outside:
                self.add_requested.emit(outside, "")
            moved = inside + outside
            if moved and key not in moved:
                self.reorder_requested.emit(moved, key, after or not key)
            return
        if where == "others":
            if inside:
                self.remove_requested.emit(inside)
        elif where == "sandbox":
            if not self.subfolders:
                folder = ""
            if outside:
                self.add_requested.emit(outside, folder)
            if inside:
                self.move_requested.emit(inside, folder)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is not None and item.data(0, KIND_ROLE) != "root" and not item.isSelected():
            self.tree.clearSelection()
            item.setSelected(True)
        menu = QMenu(self)
        n = lambda k: f" ({len(k)})" if len(k) > 1 else ""
        kind = item.data(0, KIND_ROLE) if item is not None else None
        if kind == "root":
            if item is self.sandbox and self.subfolders:
                menu.addAction("New folder...", lambda: self.new_folder_requested.emit([]))
        else:
            outside, inside = self._split()
            if outside:
                menu.addAction(f"Add to {self.roots[0]}" + n(outside), lambda: self.add_requested.emit(outside, ""))
                if self.subfolders and self.folders:
                    sub = menu.addMenu("Add to folder")
                    for name in self.folders:
                        sub.addAction(name, lambda name=name: self.add_requested.emit(outside, name))
            if inside:
                menu.addAction(f"Remove from {self.roots[0]}" + n(inside), lambda: self.remove_requested.emit(inside))
                if self.subfolders:
                    sub = menu.addMenu("Move to")
                    sub.addAction("Sandbox", lambda: self.move_requested.emit(inside, ""))
                    for name in self.folders:
                        sub.addAction(name, lambda name=name: self.move_requested.emit(inside, name))
                    sub.addSeparator()
                    sub.addAction("New folder...", lambda: self.new_folder_requested.emit(inside))
            if kind == "folder":
                name = item.data(0, KEY_ROLE)
                menu.addSeparator()
                menu.addAction("Rename folder...", lambda: self.rename_folder_requested.emit(name))
                menu.addAction("Delete folder (its nets stay in Sandbox)",
                               lambda: self.delete_folder_requested.emit(name))
        if self.menu_hook is not None:
            self.menu_hook(menu, kind, item.data(0, KEY_ROLE) if item is not None else None,
                           self._split()[1] if kind not in (None, "root") else [])
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _clicked(self, item, column):
        if column != 1 or item is None:
            return
        kind = item.data(0, KIND_ROLE)
        visible = bool(item.data(1, VISIBLE_ROLE))
        if kind == "folder":
            self.folder_visibility_requested.emit(item.data(0, KEY_ROLE), not visible)
        elif kind == "item" and self._in_sandbox(item):
            self.visibility_requested.emit(item.data(0, KEY_ROLE), not visible)

    def _double(self, item, column):
        if item.data(0, KIND_ROLE) != "item" or column == 1:
            return
        key = item.data(0, KEY_ROLE)
        if self._in_sandbox(item):
            self.activated.emit(key)
        else:
            self.add_requested.emit([key], "")
