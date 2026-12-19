# main_window.py
#
# The untangler works on one KiCad project at a time (File > Open Project,
# Recent Projects; the last one opens at start). Its data lives in the
# project, in <project dir>/untangler/ (the session).
# The board comes from the running KiCad if it has this project's board open
# ("live"), else from the project's .kicad_pcb file ("file"). Pull re-reads.
#
# Left column: Import scope (footprints), Nets (only the nets in its Sandbox
# folder draw lines), Net classes (line visibility), Numbers.
# Right: the Sandbox view. Toolbar: Pull, Fit, Copper, Lines.
#
# The interface's state is the project's too: <project dir>/untangler/ui.json
# (window, splitters, folded folders, filters, toggles, camera, selected net),
# written on close and when another project is opened, applied when the
# project opens. App settings keep only the recent projects and the window
# for "no project".

import datetime
import json
import math
import os
import shutil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QColorDialog, QComboBox, QMenu, QMessageBox, QFileDialog, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow, QSplitter,
                               QSizePolicy, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import app_settings
from kicad import pcb_swap
from kicad.live import LiveError, load_live, open_board_for
from kicad.schematic import Schematic, SchematicError
from kicad.pcbfile import load_pcb
from model.connections import connection_lines, crossing_pairs, crossing_table
from model.corners import apply_corners, corner_reason
from model.meander import polyline_length
from model.tuning import TUNE_KEYS, align, has_meander, link_norm, members, params, resolve, single_entry
from model.session import (CORNER_RADIUS_MAX, DEFAULT_CLASS, TRACK_WIDTH_MIN, VIA_PARAMS, SandboxItem, Session,
                           corner_norm, tune_error, tune_norm)
from model.swaps import apply_swaps, final_nets, rekey_branches, rekey_paths
from view.sandbox_view import LINE_DEFAULT, SandboxView
from model.board import natural_key
from view.layers_panel import LayersPanel
from view.section import Section
from view.defines_tab import DefinesTab
from view.diff_pairs_tab import DiffPairsTab
from model.pairs import find_pairs
from view.project_prefs import ProjectPrefs
from view.properties import MIXED as MIXED_NETS, Field, PropertiesPanel
from view.scope_tree import swatch_icon, Entry, FolderPicker

MAX_RECENT = 10


def swatch(rgb):
    pm = QPixmap(12, 12)
    pm.fill(QColor(*rgb) if rgb else QColor(*LINE_DEFAULT))
    return QIcon(pm)


def project_files(path):
    """A .kicad_pro (or a folder / .kicad_pcb of a project) -> (.kicad_pro, .kicad_pcb, project dir)."""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        pros = [f for f in os.listdir(path) if f.endswith(".kicad_pro")]
        if len(pros) != 1:
            raise ValueError(f"{path}: {'no' if not pros else 'more than one'} .kicad_pro in the folder")
        path = os.path.join(path, pros[0])
    stem = os.path.splitext(path)[0]
    pro, pcb = stem + ".kicad_pro", stem + ".kicad_pcb"
    if not os.path.isfile(pcb):
        raise ValueError(f"{pcb}: no board file")
    return pro, pcb, os.path.dirname(path)


# the outline color of a segment on a board layer (virtual layers have their own)
BOARD_LAYER_COLORS = {"F.Cu": (200, 52, 52), "In1.Cu": (127, 200, 127), "In2.Cu": (206, 125, 44),
                      "In3.Cu": (79, 203, 203), "In4.Cu": (219, 98, 139), "B.Cu": (77, 127, 196)}



def mark_branches(lines, ses):
    """Lines' `branch` / `junctions` (model/connections.py) from the session's branches."""
    by = {l.key: l for l in lines}
    for l in lines:
        l.branch, l.junctions = (), []
    for key, (trunk, at) in ses.branches.items():
        l, t = by.get(key), by.get(trunk)
        if l is None:
            continue
        pts = l.points()
        j = next((i for i in range(1, len(pts) - 1) if abs(pts[i][0] - at[0]) < 1e-4 and abs(pts[i][1] - at[1]) < 1e-4),
                 None)
        if j is None:
            continue
        l.branch = (trunk, j, "a" if l.a == ses.branch_pad(key) else "b")
        if t is not None:
            tp = t.points()
            i = next((i for i in range(1, len(tp) - 1)
                      if abs(tp[i][0] - at[0]) < 1e-4 and abs(tp[i][1] - at[1]) < 1e-4), None)
            if i is not None:
                t.junctions.append((i, key))


def overlap_branches(lines, ses):
    """[(branch key, trunk key, J)]: pairs of lines of a net that share a pad and run from it over the
    same points (at least one): J the last shared point; the longer line is the trunk."""
    out, taken = [], set(ses.branches)
    from model.connections import line_length
    for i, l1 in enumerate(lines):
        for l2 in lines[i + 1:]:
            if l1.net != l2.net or l1.key in taken or l2.key in taken:
                continue
            pad = set(l1.key.split("|")) & set(l2.key.split("|"))
            if len(pad) != 1:
                continue
            pad = pad.pop()
            p1 = l1.points() if l1.a == pad else l1.points()[::-1]
            p2 = l2.points() if l2.a == pad else l2.points()[::-1]
            n = 0
            while n + 1 < min(len(p1), len(p2)) - 1 and abs(p1[n + 1][0] - p2[n + 1][0]) < 1e-4 and \
                    abs(p1[n + 1][1] - p2[n + 1][1]) < 1e-4:
                n += 1
            if n < 1:
                continue
            trunk, tail = (l1, l2) if line_length(l1) >= line_length(l2) else (l2, l1)
            out.append((tail.key, trunk.key, tuple(p1[n])))
            taken.add(tail.key)
    return out

class MainWindow(QMainWindow):
    def __init__(self, project=None, use_live=True):
        super().__init__()
        self.project = None                     # the .kicad_pro
        self.pcb = self.project_dir = None
        self.use_live = use_live                # checks turn the live source off
        self.source = ""                        # "live" | "file" | "" (nothing read)
        self.board = None                       # KiCad's board with the local swaps applied (what is drawn)
        self.kicad_board = None                 # KiCad's board as read
        self.session = Session()
        self.lines, self.pairs, self.table = [], [], {"total": 0, "by_class": {}}
        self.error = ""

        self.scope = FolderPicker("Import scope", "filter: ref or value")
        self.scope.add_requested.connect(self.add_to_sandbox)
        self.scope.remove_requested.connect(self.remove_from_sandbox)
        self.scope.visibility_requested.connect(self.set_visible)
        self.scope.activated.connect(self.zoom_to)
        self.netpick = FolderPicker("Nets", "filter: net name", subfolders=True)
        self.netpick.add_requested.connect(self.add_nets)
        self.netpick.remove_requested.connect(self.remove_nets)
        self.netpick.move_requested.connect(self.move_nets)
        self.netpick.visibility_requested.connect(self.set_net_visible)
        self.netpick.folder_visibility_requested.connect(self.set_folder_visible)
        self.netpick.new_folder_requested.connect(self.new_folder)
        self.netpick.rename_folder_requested.connect(self.rename_folder)
        self.netpick.delete_folder_requested.connect(self.delete_folder)
        self.netpick.selection_changed.connect(self.select_nets)
        self.undo_stack, self.redo_stack = [], []           # snapshots: (session.paths, session.swaps)
        self.classes = QListWidget()
        self.classes.itemChanged.connect(self._class_toggled)
        self.numbers = QTreeWidget()
        self.numbers.setHeaderLabels(["Crossings", ""])
        self.numbers.setRootIsDecorated(False)
        self.numbers.setColumnWidth(0, 210)

        left = self.left = QSplitter(Qt.Vertical)
        self.props = PropertiesPanel()
        self.props.edited.connect(self.edit_property)
        self.prefs = ProjectPrefs()
        self.prefs.changed.connect(self.set_pref)
        self.top_tabs = QTabWidget()            # the top widget: the selection's properties / the project's
        self.top_tabs.setDocumentMode(True)
        self.top_tabs.addTab(self.props, "Selection")
        self.top_tabs.addTab(self.prefs, "Project")
        self.defines = DefinesTab()
        dw, dv = self.defines.widths, self.defines.vias
        dw.value_edited.connect(lambda name, i, val: self.set_class_width(name, val))
        dw.renamed.connect(self.rename_width_class)
        dw.add_requested.connect(self.add_width_class)
        dw.remove_requested.connect(self.remove_width_classes)
        dv.value_edited.connect(self.set_via_param)
        dv.renamed.connect(self.rename_via_class)
        dv.add_requested.connect(self.add_via_class)
        dv.remove_requested.connect(self.remove_via_classes)
        self.top_tabs.addTab(self.defines, "Defines")
        self.pairs_tab = DiffPairsTab()
        self.pairs_tab.edited.connect(self.edit_diff_pair)
        self.pairs_tab.add_requested.connect(self.add_diff_pair)
        self.pairs_tab.remove_requested.connect(self.remove_diff_pairs)
        self.pairs_tab.find_requested.connect(self.find_diff_pairs)
        self.top_tabs.addTab(self.pairs_tab, "Diff pairs")
        self.top_tabs.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        self.scope.tree.setHeaderLabels(["Name", ""])
        self.netpick.tree.setHeaderLabels(["Name", ""])
        self.sections = [Section("Properties", self.top_tabs), Section("Import scope", self.scope),
                         Section("Nets", self.netpick), Section("Net classes (lines)", self.classes),
                         Section("Numbers", self.numbers)]
        self.section_sizes = {}                 # title -> height before it was folded
        for i, sec in enumerate(self.sections):
            left.addWidget(sec)
            left.setCollapsible(i, False)
            sec.toggled.connect(lambda on, i=i: self._section_toggled(i, on))
        left.setSizes([170, 240, 280, 130, 170])
        self.view = SandboxView()
        self.view.hovered.connect(lambda t: self.statusBar().showMessage(t))
        self.view.selection_changed.connect(self._view_selection)
        self.view.segment_menu.connect(self.show_segment_menu)
        self.view.pad_menu.connect(lambda pid, gpos: self.pad_menu(pid).exec(gpos))
        self.view.point_menu.connect(lambda key, i, gpos: self.point_menu(key, i).exec(gpos))
        self.view.via_menu.connect(lambda key, gpos: self.via_menu(key).exec(gpos))
        self.view.path_changed.connect(self.change_path)
        self.view.paths_changed.connect(self.pair_drag_done)
        self.layers = LayersPanel(self.view)
        self.view.overlays.append(self.layers)
        lp = self.layerpick = self.layers.picker
        lp.selection_changed.connect(self._layer_picked)
        lp.add_requested.connect(self.add_layers)
        lp.remove_requested.connect(self.remove_layers)
        lp.visibility_requested.connect(self.set_layer_visible)
        lp.reorder_requested.connect(self.move_layers)
        lp.menu_hook = self._layer_menu
        self.netpick.menu_hook = self._net_menu
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.addWidget(left)
        self.splitter.addWidget(self.view)
        self.splitter.setSizes([320, 1100])
        self.setCentralWidget(self.splitter)

        m = self.menuBar().addMenu("&File")
        m.addAction("&Open Project...", self.open_dialog, QKeySequence.Open)
        self.recent_menu = m.addMenu("Recent Projects")
        m.addSeparator()
        m.addAction("&Quit", self.close, QKeySequence.Quit)
        e = self.menuBar().addMenu("&Edit")
        self.act_undo = e.addAction("&Undo", self.undo, QKeySequence.Undo)
        self.act_redo = e.addAction("&Redo", self.redo, QKeySequence.Redo)
        e.addSeparator()
        e.addAction("Round meander joints", self.round_meander_joints).setToolTip(
            "every point where a meander meets the next segment (a single line's, not a via) gets the Project's\n"
            "corner radius, unless it is rounded already; the picked nets only, else all the lines")
        e.addAction("Branch overlapping lines (J)", self.branch_overlaps).setToolTip(
            "every line that runs from a pad back along another line of its net becomes that line's branch:\n"
            "the shared part is the trunk's only (J: where they part)")
        self._undo_state()

        tb = QToolBar("main"); tb.setMovable(False)
        self.addToolBar(tb)
        tb.addAction("Pull", self.pull).setToolTip("re-read the board (live KiCad if it has this project open, else the file)")
        tb.addAction("Fit", self.view.fit).setToolTip("frame the sandbox (F)")
        self.act_copper = QAction("Copper", self, checkable=True, checked=True)
        self.act_copper.toggled.connect(self.view.set_copper_visible)
        self.act_lines = QAction("Lines", self, checkable=True, checked=True)
        self.act_lines.toggled.connect(self.view.set_lines_visible)
        self.act_pad_text = QAction("Pad text", self, checkable=True, checked=True)
        self.act_pad_text.setToolTip("pad numbers and nets, as in KiCad (shown once the pads are big enough on screen)")
        self.act_pad_text.toggled.connect(self.view.set_pad_text_visible)
        tb.addSeparator(); tb.addAction(self.act_copper); tb.addAction(self.act_lines); tb.addAction(self.act_pad_text)
        self.pad_mode = QComboBox()
        self.pad_mode.addItem("Pads: net colors", "net")
        self.pad_mode.addItem("Pads: copper colors", "copper")
        self.pad_mode.setToolTip("pads in their net(class) colors, or in their copper layer's color as in KiCad")
        self.pad_mode.currentIndexChanged.connect(self._pad_mode_changed)
        tb.addWidget(self.pad_mode)
        self.source_label = QLabel()
        tb.addSeparator()
        self.act_apply = tb.addAction("Apply swaps to KiCad", self.apply_swaps_to_kicad)
        self.act_apply.setToolTip("write the local swaps into the KiCad schematic (labels) and the board's copper")
        self.act_apply.setEnabled(False)
        self.act_discard = tb.addAction("Discard swaps", self.discard_swaps)
        self.act_discard.setToolTip("back to KiCad's nets: every local swap undone (Ctrl+Z brings them back)")
        self.act_discard.setEnabled(False)
        tb.addSeparator()
        self.act_claude = QAction("Claude edits", self, checkable=True, checked=False)
        self.act_claude.setToolTip("let Claude change the routes through the control channel (each change one undo "
                                   "step); off: Claude only looks")
        tb.addAction(self.act_claude)
        tb.addSeparator(); tb.addWidget(self.source_label)

        self.settings = app_settings.load()
        w = self.settings.get("window")
        try:
            self.setGeometry(int(w["x"]), int(w["y"]), int(w["width"]), int(w["height"]))
        except (KeyError, TypeError, ValueError):
            self.resize(1500, 950)
        if isinstance(self.settings.get("splitter"), list):
            self.splitter.setSizes([int(x) for x in self.settings["splitter"]][:2])
        self._fill_recent()
        if project is None:
            project = next((p for p in self._recent() if os.path.isfile(p)), None)
        if project:
            self.open_project(project)
        else:
            self._title()
            self.statusBar().showMessage("File > Open Project... to start")

    def _section_toggled(self, i, on):
        """A section folded: its height kept, its room to the others; opened: the height back,
        taken from the tallest open section."""
        sizes = self.left.sizes()
        sec = self.sections[i]
        if not on:
            self.section_sizes[sec.title] = max(sizes[i], 60)
            return                              # the splitter shares the room out itself
        want = self.section_sizes.get(sec.title, 150)
        others = [j for j, s in enumerate(self.sections) if j != i and s.is_open()]
        if others:
            j = max(others, key=lambda j: sizes[j])
            give = min(want - sizes[i], max(sizes[j] - 60, 0))
            sizes[j] -= give
            sizes[i] += give
            self.left.setSizes(sizes)

    def _title(self):
        name = os.path.splitext(os.path.basename(self.project))[0] if self.project else "no project"
        self.setWindowTitle(f"Untangler — {name}" + (f" ({self.source})" if self.source else ""))

    # ---- projects ----
    def _recent(self):
        r = self.settings.get("recent_projects")
        return [p for p in r if isinstance(p, str)] if isinstance(r, list) else []

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self._recent():
            self.recent_menu.addAction(p, lambda p=p: self.open_project(p))
        self.recent_menu.setEnabled(bool(self._recent()))

    def ask_project(self):
        """The file dialog (checks replace this)."""
        start = os.path.dirname(self.project) if self.project else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open KiCad project", start, "KiCad project (*.kicad_pro)")
        return path

    def open_dialog(self):
        path = self.ask_project()
        if path:
            self.open_project(path)

    def open_project(self, path):
        """Open a KiCad project (.kicad_pro, its folder or its .kicad_pcb); returns an error text or ""."""
        try:
            pro, pcb, pdir = project_files(path)
        except ValueError as error:
            self.statusBar().showMessage(f"not opened: {error}")
            return str(error)
        if self.project:
            self.save_ui()                      # the project we leave keeps its look
        self.project, self.pcb, self.project_dir = pro, pcb, pdir
        self.board, self.kicad_board, self.source = None, None, ""
        self.session = Session.load(Session.path_for(pdir))
        self.undo_stack, self.redo_stack = [], []
        self._undo_state()
        self.view.selected = set()
        rec = [pro] + [p for p in self._recent() if os.path.normcase(p) != os.path.normcase(pro)]
        self.settings["recent_projects"] = rec[:MAX_RECENT]
        app_settings.save(self.settings)
        self._fill_recent()
        ui = self.load_ui()
        err = self.pull(fit=not ui.get("view_box"))
        self.apply_ui(ui)
        if self.session.error:
            self.statusBar().showMessage(f"session not read: {self.session.error}")
        return err

    # ---- source ----
    def pull(self, fit=False):
        """Read the board again (live if KiCad has this project open, else the file); an error text or ""."""
        if not self.project:
            return "no project open"
        try:
            live = open_board_for(self.project_dir) if self.use_live else None
            board = load_live(live) if live is not None else load_pcb(self.pcb, self.project)
            source = "live" if live is not None else "file"
        except (LiveError, OSError, ValueError) as error:
            self.error = str(error)
            self.statusBar().showMessage(f"Pull failed: {error}")
            return self.error
        if source == "live" and not any(p.function for f in board.footprints.values() for p in f.pads):
            self._pin_names_from_file(board)            # KiCad 9's API has no pin names: the file has them
        self.error, self.kicad_board, self.source = "", board, source
        self._apply_local_swaps()
        self.source_label.setText(f"  {source}: {self.pcb}")
        self._title()
        self.refresh(fit=fit)
        self.statusBar().showMessage(f"pulled ({source}): {len(board.footprints)} footprints, "
                                     f"{len(board.tracks)} tracks, {len(board.vias)} vias", 5000)
        return ""

    # ---- sandbox ----
    def add_to_sandbox(self, refs, folder=""):
        if self.session.add(refs):
            self._changed(fit=len(self.session.sandbox) == len(refs))

    def remove_from_sandbox(self, refs):
        self.session.remove(refs)
        self._changed()

    def set_visible(self, ref, visible):
        self.session.set_visible(ref, visible)
        self._changed()

    def add_nets(self, names, folder=""):
        if self.session.net_folder.add(names, folder):
            self._changed()

    def move_nets(self, names, folder):
        self.session.net_folder.move(names, folder)
        self._changed()

    def ask_text(self, title, label, text=""):
        """A one-line text dialog (checks replace this); None when cancelled."""
        value, ok = QInputDialog.getText(self, title, label, text=text)
        return value if ok else None

    def new_folder(self, names=()):
        """A new subfolder in the Nets sandbox; `names` (in the sandbox) move into it."""
        name = self.ask_text("New folder", "Folder name:")
        if name is None:
            return
        err = self.session.add_net_folder(name)
        if err:
            self.statusBar().showMessage(f"no folder: {err}")
            return
        if names:
            self.session.net_folder.move(names, name.strip())
        self._changed()

    def rename_folder(self, old):
        name = self.ask_text("Rename folder", "Folder name:", old)
        if name is None or name.strip() == old:
            return
        err = self.session.rename_net_folder(old, name)
        if err:
            self.statusBar().showMessage(f"not renamed: {err}")
            return
        folded = self.netpick.folded()
        if "folder:" + old in folded:
            self.netpick.set_folded([k for k in folded if k != "folder:" + old] + ["folder:" + name.strip()])
        self._changed()

    def delete_folder(self, name):
        self.session.delete_net_folder(name)
        self._changed()

    def set_folder_visible(self, name, visible):
        self.session.set_folder_visible(name, visible)
        self._changed()

    def remove_nets(self, names):
        self.session.net_folder.remove(names)
        self._changed()

    def set_net_visible(self, name, visible):
        self.session.net_folder.set_visible(name, visible)
        self._changed()

    # ---- selection and paths ----
    def select_net(self, net):
        """One net (a click in the view); "" clears."""
        self.select_nets([net] if net else [], from_tree=False)

    def _view_selection(self):
        """The view changed the selection (a click): the Nets list and Properties follow."""
        self.netpick.select_keys(self.view.selected)
        self._net_status(sorted(self.view.selected))
        self.update_props()

    def select_nets(self, nets, from_tree=True):
        self.view.select_nets(nets)
        if not from_tree:
            self.netpick.select_keys(nets)
        self._net_status([n for n in nets if n])
        self.update_props()

    def _net_status(self, nets):
        if len(nets) == 1:
            net = nets[0]
            n = sum(len(l.mid) for l in self.lines if l.net == net)
            self.statusBar().showMessage(f"{net}   [{self.board.netclass_of(net) if self.board else ''}]   "
                                         f"points: {n}   (double click on a line: a point; on a point: remove)")
        elif nets:
            self.statusBar().showMessage(f"{len(nets)} nets selected")

    def change_path(self, a, b, points, layers=None, widths=None, vias=None, tunes=None, corners=None):
        """A line's points edited in the view (one undo step)."""
        self.change_paths([(a, b, points, layers, widths, vias, tunes, corners)])

    def change_paths(self, edits, pair_tunes=None):
        """Several lines' points / segment layers / width classes at once: one undo step.
        edits: [(a, b, points, layers[, widths[, vias[, tunes[, corners]]]])]; without widths / vias / tunes /
        corners (or None) a line keeps them while its number of points stays, else they go."""
        self.undo_stack.append(self._snap())
        self.redo_stack.clear()
        had = dict(self.session.branches)
        if pair_tunes is not None:                  # each link with all its values (as read from the file)
            self.session.pair_tunes = {k: link_norm(v) for k, v in pair_tunes.items()}
        for e in edits:
            a, b, points, layers = e[:4]
            widths = e[4] if len(e) > 4 else None
            vias = e[5] if len(e) > 5 else None
            tunes = e[6] if len(e) > 6 else None
            corners = e[7] if len(e) > 7 else None
            if tunes is None:
                old = self.session.path_tunes(a, b)
                tunes = old if len(old) == len(points) + 1 else []
            if widths is None:
                old = self.session.path_widths(a, b)
                widths = old if len(old) == len(points) + 1 else []
            if vias is None:
                old = self.session.path_vias(a, b)
                vias = old if len(old) == len(points) + 2 else []
            if corners is None:
                old = self.session.path_corners(a, b)
                corners = old if len(old) == len(points) + 2 else []
            self.session.set_path(a, b, points, layers, widths, vias, tunes, corners)
        lost = sorted(set(had) - set(self.session.branches))
        self._paths_changed()
        if lost:
            self.statusBar().showMessage(f"branch dropped (its J left the trunk): {', '.join(lost)}")

    # ---- properties ----
    def _layer_color(self, name):
        for l in self.session.layers:
            if l.ref == name and l.virtual and l.color:
                return tuple(l.color)
        return BOARD_LAYER_COLORS.get(name, (170, 170, 170))

    def layer_colors(self):
        names = {l.ref for l in self.session.layers} | {L.name for L in (self.board.layers if self.board else [])}
        return {n: self._layer_color(n) for n in names}

    def _selected_objects(self):
        """[(kind, line, index)] of the view's objects, in a stable order."""
        v = self.view
        out = []
        for kind, key, i in sorted(v.objects):
            k = v.index.get(key)
            if k is not None:
                out.append((kind, v.lines[k], i))
        return out

    def update_props(self):
        if self.view.picked_pad:
            return self._pad_props(self.view.picked_pad)
        objs = self._selected_objects()
        kinds = {o[0] for o in objs}
        if not objs:
            nets = sorted(self.view.selected)
            if not nets:
                self.props.show_fields("Nothing selected")
                return
            lines = [l for l in self.lines if l.net in self.view.selected]
            st = {n: self.net_stats(n) for n in nets}
            route = [Field("length", "Length, mm", "float", [round(st[n][0], 2) for n in nets], editable=False),
                     Field("by_layer", "By layer", values=[self.stats_text(st[n]) for n in nets]),
                     Field("vias", "Vias", values=[st[n][2] for n in nets])]
            if len(nets) > 1:
                route.append(Field("by_net", "By net", values=["\n".join(
                    f"{n.rsplit('/', 1)[-1]}: {st[n][0]:.2f} mm, {st[n][2]} via{'s' if st[n][2] != 1 else ''}"
                    f"  ({self.stats_text(st[n], share=True)})" for n in nets)]))
            self.props.show_fields(
                f"{len(nets)} net{'s' if len(nets) > 1 else ''}",
                [Field("net", "Net", values=nets),
                 Field("ends", "From / to", values=["\n".join(self.line_ends(l) for l in lines)] if len(nets) == 1
                       else [MIXED_NETS]),
                 Field("class", "Class", values=[self.board.netclass_of(n) if self.board else "" for n in nets]),
                 self._width_field(nets),
                 Field("points", "Points", values=[sum(len(l.mid) for l in lines)] if len(nets) > 1 else
                       [sum(len(l.mid) for l in lines)])] + route)
            return
        if len(kinds) > 1:
            n_pt = sum(1 for o in objs if o[0] == "pt")
            n_sg = len(objs) - n_pt
            self.props.show_fields(f"{n_pt} point{'s' if n_pt > 1 else ''}, {n_sg} segment{'s' if n_sg > 1 else ''}: "
                                   "different kinds, no common properties")
            return
        if kinds == {"seg"}:
            layers = [l.seg_layers()[i] for _, l, i in objs]
            total, added, unfit = 0.0, 0.0, 0
            for _, l, i in objs:
                L, real, sh = self.seg_length(l, i)
                unfit += 1 if sh and sh.status == "does not fit" else 0
                total, added = total + real, added + real - L
            # one segment: its length; several: their sum; in brackets what the meanders add to the straight
            lengths = [f"{total:.3f}  (+{added:.3f} mm)" + (f", {unfit} meander{'s' if unfit > 1 else ''} "
                                                            "do not fit" if unfit > 1 else ", meander does not fit"
                                                            if unfit else "")]
            self.props.show_fields(
                f"{len(objs)} segment{'s' if len(objs) > 1 else ''}",
                [Field("net", "Net", values=[l.net for _, l, _ in objs]),
                 Field("ends", "From / to", values=[self.line_ends(l) for _, l, _ in objs]),
                 Field("layer", "Layer", "choice", layers, self.layer_choices(layers)),
                 Field("seg_width", "Width", "choice", [l.seg_widths()[i] for _, l, i in objs],
                       self.seg_width_choices()),
                 Field("width_mm", "Width, mm", "float",
                       [round(self.view.seg_width(l.net, l.seg_widths()[i]), 4) for _, l, i in objs], editable=False),
                 self._width_field([l.net for _, l, _ in objs]),
                 Field("length", "Length, mm" if len(objs) == 1 else "Length (sum), mm", values=lengths)] + self._tune_fields(objs) + self._net_route_fields(objs))
            return
        kinds_pt, xs, ys, around, free = [], [], [], [], True
        for _, l, i in objs:
            x, y = l.points()[i]
            xs.append(round(x, 4)); ys.append(round(y, 4))
            kinds_pt.append(l.point_kinds()[i])
            L = l.seg_layers()
            if i == 0 or i == len(l.mid) + 1:
                free = False
                pad = l.a if i == 0 else l.b
                pl = l.a_layers if i == 0 else l.b_layers
                around.append(f"pad {pad} ({', '.join(pl) or '-'}) | {(L[0] if i == 0 else L[-1]) or '(none)'}")
            else:
                around.append(f"{L[i - 1] or '(none)'} | {L[i] or '(none)'}")
        self.props.show_fields(
            f"{len(objs)} point{'s' if len(objs) > 1 else ''}",
            [Field("net", "Net", values=[l.net for _, l, _ in objs]),
             Field("ends", "From / to", values=[self.line_ends(l) for _, l, _ in objs]),
             Field("kind", "Kind", values=kinds_pt),
             Field("x", "X, mm", "float", xs, editable=free),
             Field("y", "Y, mm", "float", ys, editable=free),
             Field("layers", "Layers", values=around),
             Field("via", "Via", "choice", [l.pt_vias()[i] for _, l, i in objs], self.via_choices()),
             Field("via_now", "Via here", values=["yes" if l.point_kinds()[i].endswith("via")
                                                  else "no (no layer change; the class is kept)"
                                                  for _, l, i in objs]),
             Field("corner", "Corner radius, mm", "float", [l.pt_corners()[i] for _, l, i in objs], editable=free,
                   step=0.01, lo=0.0, hi=CORNER_RADIUS_MAX),
             Field("corner_now", "Corner", values=[self.corner_text(l, i) for _, l, i in objs])] +
            self._net_route_fields(objs))

    def layer_choices(self, current=()):
        """[(value, text)] for a segment's layer: (none), the Work layers, and any current one not among them."""
        names = [l.ref for l in self.session.layers]
        names += [x for x in dict.fromkeys(current) if x and x not in names]
        virtual = {l.ref for l in self.session.layers if l.virtual}
        return [("", "(none)")] + [(n, f"{n}   (virtual)" if n in virtual else n) for n in names]

    def segment_menu(self, key, s):
        """The right-click menu of one segment: its layer to choose (the current one checked).
        Several segments get their layer in Properties. On a picked pair: the swap, then pair / meander."""
        k = self.view.index.get(key)
        menu = QMenu(self)
        if k is None:
            return menu
        pair = self.view.pair()
        group = self.view.segments_picked()
        if group and ("seg", key, s) in group and not pair:    # several segments of one net
            l = self.view.lines[k]
            v = self.view
            cur = {v.lines[v.index[o[1]]].seg_layers()[o[2]] for o in group}
            gnets = {v.lines[v.index[o[1]]].net for o in group}
            what = f"{l.net}: {len(group)} segments" if len(gnets) == 1 else f"{len(group)} segments of {len(gnets)} nets"
            menu.addAction(what + ("  (layers: mixed)" if len(cur) > 1 else "")).setEnabled(False)
            menu.addSection("Layer (all of them)")
            for value, text in self.layer_choices(sorted(cur)):
                act = menu.addAction(text)
                act.setCheckable(True); act.setChecked(cur == {value})
                if value:
                    act.setIcon(swatch_icon(self._layer_color(value)))
                act.triggered.connect(lambda _=False, value=value: self.edit_property("layer", value))
            self._seg_width_menu(menu, [v.lines[v.index[o[1]]].seg_widths()[o[2]] for o in group],
                                 "Width (all of them)")
            self._tune_menu(menu, [(o[0], v.lines[v.index[o[1]]], o[2]) for o in group])
            if len(gnets) == 1:
                menu.addSeparator()
                self._clear_actions(menu, l.net)
            return menu
        if ("seg", key, s) in pair:
            v = self.view
            by_net = {}
            for o in pair:
                by_net.setdefault(v.lines[v.index[o[1]]].net, []).append(o)
            n1, n2 = list(by_net)
            menu.addAction(f"{n1} \u2194 {n2}").setEnabled(False)
            choices = self.swap_choices(pair)
            if isinstance(choices, str):
                menu.addAction(f"no swap: {choices}").setEnabled(False)
            else:
                menu.addSection("Schematic swap (local)")
                for text, p, q in choices:
                    menu.addAction(text, lambda p=p, q=q: self.do_swap(p, q))
                    r = menu.addAction(text + " and reset", lambda p=p, q=q: self.do_swap(p, q, reset=True))
                    r.setToolTip("the swap, then both nets straight: no points, no layers")
            self._tune_menu(menu, [(o[0], v.lines[v.index[o[1]]], o[2]) for o in pair])   # pair, meander
            return menu
        l = self.view.lines[k]
        cur = l.seg_layers()[s]
        head = menu.addAction(f"{l.net}  segment {s + 1}/{len(l.mid) + 1}")
        head.setEnabled(False)
        if l.branch:
            menu.addAction(f"branch of {l.branch[0]}: unbranch", lambda: self.unbranch(l.key)).setToolTip(
                "the line keeps its route as it is, and is edited on its own again (its part along the trunk too)")
        menu.addSection("Layer")                    # the layers right here: one click
        for value, text in self.layer_choices([cur]):
            a = menu.addAction(text)
            a.setCheckable(True); a.setChecked(value == cur)
            if value:
                a.setIcon(swatch_icon(self._layer_color(value)))
            a.triggered.connect(lambda _=False, value=value: self.set_segment_layer(key, s, value))
        self.view.set_selection([l.net], [("seg", key, s)])     # the width below goes to this segment
        self._seg_width_menu(menu, [l.seg_widths()[s]], "Width")
        self._tune_menu(menu, [("seg", l, s)])
        menu.addSeparator()
        self._clear_actions(menu, l.net)
        return menu

    def point_menu(self, key, i):
        """The right-click menu of a point (or of the picked points it is one of): its via class."""
        menu = QMenu(self)
        v = self.view
        pts = [o for o in v.objects if o[0] == "pt"] or [("pt", key, i)]
        objs = [(v.lines[v.index[o[1]]], o[2]) for o in pts if o[1] in v.index]
        if not objs:
            return menu
        if len(objs) == 1:
            l, j = objs[0]
            kind = l.point_kinds()[j]
            head = f"{l.net}  point {j}/{len(l.mid) + 1}  ({kind})" if 0 < j <= len(l.mid) else \
                f"{l.net}  end {l.a if j == 0 else l.b}  ({kind})"
        else:
            nets = {l.net for l, _ in objs}
            head = f"{len(objs)} points" + (f" of {next(iter(nets))}" if len(nets) == 1 else f" of {len(nets)} nets")
        menu.addAction(head).setEnabled(False)
        cur = {l.pt_vias()[j] for l, j in objs}
        vias_now = sum(1 for l, j in objs if l.point_kinds()[j].endswith("via"))
        menu.addSection("Via" + ("" if vias_now == len(objs) else
                                 f"  (a via now: {vias_now} of {len(objs)}; kept for a layer change)"))
        for value, text in self.via_choices():
            a = menu.addAction(text)
            a.setCheckable(True); a.setChecked(cur == {value})
            a.triggered.connect(lambda _=False, value=value: self.edit_property("via", value))
        menu.addSeparator()
        menu.addAction("Edit via classes...", lambda: self.top_tabs.setCurrentWidget(self.defines))
        inner = [(l, j) for l, j in objs if 0 < j <= len(l.mid)]
        if inner:
            menu.addSection("Corner")
            rounded = sum(1 for l, j in inner if l.pt_corners()[j])
            r = self.session.corner_radius
            a = menu.addAction(f"Round (r {r:g} mm, Project)" if rounded < len(inner) else "Rounded",
                               lambda: self.edit_property("corner", "on"))
            a.setCheckable(True); a.setChecked(rounded == len(inner))
            if rounded == len(inner):
                a.setEnabled(False)
            a.setToolTip("an arc tangent to both pieces; the radius is then edited in Properties")
            sq = menu.addAction("Square", lambda: self.edit_property("corner", "off"))
            sq.setCheckable(True); sq.setChecked(rounded == 0); sq.setEnabled(rounded > 0)
        if len(objs) == 1 and 0 < objs[0][1] <= len(objs[0][0].mid):
            self._branch_menu(menu, *objs[0])
        return menu

    # ---- branches (J): see model/session.py ----
    def _branch_menu(self, menu, l, j):
        """On a point of line l: the branches leaving it there, the lines that may branch off here."""
        js = [k for i, k in l.junctions if i == j]
        others = [x for x in self.lines if x.net == l.net and x.key != l.key and set(x.key.split("|")) &
                  set(l.key.split("|")) and x.key not in js]
        if not js and not others:
            return
        menu.addSection("Branch (J)")
        for k in js:
            menu.addAction(f"J of {k}: unbranch", lambda k=k: self.unbranch(k)).setToolTip(
                "the branch line keeps its route as it is, and is edited on its own again")
        at = l.points()[j]
        for x in others:
            pad = (set(x.key.split("|")) & set(l.key.split("|"))).pop()
            far = x.b if x.a == pad else x.a
            menu.addAction(f"Branch {far} from here (J)", lambda x=x, at=at: self.do_branch(x.key, l.key, at))\
                .setToolTip(f"{x.key} leaves this line here: its part from {pad} to here is this line's")

    def do_branch(self, key, trunk, at):
        """Line `key` a branch of `trunk` at J = at (one undo step)."""
        snap = self._snap()
        err = self.session.branch(key, trunk, at)
        if err:
            self.statusBar().showMessage(f"no branch: {err}")
            return err
        self.undo_stack.append(snap)
        self.redo_stack.clear()
        self._paths_changed()
        self.statusBar().showMessage(f"{key} branches off {trunk} at J ({at[0]:.3f}, {at[1]:.3f})")
        return ""

    def unbranch(self, key):
        if key not in self.session.branches:
            return
        self.undo_stack.append(self._snap())
        self.redo_stack.clear()
        self.session.unbranch(key)
        self._paths_changed()
        self.statusBar().showMessage(f"{key}: a plain line again")

    def branch_overlaps(self):
        """Every line that runs from a pad along another line of its net (the same points, at least one)
        becomes a branch of it, J where they part; the longer of the two is the trunk. One undo step.
        Returns [(branch, trunk, J)]."""
        found = overlap_branches(self.lines, self.session)
        if not found:
            self.statusBar().showMessage("no overlapping lines to branch")
            return []
        snap = self._snap()
        done = [(k, t, at) for k, t, at in found if not self.session.branch(k, t, at)]
        if done:
            self.undo_stack.append(snap)
            self.redo_stack.clear()
            self._paths_changed()
        self.statusBar().showMessage(f"{len(done)} branch{'es' if len(done) != 1 else ''} made")
        return done

    def _pairable(self, objs):
        """The two picked segments can carry one pair meander: one of each net of a diff pair."""
        segs = [(l, i) for k, l, i in objs if k == "seg"]
        if len(segs) != 2 or len(objs) != 2:
            return False
        nets = frozenset(l.net for l, _ in segs)
        return len(nets) == 2 and any(frozenset((p, n)) == nets for p, n, _ in self._dp_list())

    def _tune_fields(self, objs):
        """Paired (yes / no), Meander (none / on: its own, or its pair's on both); amplitude, spacing,
        corner, bias and suppressed when all of them have a meander; a pair's other half, status, skew."""
        tunes = [l.seg_tunes()[i] for _, l, i in objs]
        links = [isinstance(t, str) for t in tunes]
        out = []
        if any(links) or self._pairable(objs):
            out.append(Field("paired", "Paired", "choice", ["on" if k else "" for k in links],
                             [("", "no"), ("on", "yes: aligned, the two move together")]))
        ps = [params(t, self.session.pair_tunes) for t in tunes]
        out.append(Field("tune", "Meander", "choice", ["on" if has_meander(p) else "" for p in ps],
                         [("", "(none)"), ("on", "meander (paired: one on both)")]))
        if ps and all(has_meander(p) for p in ps):
            out += [Field("tune_amp", "Amplitude, mm", "float", [p[0] for p in ps],
                          step=0.05, lo=TRACK_WIDTH_MIN, hi=50.0),
                    Field("tune_spacing", "Spacing, mm", "float", [p[1] for p in ps],
                          step=0.05, lo=TRACK_WIDTH_MIN, hi=50.0),
                    Field("tune_corner", "Corner, %", "float", [p[2] for p in ps],
                          fmt="{:.0f}", step=10, lo=0.0, hi=100.0, decimals=0),
                    Field("tune_bias", "Bias, %", "float", [p[5] for p in ps],
                          fmt="{:.0f}", step=10, lo=-100.0, hi=100.0, decimals=0),
                    Field("tune_orient", "Orientation", "choice", ["orthogonal" if p[6] else "" for p in ps],
                          [("", "along the segment"), ("orthogonal", "orthogonal (horizontal / vertical)")]),
                    Field("tune_off", "Suppress", "choice", ["off" if p[3] else "" for p in ps],
                          [("", "no (meander shown)"), ("off", "yes (straight, kept)")])]
        shapes = [self.shapes.get((l.key, i)) for _, l, i in objs]
        if any(sh and sh.kind == "pair" for sh in shapes):
            info = []
            for (_, l, i), sh in zip(objs, shapes):
                if sh and sh.kind == "pair" and sh.partner:
                    k = self.view.index.get(sh.partner[0])
                    other = self.view.lines[k].net if k is not None else sh.partner[0]
                    info.append(f"{sh.link}: with {other} seg {sh.partner[1] + 1}" +
                                (f", skew {sh.skew:+.3f} mm" if not sh.status else ""))
            out.append(Field("tune_pair", "Pair", values=["; ".join(dict.fromkeys(info)) or "-"]))
        boxes = [sh.box for sh in shapes if sh and sh.box]
        if boxes:                                   # the room it takes (a pair's halves: one area)
            u = list({id(b): b for b in boxes}.values())
            out.append(Field("tune_box", "Meander area", values=["; ".join(dict.fromkeys(
                f"{b['along']:.2f} x {b['across']:.2f} mm" for b in u))]))
            out.append(Field("tune_bounds", "Area bounds", values=["; ".join(dict.fromkeys(
                "x {:.2f}..{:.2f}, y {:.2f}..{:.2f}".format(b["bounds"][0], b["bounds"][2], b["bounds"][1],
                                                          b["bounds"][3]) for b in u))]))
        st = [sh.status for sh in shapes if sh and sh.status not in ("", "off")]
        if st:
            out.append(Field("tune_status", "Meander status", values=st))
        return out

    def _tune_menu(self, menu, objs):
        """Pair and meander actions for the picked segments (right click)."""
        tunes = [l.seg_tunes()[i] for _, l, i in objs]
        links = [t for t in tunes if isinstance(t, str)]
        a, sp, cr = self.session.tune_default
        menu.addSection("Pair / length tuning")
        if self._pairable(objs) and not (len(links) == 2 and links[0] == links[1]):
            menu.addAction("Pair (aligned, the two move together)", lambda: self.edit_property("paired", "on"))
        if links:
            menu.addAction("Unpair (its meander goes)", lambda: self.edit_property("paired", ""))
        ps = [params(t, self.session.pair_tunes) for t in tunes]
        add = menu.addAction(f"Add meander  (amplitude {a:.2f}, spacing {sp:.2f} mm, corner {cr:.0f} %)",
                             lambda: self.edit_property("tune", "on"))
        add.setEnabled(not all(has_meander(p) for p in ps))
        if any(has_meander(p) for p in ps):
            off = all(p and p[3] for p in ps if has_meander(p))
            menu.addAction("Show meander" if off else "Suppress meander (straight, kept)",
                           lambda: self.edit_property("tune_off", "" if off else "off"))
        rm = menu.addAction("Remove meander", lambda: self.edit_property("tune", ""))
        rm.setEnabled(any(has_meander(p) for p in ps))

    def _seg_width_menu(self, menu, current, title):
        """A 'Width' submenu for the picked segments: (net) or a width class; checked when all share it."""
        sub = menu.addMenu(title)
        cur = set(current)
        for value, text in self.seg_width_choices():
            a = sub.addAction(text)
            a.setCheckable(True); a.setChecked(cur == {value})
            a.triggered.connect(lambda _=False, value=value: self.edit_property("seg_width", value))
        sub.addSeparator()
        sub.addAction("Edit width classes...", lambda: self.top_tabs.setCurrentWidget(self.defines))

    def seg_width_choices(self):
        """[(value, text)] for a segment's width: "" = its net's class, then every width class."""
        ses = self.session
        return [("", "(net)   the net's width class")] + \
               [(n, f"{n}   {ses.class_width(n):.3f} mm") for n in ses.width_class_names()]

    def _clear_actions(self, menu, net):
        """Clear layers of the net (points stay) and Clear net (all of it); off when there is nothing."""
        mine = [x for x in self.lines if x.net == net]
        lay = menu.addAction(f"Clear layers of {net}", lambda: self.clear_net_layers(net))
        lay.setEnabled(any(any(x.seg_layers()) for x in mine))
        lay.setToolTip("every segment of the net without a layer; the points stay")
        clear = menu.addAction(f"Clear net {net}", lambda: self.clear_net(net))
        clear.setEnabled(any(x.mid or any(x.seg_layers()) or any(x.seg_widths()) or any(x.pt_vias())
                             or any(x.seg_tunes()) or any(x.pt_corners()) for x in mine))
        clear.setToolTip("all its lines straight again: no points, no layers, no segment widths (as KiCad gives them)")

    def clear_net_layers(self, net):
        """Every segment of `net` without a layer; the points stay (one undo step)."""
        edits = [(x.a, x.b, list(x.mid), []) for x in self.lines if x.net == net and any(x.seg_layers())]
        if edits:
            self.change_paths(edits)
            self.statusBar().showMessage(f"{net}: layers cleared on {len(edits)} line{'s' if len(edits) > 1 else ''}")

    def clear_net(self, net):
        """Every line of `net` back to KiCad's straight connection: no points, no layers (one undo step)."""
        edits = [(x.a, x.b, [], [], [], [], [], []) for x in self.lines
                 if x.net == net and (x.mid or any(x.seg_layers()) or any(x.seg_widths()) or any(x.pt_vias())
                                      or any(x.seg_tunes()) or any(x.pt_corners()))]
        links = {t for x in self.lines if x.net == net for t in x.seg_tunes() if isinstance(t, str)}
        table = {k: v for k, v in self.session.pair_tunes.items() if k not in links}
        for x in self.lines:                # the other halves of its pair meanders lose them
            if x.net != net and any(t in links for t in x.seg_tunes() if isinstance(t, str)):
                edits.append((x.a, x.b, list(x.mid), x.seg_layers(), x.seg_widths(), x.pt_vias(),
                              [None if isinstance(t, str) and t in links else t for t in x.seg_tunes()],
                              x.pt_corners()))
        if edits:
            self.change_paths(edits, pair_tunes=table)        # picked objects that no longer exist drop out of the selection
            self.statusBar().showMessage(f"{net}: {len(edits)} line{'s' if len(edits) > 1 else ''} straight again")

    def via_menu(self, key):
        """A KiCad via's menu: suppress it (grey, see-through) or bring it back."""
        menu = QMenu(self)
        v = self.view.via_items[key][0] if key in self.view.via_items else None
        if v is None:
            return menu
        off = key in self.session.suppressed_vias
        menu.addAction(f"Via {v.net or '(no net)'}  at {v.x:.3f}, {v.y:.3f}" + ("  (suppressed)" if off else ""))\
            .setEnabled(False)
        menu.addSeparator()
        if off:
            menu.addAction("Unsuppress via", lambda: self.suppress_vias([key], False))
        else:
            menu.addAction("Suppress via", lambda: self.suppress_vias([key], True))
        n = len(self.session.suppressed_vias)
        if n:
            menu.addAction(f"Unsuppress all vias ({n})", lambda: self.suppress_vias(list(self.session.suppressed_vias), False))
        return menu

    def suppress_vias(self, keys, on):
        """Suppress (or bring back) KiCad vias: only here, KiCad keeps them; saved in the session."""
        for key in keys:
            if on:
                v = self.view.via_items.get(key, (None,))[0]
                self.session.suppressed_vias[key] = v.net if v is not None else ""
            else:
                self.session.suppressed_vias.pop(key, None)
        err = self.session.save()
        if err:
            self.statusBar().showMessage(f"session not saved: {err}")
        self.view.set_suppressed_vias(self.session.suppressed_vias)
        n = len(self.session.suppressed_vias)
        self.statusBar().showMessage(f"{'suppressed' if on else 'unsuppressed'} {len(keys)} via"
                                     f"{'s' if len(keys) != 1 else ''}; {n} suppressed in all")

    def pad_menu(self, pid):
        """A KiCad pad's menu: its net into the Nets sandbox (root or a subfolder), moved, or taken out."""
        menu = QMenu(self)
        ref, num = pid.split(".", 1)
        fp = self.board.footprints.get(ref) if self.board else None
        p = next((x for x in fp.pads if x.number == num), None) if fp else None
        net = p.net if p is not None else ""
        menu.addAction(f"{pid}  {net or '(no net)'}").setEnabled(False)
        if not net or net.startswith("unconnected-"):
            return menu
        where = next((n.folder for n in self.session.nets if n.ref == net), None)    # None: not in the sandbox
        folders = self.session.folder_names()
        menu.addSeparator()
        if where is None:
            menu.addAction(f"Add {net} to Sandbox", lambda: self.add_nets([net]))
            sub = menu.addMenu("Add to folder")
            for f in folders:
                sub.addAction(f, lambda f=f: self.add_nets([net], f))
            if folders:
                sub.addSeparator()
            sub.addAction("New folder\u2026", lambda: self._new_folder_with(net))
        else:
            menu.addAction(f"{net}: in Sandbox" + (f" / {where}" if where else "")).setEnabled(False)
            sub = menu.addMenu("Move to")
            sub.addAction("Sandbox (root)", lambda: self.move_nets([net], "")).setEnabled(bool(where))
            for f in folders:
                sub.addAction(f, lambda f=f: self.move_nets([net], f)).setEnabled(f != where)
            sub.addSeparator()
            sub.addAction("New folder\u2026", lambda: self.new_folder([net]))
            menu.addAction("Remove from Sandbox", lambda: self.remove_nets([net]))
        return menu

    def _new_folder_with(self, net):
        """A new subfolder, and `net` (not in the sandbox yet) added into it."""
        name = self.ask_text("New folder", "Folder name:")
        if name is None:
            return
        err = self.session.add_net_folder(name)
        if err:
            self.statusBar().showMessage(f"no folder: {err}")
            return
        self.session.net_folder.add([net], name.strip())
        self._changed()

    def show_segment_menu(self, key, s, gpos):
        self.segment_menu(key, s).exec(gpos)

    def set_segment_layer(self, key, s, value):
        """One segment's layer (one undo step); the same as Properties' Layer for it."""
        k = self.view.index.get(key)
        if k is None:
            return
        l = self.view.lines[k]
        layers = l.seg_layers()
        if layers[s] == (value or ""):
            return
        layers[s] = value or ""
        self.change_paths([(l.a, l.b, list(l.mid), layers)])

    def net_stats(self, net):
        """(length, {layer: length}, vias) of the net's drawn lines; "" = no layer. A via: a point where
        the layer changes, or an end whose segment's layer the pad lacks."""
        total, by, vias = 0.0, {}, 0
        for l in self.lines:
            if l.net != net:
                continue
            for i, lay in enumerate(l.seg_layers()):
                d = self.seg_length(l, i)[1]
                total += d
                by[lay] = by.get(lay, 0.0) + d
            vias += sum(1 for k in l.point_kinds() if k.endswith("via"))
        return total, by, vias

    def stats_text(self, st, share=False):
        """ "F.Cu 12.30 · B.Cu 4.10 · (none) 1.00" (or in % with share), the longest first."""
        total, by, _ = st
        if not by:
            return "-"
        items = sorted(by.items(), key=lambda kv: -kv[1])
        if share:
            return " · ".join(f"{k or '(none)'} {100 * v / total:.0f}%" for k, v in items if total)
        return " · ".join(f"{k or '(none)'} {v:.2f}" for k, v in items)

    def _width_field(self, nets):
        ses = self.session
        return Field("width_class", "Width class", "choice", [ses.width_class_of(n) for n in nets],
                     [(n, f"{n}   {ses.class_width(n):.3f} mm") for n in ses.width_class_names()])

    def _net_route_fields(self, objs):
        """Length by layer and vias of the nets the picked objects are on (mixed when they differ)."""
        st = {}
        for _, l, _ in objs:
            if l.net not in st:
                st[l.net] = self.net_stats(l.net)
        nets = [l.net for _, l, _ in objs]
        return [Field("net_length", "Net length, mm", "float", [round(st[n][0], 2) for n in nets], editable=False),
                Field("net_by_layer", "Net by layer", values=[self.stats_text(st[n]) for n in nets]),
                Field("net_vias", "Net vias", values=[st[n][2] for n in nets])]

    def _pad_props(self, pid):
        """A KiCad pad picked: its pin and its net (the local swaps applied; KiCad's too when it differs)."""
        ref, num = pid.split(".", 1)
        fp = self.board.footprints.get(ref) if self.board else None
        p = next((x for x in fp.pads if x.number == num), None) if fp else None
        if p is None:
            self.props.show_fields(f"Pad {pid}: not on the board")
            return
        kfp = self.kicad_board.footprints.get(ref) if self.kicad_board else None
        kicad_net = next((x.net for x in kfp.pads if x.number == num), p.net) if kfp else p.net
        fields = [Field("pad", "Pad", values=[pid]),
                  Field("pin", "Pin name", values=[p.function or "-"]),
                  Field("net", "Net", values=[p.net or "(none)"])]
        if kicad_net != p.net:
            fields.append(Field("kicad_net", "KiCad net", values=[f"{kicad_net}  (a local swap changed it)"]))
        cl, src = self.board.pad_clearance(p)
        fields += [Field("class", "Class", values=[self.board.netclass_of(p.net) if p.net else "-"]),
                   Field("clearance", "Clearance, mm", values=[f"{cl:.3f}  ({'its class' if src == 'class' else src})"]),
                   Field("part", "Part", values=[f"{ref}  {fp.value}".strip()]),
                   Field("layers", "Layers", values=[", ".join(p.layers) or "-"]),
                   Field("size", "Size, mm", values=[f"{p.sx:.3f} x {p.sy:.3f}  ({p.shape})"]),
                   Field("at", "X, Y, mm", values=[f"{p.x:.3f}, {p.y:.3f}"])]
        self.props.show_fields(f"Pad {pid}", fields)

    def edit_property(self, name, value):
        """A Properties field changed: the value goes to every selected object (one undo step)."""
        objs = self._selected_objects()
        if name == "width_class":                   # a net property: the nets of what is picked
            nets = list(dict.fromkeys([l.net for _, l, _ in objs])) if objs else sorted(self.view.selected)
            if nets and value:
                self.set_nets_width_class(nets, value)
            return
        if name in ("tune", "paired") or name in TUNE_KEYS:
            return self.edit_tunes([(l, i) for k, l, i in objs if k == "seg"], name, value)
        work = {}                                   # line key -> [line, mid, layers, widths, vias, tunes, corners]
        for kind, l, i in objs:
            w = work.setdefault(l.key, [l, list(l.mid), l.seg_layers(), l.seg_widths(), l.pt_vias(), l.seg_tunes(),
                                        l.pt_corners()])
            if kind == "pt" and name == "via":
                w[4][i] = value or ""
            if kind == "pt" and name == "corner" and 1 <= i <= len(l.mid):
                w[6][i] = self.session.corner_radius if value == "on" else corner_norm(value) if value != "off" else 0.0
            if kind == "seg" and name == "layer":
                w[2][i] = value or ""
            elif kind == "seg" and name == "seg_width":
                w[3][i] = value or ""
            elif kind == "pt" and name in ("x", "y") and 1 <= i <= len(l.mid):
                x, y = w[1][i - 1]
                w[1][i - 1] = (float(value), y) if name == "x" else (x, float(value))
        edits = [(l.a, l.b, mid, lay, wid, vs, tn, cr) for l, mid, lay, wid, vs, tn, cr in work.values()
                 if mid != list(l.mid) or lay != l.seg_layers() or wid != l.seg_widths() or vs != l.pt_vias()
                 or tn != l.seg_tunes() or cr != l.pt_corners()]
        if edits:
            self.change_paths(edits)

    # ---- rounded corners (model/corners.py) ----
    def corner_text(self, l, i):
        """Point i of line l's corner in words, for Properties."""
        r = l.pt_corners()[i]
        if not r:
            return "square"
        f = self.view.corner_info.get((l.key, i)) or {}
        if not f.get("arc"):
            return f"r {r:g} mm, not drawn: {f.get('status') or corner_reason(l, i) or 'derived (the trunk)'}"
        if f.get("status"):
            return f"r {f['applied']:.3f} mm of {r:g} ({f['status']})"
        return f"rounded, r {r:g} mm"

    def round_meander_joints(self):
        """Every point where a single meander meets the next segment (no via, no pair, not rounded yet)
        gets the Project's corner radius: the picked nets', else all lines' (one undo step)."""
        nets = set(self.view.selected)
        edits, n = [], 0
        for l in self.lines:
            if nets and l.net not in nets:
                continue
            tunes, cr = l.seg_tunes(), l.pt_corners()
            for i in range(1, len(l.mid) + 1):
                tuned = [t for t in (tunes[i - 1], tunes[i]) if t and not isinstance(t, str)]
                if tuned and not cr[i] and not corner_reason(l, i) and i not in l.derived_points():
                    cr[i] = self.session.corner_radius
                    n += 1
            if cr != l.pt_corners():
                edits.append((l.a, l.b, list(l.mid), l.seg_layers(), l.seg_widths(), l.pt_vias(), l.seg_tunes(), cr))
        if edits:
            self.change_paths(edits)
        where = "the picked nets" if nets else "all lines"
        self.statusBar().showMessage(f"meander joints rounded: {n} on {len(edits)} lines ({where}), "
                                     f"r {self.session.corner_radius} mm" if n else f"no meander joint to round ({where})")

    def edit_tunes(self, segs, name, value):
        """Pairs and meanders of segments [(line, index)] in one undo step:
        paired "on" (the two segments, one of each net of a diff pair, become a pair: aligned, they move
        together; a segment's old pair is undone, their own meanders go) / "" (unpaired, the pair's meander
        goes); tune "" (none) / "on" (its own, the Project's default; a paired segment: the pair's, on
        both) / "pair" (paired + the pair's meander on, at once); tune_amp / tune_spacing / tune_corner /
        tune_bias (a pair's goes to its link); tune_off "off" / "" (suppressed or not); tune_orient
        "orthogonal" / "" (along the horizontal / vertical, or along the segment)."""
        table = dict(self.session.pair_tunes)
        work = {}                                   # line key -> [line, tunes]
        get = lambda l: work.setdefault(l.key, [l, l.seg_tunes()])[1]

        def unlink(link):
            for x in self.lines:
                tn = get(x) if any(t == link for t in x.seg_tunes()) else None
                if tn is not None:
                    for j, t in enumerate(tn):
                        if t == link:
                            tn[j] = None
            table.pop(link, None)

        d = tuple(self.session.tune_default)
        new_pair = {}                               # link -> [(line, s)]: to align
        if name == "paired" and value or name == "tune" and value == "pair":
            if not self._pairable([("seg", l, i) for l, i in segs]):
                self.statusBar().showMessage("a pair takes two segments, one of each net of a diff pair")
                return
            (la, ia), (lb, ib) = segs
            ta, tb = la.seg_tunes()[ia], lb.seg_tunes()[ib]
            if isinstance(ta, str) and ta == tb:
                link = ta                           # already this pair
            else:
                for t in (ta, tb):
                    if isinstance(t, str):
                        unlink(t)
                gap = next(g for p, n, g in self._dp_list() if {p, n} == {la.net, lb.net})
                wa = self.view.seg_width(la.net, la.seg_widths()[ia])
                wb = self.view.seg_width(lb.net, lb.seg_widths()[ib])
                need = gap + gap + (wa + wb) / 2 + max(wa, wb)        # two lines and the gap per leg
                link = self.session.new_pair_tune_id()
                while link in table:
                    link = "PM" + str(int(link[2:]) + 1)
                table[link] = (d[0], max(d[1], math.ceil(need * 100 - 1e-6) / 100), d[2], 0.0, 0.0, 0.0)
                get(la)[ia] = link
                get(lb)[ib] = link
                new_pair[link] = [(la, ia), (lb, ib)]
            if name == "tune":                      # the pair's meander on
                p = list(link_norm(table[link])); p[4] = 1.0; table[link] = tuple(p)
        elif name == "paired":
            for l, i in segs:
                t = get(l)[i]
                if isinstance(t, str):
                    unlink(t)
        else:
            for l, i in segs:
                t = get(l)[i]
                if name == "tune":
                    if isinstance(t, str):          # paired: the pair's meander on / off
                        p = list(link_norm(table[t])); p[4] = 1.0 if value == "on" else 0.0; table[t] = tuple(p)
                    elif value == "on":
                        get(l)[i] = t if t else d + (0.0,)
                    elif value == "":
                        get(l)[i] = None
                    continue
                p = list(params(t, table) or ())
                if not has_meander(p):
                    continue
                k = TUNE_KEYS.index(name)
                p[k] = (1.0 if value else 0.0) if name in ("tune_off", "tune_orient") else float(value)
                if tune_error(p):
                    continue
                if isinstance(t, str):
                    table[t] = tuple(p)
                else:
                    get(l)[i] = tune_norm(single_entry(p))
        # a new pair: its ends aligned in the same step, with the pairs sharing its points (a chain)
        mids = {}
        if new_pair:
            pts = {(l.key, j) for m in new_pair.values() for l, s in m for j in (s, s + 1)}
            mem = {k: v for k, v in self._pairs_at(pts).items() if k in table}
            mids = align({**mem, **new_pair}, self._dp_list(), self.view.seg_width)
        by_key = {l.key: l for l in self.lines}
        for key in mids:
            get(by_key[key])
        edits = [(l.a, l.b, mids.get(l.key, list(l.mid)), l.seg_layers(), l.seg_widths(), l.pt_vias(), tn,
                  l.pt_corners()) for l, tn in work.values() if tn != l.seg_tunes() or l.key in mids]
        if edits or table != self.session.pair_tunes:
            self.change_paths(edits, pair_tunes=table)

    def _pairs_at(self, points):
        """{link: [(line, s)]} of the pairs with a segment end among points {(line key, point index)}, and
        the pairs chained to them (sharing a point), so a chain is mitred as one."""
        mem = members(self.lines)
        ends = {k: {(l.key, j) for l, s in v for j in (s, s + 1)} for k, v in mem.items()}
        out, pts = set(), set(points)
        grew = True
        while grew:
            grew = False
            for k, e in ends.items():
                if k not in out and e & pts:
                    out.add(k); pts |= e; grew = True
        return {k: mem[k] for k in out}

    def pair_drag_done(self, edits):
        """A drag that moved pair twins (several lines): one undo step, then the pairs at the moved
        points aligned exactly again (in the same step); other pairs stay as they are."""
        moved = set()                               # the view moved the lines already: compare with the session
        for e in edits:
            st = self.session.paths.get("|".join(sorted((e[0], e[1]))))
            was = None if st is None else list(st[1]) if st[0] == e[0] else list(st[1])[::-1]
            if was is not None and len(was) == len(e[2]):
                moved |= {(e[0], e[1], i + 1) for i, (p, q) in enumerate(zip(was, e[2])) if tuple(p) != tuple(q)}
        self.change_paths(edits)
        pts = {(l.key, i) for l in self.lines for a, b, i in moved if (l.a, l.b) == (a, b)}
        mids = align(self._pairs_at(pts), self._dp_list(), self.view.seg_width)
        if mids:
            for l in self.lines:
                if l.key in mids:
                    self.session.set_path(l.a, l.b, mids[l.key], l.seg_layers(), l.seg_widths(), l.pt_vias(),
                                          l.seg_tunes(), l.pt_corners())
            self._paths_changed()

    def _paths_changed(self):
        err = self.session.save()
        if err:
            self.statusBar().showMessage(f"session not saved: {err}")
        self.refresh_lines()
        self._fill_defines()                            # the via classes' point counts
        self._undo_state()

    def _snap(self):
        return self.session.paths_copy(), list(self.session.swaps), dict(self.session.pair_tunes), \
            self.session.branches_copy()

    def _restore(self, snap):
        paths, swaps, pt, br = snap
        swaps_changed = swaps != self.session.swaps
        self.session.paths, self.session.swaps, self.session.pair_tunes = paths, list(swaps), dict(pt)
        self.session.branches = dict(br)
        if swaps_changed:
            self._swaps_changed()
        else:
            self._paths_changed()

    def claude_edits(self):
        return self.act_claude.isChecked()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self._snap())
            self._restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self._snap())
            self._restore(self.redo_stack.pop())

    def _pin_names_from_file(self, board):
        try:
            names = {f"{r}.{p.number}": p.function for r, f in load_pcb(self.pcb, self.project).footprints.items()
                     for p in f.pads}
        except (OSError, ValueError):
            return
        for ref, f in board.footprints.items():
            for p in f.pads:
                p.function = names.get(f"{ref}.{p.number}", "")

    def pad_text(self, pid):
        """ "U6.D7 (DQ8)": the pad and its symbol pin's name."""
        ref, num = pid.split(".", 1)
        fp = self.board.footprints.get(ref) if self.board else None
        name = next((p.function for p in fp.pads if p.number == num), "") if fp else ""
        return f"{pid} ({name})" if name and name != num else pid

    def line_ends(self, l):
        return f"{self.pad_text(l.a)} \u2192 {self.pad_text(l.b)}"

    def _pad_mode_changed(self):
        self.view.pad_colors = self.pad_mode.currentData() or "net"
        if self.board:
            self.refresh()

    # ---- local swaps ----
    def _apply_local_swaps(self):
        """The drawn board: KiCad's with the session's swaps; the swapped pads ringed."""
        kb, swaps = self.kicad_board, self.session.swaps
        self.board = apply_swaps(kb, swaps) if kb else None
        self.view.swapped_pads = set(final_nets(kb, swaps)) if kb else set()
        if hasattr(self, "act_apply"):
            n = len(self.session.swaps)
            self.act_apply.setEnabled(bool(n))
            self.act_discard.setEnabled(bool(n))
            self.act_apply.setText(f"Apply swaps to KiCad ({n})" if n else "Apply swaps to KiCad")

    def _swaps_changed(self):
        err = self.session.save()
        if err:
            self.statusBar().showMessage(f"session not saved: {err}")
        self._apply_local_swaps()
        self.refresh()
        self._undo_state()

    def ask_yes(self, title, text):
        """A yes / no question (checks replace this)."""
        return QMessageBox.question(self, title, text) == QMessageBox.Yes

    def tell(self, title, text):
        QMessageBox.information(self, title, text)

    def apply_swaps_to_kicad(self):
        """Write the local swaps into KiCad: the schematic's labels (file; the schematic must be closed
        in KiCad) and the copper hanging on the swapped pads (the open board through the API, the pads
        then by F8; or the .kicad_pcb file, pads too). Backups first; the swaps then leave the session."""
        swaps, kb = list(self.session.swaps), self.kicad_board
        if not swaps or kb is None:
            return "no swaps"
        stem = os.path.splitext(self.project)[0]
        sch, pcb = stem + ".kicad_sch", self.pcb
        lock = lambda path: os.path.join(os.path.dirname(path), "~" + os.path.basename(path) + ".lck")
        if not os.path.isfile(sch):
            return self._fail(f"no schematic {sch}")
        if os.path.exists(lock(sch)):
            return self._fail("the schematic is open in KiCad: close the Schematic Editor (the board may stay open)")
        renames = final_nets(kb, swaps)
        lines = [f"{p} \u2194 {q}" for p, q in swaps]
        live = open_board_for(self.project_dir) if self.use_live and self.source == "live" else None
        if not self.ask_yes("Apply swaps to KiCad",
                            f"{len(swaps)} swap(s):\n  " + "\n  ".join(lines) +
                            f"\n\nSchematic: {os.path.basename(sch)} (labels; a backup is made)\n" +
                            ("Board: open in KiCad: the copper on the pads is renamed now (Ctrl+Z there undoes it);"
                             " then press F8 (Update PCB from Schematic) for the pads."
                             if live is not None else
                             f"Board: {os.path.basename(pcb)} (pads and their copper; a backup is made)") +
                            "\n\nGo on?"):
            return "cancelled"
        try:
            sc = Schematic(open(sch, encoding="utf-8", newline="").read())
            for p, q in swaps:
                sc.swap(p, q)
            pcb_text = None
            if live is None:
                if os.path.exists(lock(pcb)):
                    return self._fail("the board file is locked by KiCad but not reachable through the API")
                pcb_text, report = pcb_swap.apply_to_text(open(pcb, encoding="utf-8", newline="").read(), kb, renames)
        except (SchematicError, KeyError, OSError, ValueError) as error:
            return self._fail(f"nothing written: {error}")
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            shutil.copy2(sch, f"{sch}.bak_untangler_{stamp}")
            if pcb_text is not None:
                shutil.copy2(pcb, f"{pcb}.bak_untangler_{stamp}")
            with open(sch, "w", encoding="utf-8", newline="") as f:
                f.write(sc.text)
            if pcb_text is not None:
                with open(pcb, "w", encoding="utf-8", newline="") as f:
                    f.write(pcb_text)
            else:
                report = pcb_swap.apply_live(live, kb, renames, "untangler: " + ", ".join(lines))
        except Exception as error:                      # noqa: BLE001 - shown, the backups are there
            return self._fail(f"writing failed: {error} (backups: *.bak_untangler_{stamp})")
        os.makedirs(os.path.join(self.project_dir, Session.DATA_DIR), exist_ok=True)
        with open(os.path.join(self.project_dir, Session.DATA_DIR, "swaps_applied.txt"), "a", encoding="utf-8") as f:
            f.write(f"# {stamp}  {len(swaps)} swap(s)\n" + "".join(f"{l}\n" for l in lines)
                    + "".join(f"#   {r}\n" for r in report) + "\n")
        self.session.swaps = []
        self.undo_stack.clear(); self.redo_stack.clear()
        self.session.save()
        self.pull()
        self._undo_state()
        done = "\n".join(report)
        self.tell("Swaps applied", f"{len(swaps)} swap(s) written.\n\n{done}" +
                  ("\n\nNow in KiCad's board: F8 (Update PCB from Schematic), then Pull here." if live is not None else ""))
        self.statusBar().showMessage(f"{len(swaps)} swap(s) applied to KiCad")
        return ""

    def _fail(self, text):
        self.statusBar().showMessage(f"Apply swaps: {text}")
        self.tell("Apply swaps to KiCad", text)
        return text

    def swap_choices(self, pair):
        """[(text, p, q)] for a pair of segments: per part both lines end on, the two pads; or a reason text."""
        v = self.view
        lines = {}
        for o in pair:
            l = v.lines[v.index[o[1]]]
            lines.setdefault(l.net, {})[l.key] = l
        if len(lines) != 2:
            return "the segments are of one net" if len(lines) < 2 else "segments of more than two nets"
        if any(len(ls) > 1 for ls in lines.values()):
            return "pick segments of one line per net"
        l1, l2 = (next(iter(ls.values())) for ls in lines.values())
        out = []
        for ref in sorted({e.split(".", 1)[0] for e in (l1.a, l1.b)} & {e.split(".", 1)[0] for e in (l2.a, l2.b)}):
            e1 = [e for e in (l1.a, l1.b) if e.split(".", 1)[0] == ref]
            e2 = [e for e in (l2.a, l2.b) if e.split(".", 1)[0] == ref]
            if len(e1) == 1 and len(e2) == 1 and e1[0] != e2[0]:
                p, q = e1[0], e2[0]
                out.append((f"Swap at {ref}: {p.split('.', 1)[1]} \u2194 {q.split('.', 1)[1]}", p, q))
        return out or "the two lines share no part"

    def discard_swaps(self):
        """Every local swap gone (one undo step): KiCad's nets again; the lines take their points back
        to the pads they had before the swaps."""
        swaps = list(self.session.swaps)
        if not swaps:
            return
        self.undo_stack.append(self._snap())
        self.redo_stack.clear()
        for p, q in reversed(swaps):
            self.session.paths = rekey_paths(self.session.paths, p, q)
            self.session.branches = rekey_branches(self.session.branches, p, q)
        self.session.swaps = []
        self.view.set_selection(self.view.selected, [])
        self._swaps_changed()
        self.statusBar().showMessage(f"{len(swaps)} local swap(s) discarded: KiCad's nets again")

    def do_swap(self, p, q, reset=False):
        """A local swap of pads p and q (one undo step): their nets exchanged, the lines keep their points;
        with reset the two nets' lines go straight instead (no points, no layers)."""
        nets = {self.view.lines[self.view.index[o[1]]].net for o in self.view.pair()} if reset else set()
        self.undo_stack.append(self._snap())
        self.redo_stack.clear()
        v = self.view
        swap = {p: q, q: p}
        new_objs = set()
        for kind, key, i in v.objects:                  # the picked segments follow their lines
            a, b = key.split("|")
            new_objs.add((kind, "|".join(sorted((swap.get(a, a), swap.get(b, b)))), i))
        pair = [(k, "|".join(sorted(swap.get(e, e) for e in key.split("|"))), i) for k, key, i in v._pair]
        self.session.swaps.append((p, q))
        self.session.paths = rekey_paths(self.session.paths, p, q)
        self.session.branches = rekey_branches(self.session.branches, p, q)
        if reset:
            for l in self.lines:                        # the old lines of the two nets ...
                if l.net in nets:
                    for key in (l.key, "|".join(sorted(swap.get(e, e) for e in (l.a, l.b)))):
                        self.session.paths.pop(key, None)       # ... and where the swap moved them
            new_objs = {(k, key, 0) for k, key, _ in new_objs}
            pair = list(dict.fromkeys((k, key, 0) for k, key, _ in pair))
        v.objects, v._pair = new_objs, pair
        self._swaps_changed()
        self.statusBar().showMessage(f"swapped {p} \u2194 {q}{', nets reset' if reset else ''}"
                                     " (local; Apply swaps to KiCad writes it)")

    def _undo_state(self):
        if hasattr(self, "act_undo"):
            self.act_undo.setEnabled(bool(self.undo_stack))
            self.act_redo.setEnabled(bool(self.redo_stack))

    def zoom_to(self, ref):
        fp = self.board.footprints.get(ref) if self.board else None
        if fp:
            self.view.zoom_box(*fp.bbox())

    def _changed(self, fit=False):
        err = self.session.save()
        if err:
            self.statusBar().showMessage(f"session not saved: {err}")
        self.refresh(fit=fit)

    def _class_toggled(self, item):
        name = item.data(Qt.UserRole)
        hidden = set(self.session.hidden_classes)
        (hidden.discard if item.checkState() == Qt.Checked else hidden.add)(name)
        self.session.hidden_classes = sorted(hidden)
        self._changed()

    # ---- drawing ----
    def refresh(self, fit=False):
        board, ses = self.board, self.session
        self._fill_pickers()
        # the widths and the pairs first: the meanders (_compute_lines -> resolve) need them
        self.view.track_width = ses.track_width
        self.view.width_of = ses.width_of
        self.view.class_width = ses.class_width
        self.view.via_params = ses.via_params
        self._apply_pairs()
        all_lines = self._compute_lines()
        self._fill_classes(all_lines)
        self._fill_numbers()
        self.view.copper_layers = ses.copper_shown()
        self.view.layer_colors = self.layer_colors()
        self.view.shown_layers = set(ses.layers_shown())
        self.view.suppressed_vias = set(ses.suppressed_vias)
        self._fill_pairs()
        self.prefs.set_values(ses)
        self._fill_defines()
        self.view.layer_order = [x.ref for x in ses.layers]
        if board:
            self.view.build(board, self._refs(), self.lines, ses.margin)
        if fit:
            self.view.fit()
        self.netpick.select_keys(self.view.selected)
        self.update_props()

    def _refs(self):
        b = self.board
        return [r for r in self.session.visible_refs() if b and r in b.footprints]

    def _compute_lines(self):
        """Lines (with the session's points) of the visible nets, crossings; returns all lines before the class filter."""
        ses = self.session
        all_lines = connection_lines(self.board, self._refs(), set(ses.visible_nets()), ses.paths) \
            if self.board else []
        mark_branches(all_lines, ses)
        hidden = set(ses.hidden_classes)
        self.lines = [l for l in all_lines if l.netclass not in hidden]
        self.pairs = crossing_pairs(self.lines)
        self.table = crossing_table(self.lines, self.pairs)
        self.view.pair_tunes = ses.pair_tunes
        # one set of shapes, the view's: what is drawn is what is measured (set_lines / build redo it)
        self.view.shapes = resolve(self.lines, ses.pair_tunes, self._dp_list(), ses.dp_tolerance,
                                   self.view.seg_width)
        self.view.drawn, self.view.corner_info = apply_corners(self.lines, self.view.shapes)
        return all_lines

    @property
    def shapes(self):
        """{(line key, segment): tuning.Shape}: the meanders as drawn (the view's, the single source)."""
        return self.view.shapes

    def _dp_list(self):
        return [(p, n, gap) for _, p, n, gap in self.session.diff_pairs if p and n]

    def seg_length(self, l, i):
        """(straight, as drawn, Shape or None) of segment i of line l (mm); as drawn: meanders and rounded
        corners included."""
        x0, y0, x1, y1 = l.segments()[i]
        L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        sh = self.shapes.get((l.key, i))
        cut = self.view.drawn.get((l.key, i))
        return L, polyline_length(cut) if cut else L + (sh.added if sh else 0.0), sh

    def refresh_lines(self):
        """Only the lines and the numbers (a path edit): pads and copper stay."""
        self._compute_lines()
        self._fill_numbers()
        self.view.layer_colors = self.layer_colors()
        self.view.set_lines(self.lines)
        self.update_props()

    def _fill_pickers(self):
        board, ses = self.board, self.session
        fps = board.footprints if board else {}
        fp_entry = lambda r: Entry(r, f"{r}   {fps[r].value}" if r in fps and fps[r].value else r,
                                   missing=r not in fps)
        self.scope.fill([(fp_entry(i.ref), i.visible, "") for i in ses.sandbox],
                        [fp_entry(r) for r in sorted(fps, key=natural_key) if not ses.has(r)])
        # nets: every net with a pad on the board; dim when it has no pad on a sandbox footprint
        pads_all, pads_in = {}, {}
        inside = set(ses.refs())
        for ref, fp in fps.items():
            for p in fp.pads:
                if p.net and not p.net.startswith("unconnected-"):
                    pads_all[p.net] = pads_all.get(p.net, 0) + 1
                    if ref in inside:
                        pads_in[p.net] = pads_in.get(p.net, 0) + 1

        def net_entry(n):
            nc = board.netclass_of(n) if board else ""
            col = board.color_of(n) if board else None
            wc = ses.width_class_of(n)
            text = n if wc == DEFAULT_CLASS else f"{n}   [{wc} {ses.class_width(wc):.3f}]"
            return Entry(n, text, color=col, dim=n not in pads_in, missing=bool(board) and n not in pads_all,
                         tooltip=f"{nc}; width class {wc} ({ses.class_width(wc):.3f} mm); "
                                 f"pads: {pads_in.get(n, 0)} on sandbox parts, {pads_all.get(n, 0)} on the board")
        folder = ses.net_folder
        self._fill_layers()
        self.netpick.fill([(net_entry(i.ref), i.visible, i.folder) for i in ses.nets],
                          [net_entry(n) for n in sorted(pads_all, key=natural_key) if not folder.has(n)],
                          [(f.ref, f.visible) for f in ses.net_folders])

    def _fill_layers(self):
        board, ses = self.board, self.session
        layers = board.layers if board else []
        if board and not ses.layers_set:            # a new session: the copper layers to begin with
            ses.layers = [SandboxItem(L.name) for L in layers if L.kind == "copper"]
            ses.layers_set = True                   # chosen now: a refill must not reset the eyes
        by_name = {L.name: L for L in layers}

        def entry(name, virtual=False):
            L = by_name.get(name)
            if virtual:
                col = next((l.color for l in ses.layers if l.ref == name and l.virtual), None)
                return Entry(name, f"{name}   (virtual)", color=col,
                             tooltip="virtual: only in the untangler (right click: Color...)")
            return Entry(name, L.label if L else name, missing=bool(board) and L is None,
                         tooltip=(f"{L.kind} layer" if L else "not on the board"))
        work = set(ses.layer_names())
        self.layerpick.fill([(entry(l.ref, l.virtual), l.visible, "") for l in ses.layers],
                            [entry(L.name) for L in layers if L.name not in work])

    def _layer_picked(self, keys):
        """The layer picked in Work layers (the first one) is the active one: its copper drawn on top."""
        work = set(self.session.layer_names())
        name = next((k for k in keys if k in work), "")
        if name != self.view.active_layer:
            self.view.set_active_layer(name)
            if name:
                self.statusBar().showMessage(f"active layer: {name} (drawn over the others)")

    def set_pref(self, name, value):
        """A project preference changed in the Project tab: kept in the session, drawn."""
        if name == "track_width":
            self.session.track_width = float(value)
            self.view.track_width = float(value)
        elif name.startswith("via_"):
            return self.set_via_param(DEFAULT_CLASS, VIA_PARAMS.index(name[4:]), value)
        elif name in ("tune_amplitude", "tune_spacing", "tune_corner"):
            t = list(self.session.tune_default)
            t[("tune_amplitude", "tune_spacing", "tune_corner").index(name)] = float(value)
            if not tune_error(t):
                self.session.tune_default = tuple(t)
            err = self.session.save()
            self.prefs.set_values(self.session)
            self.statusBar().showMessage(f"session not saved: {err}" if err else f"new meanders: {name} = {value}")
            return
        elif name == "dp_tolerance":
            self.session.dp_tolerance = float(value)
            return self._pairs_changed(f"diff pair tolerance {value} mm")
        elif name == "corner_radius":
            if 0 < float(value) <= CORNER_RADIUS_MAX:
                self.session.corner_radius = round(float(value), 4)
            err = self.session.save()
            self.prefs.set_values(self.session)
            self.statusBar().showMessage(f"session not saved: {err}" if err else
                                         f"a corner rounded gets {self.session.corner_radius} mm")
            return
        self._widths_changed(f"{name} = {value}")

    # ---- diff pairs (Diff pairs tab) ----
    def board_nets(self):
        """Every net on the board's pads (no "unconnected-..."), in natural order."""
        if not self.board:
            return []
        nets = {p.net for f in self.board.footprints.values() for p in f.pads
                if p.net and not p.net.startswith("unconnected-")}
        return sorted(nets, key=natural_key)

    def _fill_pairs(self):
        self.pairs_tab.set_pairs(self.session.diff_pairs, self.board_nets())

    def _apply_pairs(self):
        self.view.diff_pairs = self._dp_list()
        self.view.dp_tolerance = self.session.dp_tolerance

    def _pairs_changed(self, message="", error=""):
        err = self.session.save()
        self._fill_pairs()
        self.prefs.set_values(self.session)
        self._apply_pairs()
        self.refresh_lines()                        # partners' highlight, zigzags, pair meanders (gap)
        msg = f"session not saved: {err}" if err else error or message
        if msg:
            self.statusBar().showMessage(msg)

    def edit_diff_pair(self, name, what, value):
        err = self.session.edit_diff_pair(name, what, value)
        self._pairs_changed(f"{name}: {what} = {value}", f"not changed: {err}" if err else "")

    def add_diff_pair(self):
        name, err = self.session.add_diff_pair()
        self._pairs_changed(f"diff pair {name} added: choose its nets", err)

    def remove_diff_pairs(self, names):
        self.session.remove_diff_pairs(names)
        self._pairs_changed(f"removed: {', '.join(names)}")

    def find_diff_pairs(self):
        taken = {x for d in self.session.diff_pairs for x in d[1:3] if x}
        added = []
        for name, p, n in find_pairs(self.board_nets(), taken):
            base, k = name, 2
            while name in self.session.diff_pair_names():
                name, k = f"{base}_{k}", k + 1
            got, err = self.session.add_diff_pair(p, n, name)
            if got:
                added.append(got)
        self._pairs_changed(f"found {len(added)} pair{'s' if len(added) != 1 else ''}: {', '.join(added)}"
                            if added else "no new _P / _N pairs")

    # ---- via classes (Defines tab; Default: Project tab; points: Selection tab) ----
    def set_via_param(self, name, idx, value):
        err = self.session.set_via_param(name, idx, value)
        self._widths_changed(f"{name}: {VIA_PARAMS[idx]} {value} mm", f"via not changed: {err}" if err else "")

    def rename_via_class(self, old, new):
        err = self.session.rename_via_class(old, new)
        self._widths_changed(f"{old} -> {new.strip()}", f"not renamed: {err}" if err else "")

    def add_via_class(self):
        name = self.session.add_via_class()
        self._widths_changed(f"via class {name} added")

    def remove_via_classes(self, names):
        for n in names:
            self.session.remove_via_class(n)
        self._widths_changed(f"removed: {', '.join(names)} (their points: Default)")

    def via_choices(self):
        """[(value, text)] for a point's via class: "" = Default, then the others."""
        ses = self.session
        txt = lambda p: f"\u2300{p[0]:.3f} / hole {p[1]:.3f} / cl {p[2]:.3f}"
        return [("", f"Default   {txt(ses.via_default)}")] + \
               [(n, f"{n}   {txt(ses.via_classes[n])}") for n in ses.via_classes]

    # ---- width classes (Defines tab, Nets menu, Selection tab) ----
    def _fill_defines(self):
        ses = self.session
        uses = {}
        for c in ses.net_width.values():
            uses[c] = uses.get(c, 0) + 1
        self.defines.widths.set_classes([(n, (ses.class_width(n),)) for n in ses.width_class_names()], uses)
        vuses = {}
        for v in ses.paths.values():
            for c in (v[4] if len(v) > 4 else []):
                if c:
                    vuses[c] = vuses.get(c, 0) + 1
        self.defines.vias.set_classes([(n, ses.via_params(n)) for n in ses.via_class_names()], vuses)

    def _widths_changed(self, message="", error=""):
        """After any width class change: saved, the tables and the drawing follow."""
        err = self.session.save()
        self.prefs.set_values(self.session)
        self._fill_defines()
        self.view.track_width = self.session.track_width
        self.view.width_of = self.session.width_of
        self.view.class_width = self.session.class_width
        self.view.via_params = self.session.via_params
        self.refresh_lines()                            # a class removed / renamed: the segments' widths too
        keep = self.netpick.selected_keys()
        self._fill_pickers()
        self.netpick.select_keys(keep)              # the Nets selection stays
        self.update_props()
        msg = f"session not saved: {err}" if err else error or message
        if msg:
            self.statusBar().showMessage(msg)

    def set_class_width(self, name, width):
        err = self.session.set_class_width(name, width)
        self._widths_changed(f"{name}: {width} mm", f"width not changed: {err}" if err else "")

    def rename_width_class(self, old, new):
        err = self.session.rename_width_class(old, new)
        self._widths_changed(f"{old} -> {new.strip()}", f"not renamed: {err}" if err else "")

    def add_width_class(self):
        name, err = self.session.add_width_class()
        self._widths_changed(f"width class {name} added", err)

    def remove_width_classes(self, names):
        for n in names:
            self.session.remove_width_class(n)
        self._widths_changed(f"removed: {', '.join(names)} (their nets: Default)")

    def set_nets_width_class(self, nets, name):
        self.session.set_net_width_class(nets, name)
        self._widths_changed(f"{len(nets)} net{'s' if len(nets) != 1 else ''}: width class {name}")

    def width_class_menu(self, menu, nets):
        """'Width class' submenu for nets (checked: the class all of them have)."""
        if not nets:
            return
        ses = self.session
        have = {ses.width_class_of(n) for n in nets}
        sub = menu.addMenu(f"Width class ({len(nets)} net{'s' if len(nets) != 1 else ''})")
        for name in ses.width_class_names():
            a = sub.addAction(f"{name}   {ses.class_width(name):.3f} mm",
                              lambda name=name: self.set_nets_width_class(list(nets), name))
            a.setCheckable(True)
            a.setChecked(have == {name})
        sub.addSeparator()
        sub.addAction("Edit width classes...", lambda: self.top_tabs.setCurrentWidget(self.defines))

    def _net_menu(self, menu, kind, key, inside):
        """Extra actions of the Nets picker: the width class of the selected nets."""
        if kind in ("item", "folder"):
            nets = self.netpick.selected_keys() or ([key] if kind == "item" else [])
            menu.addSeparator()
            self.width_class_menu(menu, nets)

    def _layers_changed(self):
        err = self.session.save()
        if err:
            self.statusBar().showMessage(f"session not saved: {err}")
        self._fill_layers()
        self.view.set_copper_layers(self.session.copper_shown())
        self.view.layer_colors = self.layer_colors()
        self.view.shown_layers = set(self.session.layers_shown())
        self.view.layer_order = [x.ref for x in self.session.layers]
        self.view.set_lines(self.lines)                 # outlines in the layers' colors, hidden layers without
        self.update_props()                             # the Layer choices

    def move_layers(self, names, target, after):
        self.session.move_layers(names, target, after)
        self._layers_changed()

    def ask_color(self, rgb, title):
        """A color dialog (checks replace this); (r, g, b) or None when cancelled."""
        c = QColorDialog.getColor(QColor(*rgb) if rgb else QColor(200, 200, 200), self, title)
        return (c.red(), c.green(), c.blue()) if c.isValid() else None

    def color_virtual_layer(self, name):
        cur = next((l.color for l in self.session.layers if l.ref == name and l.virtual), None)
        rgb = self.ask_color(cur, f"Color of {name}")
        if rgb is not None:
            self.session.set_layer_color(name, rgb)
            self._layers_changed()

    def add_layers(self, names, folder=""):
        if self.session.add_layers(names):
            self._layers_changed()

    def remove_layers(self, names):
        kept = self.session.remove_layers(names)
        if kept:
            self.statusBar().showMessage(f"virtual layers stay ({', '.join(kept)}): use Delete virtual layer")
        self._layers_changed()

    def set_layer_visible(self, name, visible):
        self.session.set_layer_visible(name, visible)
        self._layers_changed()

    def _board_layer_names(self):
        return [L.name for L in self.board.layers] if self.board else []

    def new_virtual_layer(self):
        name = self.ask_text("New virtual layer", "Layer name:")
        if name is None:
            return
        err = self.session.add_virtual_layer(name, self._board_layer_names())
        if err:
            self.statusBar().showMessage(f"no layer: {err}")
            return
        self._layers_changed()

    def rename_virtual_layer(self, old):
        name = self.ask_text("Rename virtual layer", "Layer name:", old)
        if name is None or name.strip() == old:
            return
        err = self.session.rename_virtual_layer(old, name, self._board_layer_names())
        if err:
            self.statusBar().showMessage(f"not renamed: {err}")
            return
        self._layers_changed()

    def delete_virtual_layer(self, name):
        self.session.delete_virtual_layer(name)
        self._layers_changed()

    def _layer_menu(self, menu, kind, key, inside):
        """Extra actions of the Layers picker: virtual layers."""
        virtual = {l.ref for l in self.session.layers if l.virtual}
        if kind == "root" and key == "sandbox" or kind == "item" and key in virtual:
            menu.addSeparator()
            menu.addAction("New virtual layer...", self.new_virtual_layer)
        if kind == "item" and key in virtual:
            menu.addAction("Color...", lambda: self.color_virtual_layer(key))
            menu.addAction("Rename virtual layer...", lambda: self.rename_virtual_layer(key))
            menu.addAction("Delete virtual layer", lambda: self.delete_virtual_layer(key))

    def _fill_classes(self, all_lines):
        count = {}
        for l in all_lines:
            count[l.netclass] = count.get(l.netclass, 0) + 1
        self.classes.blockSignals(True)
        self.classes.clear()
        for name in sorted(count, key=lambda n: (n == "Default", n.lower())):
            nc = self.board.netclasses.get(name)
            it = QListWidgetItem(swatch(nc.color if nc else None), f"{name}   ({count[name]})")
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if name in self.session.hidden_classes else Qt.Checked)
            self.classes.addItem(it)
        self.classes.blockSignals(False)

    def _fill_numbers(self):
        self.numbers.clear()
        QTreeWidgetItem(self.numbers, ["lines", str(len(self.lines))])
        QTreeWidgetItem(self.numbers, ["crossings, total", str(self.table["total"])])
        for (a, b), n in self.table["by_class"].items():
            QTreeWidgetItem(self.numbers, [f"  {a} × {b}", str(n)])

    # ---- interface state (per project) ----
    def ui_path(self):
        return os.path.join(self.project_dir, Session.DATA_DIR, "ui.json") if self.project_dir else ""

    def load_ui(self):
        try:
            with open(self.ui_path(), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def ui_state(self):
        g = self.normalGeometry()
        return {"version": 1,
                "window": {"x": g.x(), "y": g.y(), "width": g.width(), "height": g.height(),
                           "maximized": self.isMaximized()},
                "splitter": self.splitter.sizes(), "left_splitter": self.left.sizes(),
                "sections": {s.title: {"open": s.is_open(), "size": self.section_sizes.get(s.title)}
                             for s in self.sections},
                "folded": {"scope": self.scope.folded(), "nets": self.netpick.folded(),
                           "layers": self.layerpick.folded()},
                "layers_panel_open": self.layers.is_open,
                "top_tab": self.top_tabs.currentIndex(),
                "claude_edits": self.act_claude.isChecked(),
                "filters": {"scope": self.scope.filter.text(), "nets": self.netpick.filter.text()},
                "copper": self.act_copper.isChecked(), "lines": self.act_lines.isChecked(),
                "pad_text": self.act_pad_text.isChecked(),
                "pad_colors": self.pad_mode.currentData(),
                "view_box": self.view.visible_box() if self.board else None,
                "selected": sorted(self.view.selected)}

    def save_ui(self):
        path = self.ui_path()
        if not path:
            return ""
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.ui_state(), f, indent=2, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        except OSError as error:
            return f"{path}: {error}"
        return ""

    def apply_ui(self, d):
        """Apply a saved interface state; anything missing or bad keeps its current value."""
        def ints(v, n):
            return [int(x) for x in v][:n] if isinstance(v, list) and all(isinstance(x, (int, float)) for x in v) else None
        w = d.get("window")
        if isinstance(w, dict):
            try:
                self.setGeometry(int(w["x"]), int(w["y"]), int(w["width"]), int(w["height"]))
                if w.get("maximized"):
                    self.setWindowState(self.windowState() | Qt.WindowMaximized)
            except (KeyError, TypeError, ValueError):
                pass
        self.act_claude.setChecked(d.get("claude_edits") is True)
        if isinstance(d.get("top_tab"), int) and 0 <= d["top_tab"] < self.top_tabs.count():
            self.top_tabs.setCurrentIndex(d["top_tab"])
        secs = d.get("sections") if isinstance(d.get("sections"), dict) else {}
        for sec in self.sections:
            st = secs.get(sec.title)
            if isinstance(st, dict):
                if isinstance(st.get("size"), int):
                    self.section_sizes[sec.title] = st["size"]
                if isinstance(st.get("open"), bool):
                    sec.set_open(st["open"], emit=False)
        for splitter, key, n in ((self.splitter, "splitter", 2), (self.left, "left_splitter", 5)):
            sizes = ints(d.get(key), n)
            if sizes and len(sizes) == n:
                splitter.setSizes(sizes)
        folded = d.get("folded") if isinstance(d.get("folded"), dict) else {}
        filters = d.get("filters") if isinstance(d.get("filters"), dict) else {}
        if isinstance(d.get("layers_panel_open"), bool):
            self.layers.set_open(d["layers_panel_open"], emit=False)
        if isinstance(folded.get("layers"), list):
            self.layerpick.set_folded(folded["layers"])
        for picker, key in ((self.scope, "scope"), (self.netpick, "nets")):
            if isinstance(folded.get(key), list):
                picker.set_folded(folded[key])
            if isinstance(filters.get(key), str):
                picker.filter.setText(filters[key])
        if d.get("pad_colors") in ("net", "copper"):
            self.pad_mode.setCurrentIndex(self.pad_mode.findData(d["pad_colors"]))
        for act, key in ((self.act_copper, "copper"), (self.act_lines, "lines"), (self.act_pad_text, "pad_text")):
            if isinstance(d.get(key), bool):
                act.setChecked(d[key])
        sel = d.get("selected")
        if isinstance(sel, str):
            sel = [sel] if sel else []
        if isinstance(sel, list):
            self.select_nets([n for n in sel if isinstance(n, str)], from_tree=False)
        box = d.get("view_box")
        if isinstance(box, list) and len(box) == 4 and self.board:
            box = [float(x) for x in box]
            self.view.zoom_box(*box)
            QTimer.singleShot(0, lambda: self.view.zoom_box(*box))     # again once the layout has settled

    # ---- close ----
    def closeEvent(self, event):
        if self.project:
            err = self.save_ui()
            if err:
                print("ui state not saved:", err)
        g = self.normalGeometry()
        self.settings.update({"window": {"x": g.x(), "y": g.y(), "width": g.width(), "height": g.height(),
                                         "maximized": self.isMaximized()},
                              "splitter": self.splitter.sizes()})
        app_settings.save(self.settings)
        if getattr(self, "control", None):
            self.control.close()
        super().closeEvent(event)
