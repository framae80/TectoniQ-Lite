# -*- coding: utf-8 -*-
"""Define Database window of TectoniQ-Lite.

A light front end on the same editing logic as TectoniQ-3D
(:class:`workspace.database_draft.DatabaseDraft`): horizons, stratigraphic units and
fault systems (master and secondary faults, default kinematics, colour).  The GemPy
settings of TectoniQ-3D (model in GemPy, stratigraphic groups, offsets, kernel range,
mesh cut, finite faults) are not shown: they are kept as they are and edited in
TectoniQ-3D.  The window edits a draft; *Apply*/*OK* save it in one transaction.
"""
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..workspace import database as db
from ..workspace.basement import BASEMENT_BOTTOM_LABEL
from ..workspace.database_draft import DatabaseDraft, DraftError
from ..workspace.geology import velocity_text

ROLE = Qt.UserRole
GEMPY_NOTE = ("GemPy settings (model in GemPy, groups, which fault offsets what, mesh cut, finite faults) are "
              "edited in TectoniQ-3D and kept unchanged here. A new master fault starts with 'model in GemPy' off.")
KIND_LABELS = {"H": "line(s)", "F": "line(s)", "D": "dip(s)", "W": "well interval(s)"}


def show_report(parent, title, text):
    """A plain text report with a Copy button (the migration report)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(760, 520)
    layout = QVBoxLayout(dialog)
    view = QPlainTextEdit(dialog)
    view.setReadOnly(True)
    view.setPlainText(text)
    layout.addWidget(view)
    buttons = QDialogButtonBox(QDialogButtonBox.Close, dialog)
    copy_button = buttons.addButton("Copy", QDialogButtonBox.ActionRole)
    copy_button.clicked.connect(lambda: QApplication.clipboard().setText(text))
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec_()


def _color_button(color, slot):
    button = QPushButton()
    button.setProperty("hex_color", color)
    button.setStyleSheet(f"background-color: {color}; border: 1px solid #777; min-height: 18px;")
    button.setToolTip(color)
    button.clicked.connect(slot)
    return button


class DefineDatabaseDialog(QDialog):
    """``apply_handler(database, renames)`` saves (returns "" or an error text);
    ``feature_lookup(uid)`` returns ``{feature type: [uids]}`` of what is linked to a saved object."""

    def __init__(self, database, parent=None, *, writable=True, apply_handler=None, feature_lookup=None):
        super().__init__(parent)
        self.setWindowTitle("TectoniQ-Lite - Define Database")
        self.resize(900, 620)
        self._saved = db.canonical_database(database)
        self.draft = DatabaseDraft(self._saved)
        self._writable = bool(writable)
        self._apply_handler = apply_handler
        self._feature_lookup = feature_lookup
        self._updating = False
        self._dirty = False
        self._build_ui()
        self._refresh()

    # ---- prompts (overridable in tests) -----------------------------------------------
    def _ask(self, title, text):
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def _warn(self, title, text):
        QMessageBox.warning(self, title, text)

    def _ask_text(self, title, label, text=""):
        value, ok = QInputDialog.getText(self, title, label, QLineEdit.Normal, text)
        return db.normalize_name(value) if ok else None

    def _ask_color(self, color):
        chosen = QColorDialog.getColor(QColor(color), self)
        return chosen.name() if chosen.isValid() else None

    # ---- layout ---------------------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        self.lbl_state = QLabel()
        self.lbl_state.setWordWrap(True)
        if not self._writable:
            self.lbl_state.setText("The database of this workspace cannot be written in this session (not migrated, "
                                   "unreadable or locked by another program): you can look, but Apply is off.")
            self.lbl_state.setStyleSheet("color: darkred; font-weight: bold;")
        else:
            self.lbl_state.setText("Shared with TectoniQ-3D (gm_* tables of geosection_data.gpkg). "
                                   "Nothing is saved until Apply or OK.")
            self.lbl_state.setStyleSheet("color: #5c6b78;")
        layout.addWidget(self.lbl_state)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_horizons_tab(), "Horizons")
        self.tabs.addTab(self._build_units_tab(), "Stratigraphic units")
        self.tabs.addTab(self._build_faults_tab(), "Faults")
        layout.addWidget(self.tabs)

        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(self._writable)
        self.buttons.button(QDialogButtonBox.Apply).setEnabled(self._writable)
        self.buttons.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        self.buttons.accepted.connect(self._apply_and_close)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _button_row(self, specs):
        row = QHBoxLayout()
        for label, slot in specs:
            button = QPushButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        return row

    def _build_horizons_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.table_horizons = QTableWidget(0, 3)
        self.table_horizons.setHorizontalHeaderLabels(["Horizon", "Colour", "Width"])
        self.table_horizons.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_horizons.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_horizons.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_horizons.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_horizons.setColumnWidth(1, 80)
        self.table_horizons.setColumnWidth(2, 80)
        self.table_horizons.cellDoubleClicked.connect(lambda row, col: self._rename_horizon() if col == 0 else None)
        layout.addWidget(self.table_horizons)
        layout.addLayout(self._button_row([
            ("+ Horizon", self._add_horizon), ("Rename", self._rename_horizon), ("Remove", self._remove_horizon),
            ("Up", lambda: self._move_horizon(-1)), ("Down", lambda: self._move_horizon(1))]))
        return widget

    def _build_units_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel("Young to old. The bottom horizon is chosen from the horizons list."))
        self.table_units = QTableWidget(0, 7)
        self.table_units.setHorizontalHeaderLabels(
            ["Unit", "Bottom horizon", "Colour", "Age notes", "Avg thickness", "V0 (m/s)", "k (1/s)"])
        self.table_units.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_units.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_units.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_units.itemChanged.connect(self._unit_item_changed)
        self.table_units.cellDoubleClicked.connect(lambda row, col: self._rename_unit() if col == 0 else None)
        layout.addWidget(self.table_units)
        layout.addLayout(self._button_row([
            ("+ Unit", self._add_unit), ("Rename", self._rename_unit), ("Remove", self._remove_unit),
            ("Up", lambda: self._move_unit(-1)), ("Down", lambda: self._move_unit(1))]))
        return widget

    def _build_faults_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        note = QLabel("Fault systems: a master fault and its secondary faults (two levels). "
                      "The order of the tree is the GemPy order. " + GEMPY_NOTE)
        note.setWordWrap(True)
        note.setStyleSheet("color: #5c6b78;")
        layout.addWidget(note)
        self.tree_faults = QTreeWidget()
        self.tree_faults.setColumnCount(3)
        self.tree_faults.setHeaderLabels(["Fault (master / secondary)", "Kinematics (default)", "Colour"])
        self.tree_faults.header().setStretchLastSection(False)
        self.tree_faults.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree_faults.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tree_faults.header().setSectionResizeMode(2, QHeaderView.Fixed)
        self.tree_faults.setColumnWidth(1, 150)
        self.tree_faults.setColumnWidth(2, 80)
        self.tree_faults.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree_faults.itemDoubleClicked.connect(lambda item, col: self._rename_fault() if col == 0 else None)
        layout.addWidget(self.tree_faults)
        layout.addLayout(self._button_row([
            ("+ Master fault", self._add_master), ("+ Secondary", self._add_secondary), ("Rename", self._rename_fault),
            ("Remove", self._remove_fault), ("Make master", self._make_master), ("Up", lambda: self._move_fault(-1)),
            ("Down", lambda: self._move_fault(1))]))
        return widget

    # ---- refresh ----------------------------------------------------------------------------
    def _refresh(self, select=None):
        self._updating = True
        try:
            self._fill_horizons(select)
            self._fill_units(select)
            self._fill_faults(select)
        finally:
            self._updating = False

    def _fill_horizons(self, select=None):
        table = self.table_horizons
        current = select or self._selected_uid(table)
        table.setRowCount(0)
        for horizon in self.draft.horizons:
            row = table.rowCount()
            table.insertRow(row)
            item = QTableWidgetItem(horizon.name)
            item.setData(ROLE, horizon.uid)
            table.setItem(row, 0, item)
            table.setCellWidget(row, 1, _color_button(horizon.color, lambda _=False, uid=horizon.uid: self._pick_horizon_color(uid)))
            spin = QDoubleSpinBox()
            spin.setRange(0.5, 10.0)
            spin.setSingleStep(0.5)
            spin.setValue(float(horizon.width))
            spin.valueChanged.connect(lambda value, uid=horizon.uid: self._edit(self.draft.set_horizon_style, uid, None, value))
            table.setCellWidget(row, 2, spin)
            if horizon.uid == current:
                table.selectRow(row)

    def _fill_units(self, select=None):
        table = self.table_units
        current = select or self._selected_uid(table)
        table.setRowCount(0)
        horizons = [BASEMENT_BOTTOM_LABEL] + [item.name for item in self.draft.horizons]
        for unit in self.draft.units:
            row = table.rowCount()
            table.insertRow(row)
            item = QTableWidgetItem(unit.name)
            item.setData(ROLE, unit.uid)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            table.setItem(row, 0, item)
            combo = QComboBox()
            combo.addItems(horizons)
            bottom = unit.bottom_horizon or BASEMENT_BOTTOM_LABEL
            if combo.findText(bottom) < 0:
                combo.addItem(bottom)  # a name the horizons list does not have (kept, shown)
            combo.setCurrentText(bottom)
            combo.currentTextChanged.connect(
                lambda text, uid=unit.uid: self._edit(self.draft.set_unit_field, uid, "bottom_horizon", text))
            table.setCellWidget(row, 1, combo)
            table.setCellWidget(row, 2, _color_button(unit.color or db.DEFAULT_UNIT_COLOR,
                                                      lambda _=False, uid=unit.uid: self._pick_unit_color(uid)))
            for column, value in ((3, unit.age_notes), (4, unit.average_thickness), (5, velocity_text(unit.velocity_v0)),
                                  (6, velocity_text(unit.velocity_k))):
                table.setItem(row, column, QTableWidgetItem(str(value or "")))
            if unit.uid == current:
                table.selectRow(row)

    def _fill_faults(self, select=None):
        tree = self.tree_faults
        current = select or self._selected_fault_uid()
        tree.clear()
        selected_item = None
        for master_uid in self.draft.masters():
            item = self._fault_item(master_uid)
            tree.addTopLevelItem(item)
            self._fault_widgets(item, master_uid)
            if master_uid == current:
                selected_item = item
            for child_uid in self.draft.secondaries(master_uid):
                child = self._fault_item(child_uid)
                item.addChild(child)
                self._fault_widgets(child, child_uid)
                if child_uid == current:
                    selected_item = child
            item.setExpanded(True)
        if selected_item is not None:
            tree.setCurrentItem(selected_item)

    def _fault_item(self, uid):
        element = self.draft.element(uid)
        item = QTreeWidgetItem([element.name, "", ""])
        item.setData(0, ROLE, uid)
        if self.draft.shares_group(uid):
            item.setToolTip(0, "This fault shares its GemPy group with other faults (kept by the migration); "
                               "split it in TectoniQ-3D (Own group).")
        return item

    def _fault_widgets(self, item, uid):
        combo = QComboBox()
        combo.addItems(list(db.KINEMATICS_OPTIONS))
        combo.setCurrentText(self.draft.kinematics.get(uid) or db.KINEMATICS_OPTIONS[0])
        combo.currentTextChanged.connect(lambda text, fault=uid: self._edit(self.draft.set_kinematics, fault, text))
        self.tree_faults.setItemWidget(item, 1, combo)
        self.tree_faults.setItemWidget(item, 2, _color_button(self.draft.fault_color(uid),
                                                              lambda _=False, fault=uid: self._pick_fault_color(fault)))

    @staticmethod
    def _selected_uid(table):
        rows = table.selectionModel().selectedRows() if table.selectionModel() else []
        if not rows:
            return None
        item = table.item(rows[0].row(), 0)
        return item.data(ROLE) if item is not None else None

    def _selected_fault_uid(self):
        item = self.tree_faults.currentItem()
        return item.data(0, ROLE) if item is not None else None

    # ---- edits ------------------------------------------------------------------------------
    def _edit(self, method, *args, select=None, refresh=False):
        """Apply one draft edit; a refused edit restores the draft and says why."""
        if self._updating:
            return None
        before = self.draft.state()
        try:
            result = method(*args)
        except DraftError as exc:
            self.draft.restore(before)
            self.lbl_status.setText(str(exc))
            self._schedule_refresh()
            return None
        self._dirty = True
        self.lbl_status.setText("")
        if refresh:
            self._schedule_refresh(select or (result if isinstance(result, str) else None))
        return result

    def _schedule_refresh(self, select=None):
        """Rebuild the lists after the current signal returns (a cell widget may be the sender)."""
        QTimer.singleShot(0, lambda: self._refresh(select=select))

    def _linked(self, uid):
        """``{feature type: count}`` of what is linked to a saved object."""
        if not self._feature_lookup or not uid:
            return {}
        try:
            return {kind: len(items) for kind, items in (self._feature_lookup(uid) or {}).items() if items}
        except Exception:
            return {}

    @staticmethod
    def _count_text(linked):
        return ", ".join(f"{count} {KIND_LABELS.get(kind, kind)}" for kind, count in linked.items())

    def _confirm_rename(self, uid, old, new):
        linked = self._linked(uid) if uid in self._saved_uids() else {}
        if not linked:
            return True
        return self._ask("Rename", f"'{old}' has {self._count_text(linked)}. At Apply their names become '{new}'. "
                                   "Rename?")

    def _refuse_linked_removal(self, uid, name):
        linked = self._linked(uid) if uid in self._saved_uids() else {}
        if not linked:
            return False
        self._warn("Remove", f"'{name}' cannot be removed: it has {self._count_text(linked)}. Delete them, or move "
                             "them to another object (TectoniQ-3D: Objects tab, 'Move to another database entry'), "
                             "then remove it.")
        return True

    def _saved_uids(self):
        uids = {item.uid for item in self._saved.horizons}
        uids.update(unit.uid for unit in self._saved.all_units())
        uids.update(element.uid for element in self._saved.schema.elements)
        return uids

    # horizons
    def _add_horizon(self):
        name = self._ask_text("New horizon", "Horizon name:")
        if name:
            self._edit(self.draft.add_horizon, name, refresh=True)

    def _rename_horizon(self):
        uid = self._selected_uid(self.table_horizons)
        horizon = self.draft.horizon(uid) if uid else None
        if horizon is None:
            return
        name = self._ask_text("Rename horizon", "New name:", horizon.name)
        if name and name != horizon.name and self._confirm_rename(uid, horizon.name, name):
            self._edit(self.draft.rename_horizon, uid, name, select=uid, refresh=True)

    def _remove_horizon(self):
        uid = self._selected_uid(self.table_horizons)
        horizon = self.draft.horizon(uid) if uid else None
        if horizon is None or self._refuse_linked_removal(uid, horizon.name):
            return
        cleared = self._edit(self.draft.remove_horizon, uid, refresh=True)
        if cleared:
            self.lbl_status.setText("Units that lost their bottom horizon: " + ", ".join(cleared))

    def _move_horizon(self, step):
        uid = self._selected_uid(self.table_horizons)
        if uid:
            self._edit(self.draft.move_horizon, uid, step, select=uid, refresh=True)

    def _pick_horizon_color(self, uid):
        color = self._ask_color(self.draft.horizon(uid).color)
        if color:
            self._edit(self.draft.set_horizon_style, uid, color, None, select=uid, refresh=True)

    # units
    def _add_unit(self):
        name = self._ask_text("New unit", "Unit name:")
        if name:
            self._edit(self.draft.add_unit, name, refresh=True)

    def _rename_unit(self):
        uid = self._selected_uid(self.table_units)
        unit = self.draft.unit(uid) if uid else None
        if unit is None:
            return
        name = self._ask_text("Rename unit", "New name:", unit.name)
        if name and name != unit.name and self._confirm_rename(uid, unit.name, name):
            self._edit(self.draft.rename_unit, uid, name, select=uid, refresh=True)

    def _remove_unit(self):
        uid = self._selected_uid(self.table_units)
        unit = self.draft.unit(uid) if uid else None
        if unit is None or self._refuse_linked_removal(uid, unit.name):
            return
        self._edit(self.draft.remove_unit, uid, refresh=True)

    def _move_unit(self, step):
        uid = self._selected_uid(self.table_units)
        if uid:
            self._edit(self.draft.move_unit, uid, step, select=uid, refresh=True)

    def _pick_unit_color(self, uid):
        color = self._ask_color(self.draft.unit(uid).color or db.DEFAULT_UNIT_COLOR)
        if color:
            self._edit(self.draft.set_unit_field, uid, "color", color, select=uid, refresh=True)

    def _unit_item_changed(self, item):
        if self._updating or item.column() < 3:
            return
        uid_item = self.table_units.item(item.row(), 0)
        if uid_item is None:
            return
        field = {3: "age_notes", 4: "average_thickness", 5: "velocity_v0", 6: "velocity_k"}[item.column()]
        self._edit(self.draft.set_unit_field, uid_item.data(ROLE), field, item.text())

    # faults
    def _add_master(self):
        name = self._ask_text("New master fault", "Fault name:")
        if name:
            self._edit(self.draft.add_fault, name, None, refresh=True)

    def _add_secondary(self):
        uid = self._selected_fault_uid()
        if not uid:
            self.lbl_status.setText("Select the master fault first.")
            return
        master = self.draft.parent_of(uid) or uid
        name = self._ask_text("New secondary fault", f"Secondary fault of '{self.draft.element(master).name}':")
        if name:
            self._edit(self.draft.add_fault, name, master, refresh=True)

    def _rename_fault(self):
        uid = self._selected_fault_uid()
        element = self.draft.element(uid) if uid else None
        if element is None:
            return
        name = self._ask_text("Rename fault", "New name:", element.name)
        if name and name != element.name and self._confirm_rename(uid, element.name, name):
            self._edit(self.draft.rename_fault, uid, name, select=uid, refresh=True)

    def _remove_fault(self):
        uid = self._selected_fault_uid()
        element = self.draft.element(uid) if uid else None
        if element is None or self._refuse_linked_removal(uid, element.name):
            return
        children = self.draft.secondaries(uid)
        if children and not self._ask("Remove", f"'{element.name}' has {len(children)} secondary fault(s): "
                                                "they become master faults. Remove it?"):
            return
        self._edit(self.draft.remove_fault, uid, refresh=True)

    def _make_master(self):
        uid = self._selected_fault_uid()
        if uid and self.draft.parent_of(uid):
            self._edit(self.draft.make_master, uid, select=uid, refresh=True)

    def _move_fault(self, step):
        uid = self._selected_fault_uid()
        if uid:
            self._edit(self.draft.move_fault, uid, step, select=uid, refresh=True)

    def _pick_fault_color(self, uid):
        color = self._ask_color(self.draft.fault_color(uid))
        if color:
            self._edit(self.draft.set_fault_color, uid, color, select=uid, refresh=True)

    # ---- apply ------------------------------------------------------------------------------
    def apply(self):
        if not self._writable or self._apply_handler is None:
            return False
        database = self.draft.to_database()
        renames = self.draft.renames_against(self._saved)
        error = self._apply_handler(database, renames)
        if error:
            self._warn("Define Database", error)
            if error.startswith("The database was saved"):
                self._saved = db.canonical_database(database)
                self._dirty = False
            return False
        self._saved = db.canonical_database(database)
        self.draft = DatabaseDraft(self._saved)
        self._dirty = False
        self.lbl_status.setText("Saved.")
        self._refresh()
        return True

    def _apply_and_close(self):
        if not self._dirty or self.apply():
            self.accept()

    def reject(self):
        if self._dirty and not self._ask("Define Database", "Drop the changes that were not applied?"):
            return
        super().reject()
