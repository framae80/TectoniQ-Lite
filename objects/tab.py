# -*- coding: utf-8 -*-
"""Objects tab of TectoniQ-Lite: the lines and dips of the workspace by database object.

A light port of the Objects tab of TectoniQ-3D (``objects/service.py``, ``objects/dips_tree.py``):
the Horizons, Faults, Generic lines and Dips lists, the 2D visibility of objects and lines,
and one selection shared by the Objects tab, the section window and the QGIS map
(``selection/manager.py``, copied from TectoniQ-3D).  Selected lines are drawn in magenta in
the section and selected on the map (QGIS highlight); selected dips are selected on the map.

The visibility flags use the keys of TectoniQ-3D (``"<type>:<name>"`` for an object,
``"line:<FeatureUID>"`` for one line) in ``object_visibility`` of ``workspace_config.json``;
TectoniQ-Lite changes only their ``"2d"`` value.  QGIS/PyQt only.
"""
from PyQt5.QtCore import QItemSelectionModel, Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qgis.core import QgsExpression, QgsFeatureRequest

from ..selection.manager import manager_for, publish as publish_selection
from ..workspace import database as db
from ..workspace.geology import OBJECT_UID_FIELD, fault_entries

TREE_ROW_ROLE = Qt.UserRole
LINE_VISIBILITY_PREFIX = "line:"
UNLINKED_GROUP = "__not_in_database__"
DIP_TAG_PREFIX = "[TQ_DIP:"


def _clean(value):
    return " ".join(str(value or "").strip().split())


class ObjectChoiceDialog(QDialog):
    """Choose a database entry (``entries``: ``(uid, name)`` or ``(uid, name, level)``)."""

    def __init__(self, parent=None, title="", prompt="", entries=(), current_uid="", none_label=""):
        super().__init__(parent)
        self.setWindowTitle(title or "Database entry")
        layout = QFormLayout(self)
        if prompt:
            label = QLabel(prompt, self)
            label.setWordWrap(True)
            layout.addRow(label)
        self.combo = QComboBox(self)
        if none_label:
            self.combo.addItem(none_label, "")
        for entry in entries:
            level = entry[2] if len(entry) > 2 else 0
            self.combo.addItem(("    " * int(level or 0)) + str(entry[1]), entry[0])
        index = self.combo.findData(current_uid) if current_uid else -1
        if index >= 0:
            self.combo.setCurrentIndex(index)
        layout.addRow("Entry:", self.combo)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def choice(self):
        index = self.combo.currentIndex()
        return str(self.combo.itemData(index) or ""), _clean(self.combo.itemText(index))


class ObjectsTabMixin:
    # ---- visibility (keys of TectoniQ-3D) ---------------------------------------------------
    def _visibility_map(self):
        state = getattr(self, "object_visibility", None)
        if not isinstance(state, dict):
            state = self.object_visibility = {}
        return state

    @staticmethod
    def _object_name_from_feature(feat):
        names = feat.fields().names()

        def text(field):
            return str(feat[field] or "").strip() if field in names else ""

        if text("Type").upper() == "H":
            return text("Horizon") or text("Name")
        return text("Name") or text("Horizon")

    @staticmethod
    def _object_key(feature_type, object_name):
        feature_type = str(feature_type or "").strip().upper()
        name = str(object_name or "").strip()
        return f"{feature_type}:{name.casefold()}" if feature_type and name else ""

    def _object_visibility_state(self, feature_type, object_name):
        key = self._object_key(feature_type, object_name)
        if not key:
            return {"2d": True, "3d": True}
        state = self._visibility_map().setdefault(key, {})
        state["2d"] = bool(state.get("2d", True))
        state["3d"] = bool(state.get("3d", True))
        return state

    def is_object_visible_2d(self, feature_type, object_name):
        return self._object_visibility_state(feature_type, object_name).get("2d", True)

    @staticmethod
    def _line_visibility_key(feature_uid):
        uid = str(feature_uid or "").strip()
        return f"{LINE_VISIBILITY_PREFIX}{uid}" if uid else ""

    def is_line_visible(self, feature_uid, axis="2d"):
        key = self._line_visibility_key(feature_uid)
        state = self._visibility_map().get(key) if key else None
        return True if not isinstance(state, dict) else bool(state.get(axis, True))

    def set_line_visibility(self, feature_uid, axis, visible):
        """Set one per-line flag (only hidden lines keep an entry); True when it changed."""
        key = self._line_visibility_key(feature_uid)
        if not key:
            return False
        state = dict(self._visibility_map().get(key) or {})
        if bool(state.get(axis, True)) == bool(visible):
            return False
        state[axis] = bool(visible)
        if state.get("2d", True) and state.get("3d", True):
            self._visibility_map().pop(key, None)
        else:
            self._visibility_map()[key] = {"2d": bool(state.get("2d", True)), "3d": bool(state.get("3d", True))}
        return True

    def is_feature_visible_2d(self, feat):
        """False when the line's object or the line itself is hidden in 2D (as TectoniQ-3D)."""
        name = self._object_name_from_feature(feat)
        if name and not self.is_object_visible_2d(feat["Type"], name):
            return False
        index = feat.fields().indexFromName("FeatureUID")
        return True if index < 0 else self.is_line_visible(feat.attribute(index), "2d")

    def _after_visibility_change(self):
        self.render_existing_features()
        if hasattr(self, "mark_workspace_dirty"):
            self.mark_workspace_dirty()

    # ---- the tab ------------------------------------------------------------------------------
    def setup_tab_objects(self):
        layout = QVBoxLayout()
        self.lbl_objects_summary = QLabel("No workspace open.")
        self.lbl_objects_summary.setWordWrap(True)
        layout.addWidget(self.lbl_objects_summary)
        self.tabs_objects = QTabWidget()
        self.tree_objects_horizons = self._new_objects_tree(["Horizon / polyline", "Polylines / section", "2D"], "H")
        self.tree_objects_faults = self._new_objects_tree(["Fault / polyline", "Polylines / section", "2D"], "F")
        self.tree_objects_generic = self._new_objects_tree(["Section", "Description", "2D"], "L")
        self.tree_objects_dips = self._new_objects_tree(["Unit / fault / dip", "Type / source", "Azimuth", "Dip", "Z"], "D")
        for tree, title in ((self.tree_objects_horizons, "Horizons"), (self.tree_objects_faults, "Faults"),
                            (self.tree_objects_generic, "Generic lines"), (self.tree_objects_dips, "Dips")):
            self.tabs_objects.addTab(tree, title)
        layout.addWidget(self.tabs_objects)
        row = QHBoxLayout()
        btn_zoom = QPushButton("Zoom Map to Selection")
        btn_zoom.clicked.connect(lambda _checked=False: self.zoom_map_to_selection())
        btn_clear = QPushButton("Clear Selection")
        btn_clear.clicked.connect(lambda _checked=False: self.clear_selection_everywhere("objects"))
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(lambda _checked=False: self.refresh_objects_tab())
        for button in (btn_zoom, btn_clear, btn_refresh):
            row.addWidget(button)
        layout.addLayout(row)
        hint = QLabel("Select a row to select its lines in the section window and on the map (and the "
                      "other way round). Ctrl+click in the section adds lines. Right click for more.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #5c6b78;")
        layout.addWidget(hint)
        self.tab_objects.setLayout(layout)
        manager_for(self)

    def _new_objects_tree(self, headers, feature_type):
        tree = QTreeWidget()
        tree.setColumnCount(len(headers))
        tree.setHeaderLabels(headers)
        tree.setProperty("objects_feature_type", feature_type)
        tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        tree.setUniformRowHeights(True)
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, len(headers)):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        tree.customContextMenuRequested.connect(lambda pos, t=tree: self._show_objects_context_menu(t, pos))
        tree.itemSelectionChanged.connect(lambda t=tree: self._on_objects_selection_changed(t))
        tree.itemChanged.connect(self._on_objects_item_changed)
        return tree

    def _line_trees(self):
        return [tree for tree in (getattr(self, "tree_objects_horizons", None), getattr(self, "tree_objects_faults", None),
                                  getattr(self, "tree_objects_generic", None)) if tree is not None]

    def _all_object_trees(self):
        trees = self._line_trees()
        if getattr(self, "tree_objects_dips", None) is not None:
            trees.append(self.tree_objects_dips)
        return trees

    # ---- rows ---------------------------------------------------------------------------------
    def _database_line_labels(self):
        """``{uid: (type, name, master name)}`` of the horizons and faults of the loaded database."""
        database = self.workspace_database()
        labels = {item.uid: ("H", _clean(item.name), "") for item in database.horizons if _clean(item.name)}
        faults = {item.uid: item for item in database.faults()}
        for item in faults.values():
            master = faults.get(item.parent_element_uid or "")
            labels[item.uid] = ("F", _clean(item.name), _clean(master.name) if master is not None else _clean(item.name))
        return labels

    def _collect_object_groups(self):
        """``{"H": [group], "F": [group], "L": [line]}`` from the map copies (every line has one)."""
        labels = self._database_line_labels()
        groups = {"H": {}, "F": {}}
        generic = []
        names = ("Type", "Horizon", "Name", "Section", "FeatureUID", OBJECT_UID_FIELD, "Desc")
        for layer in self._iter_digitized_map_layers():
            indexes = [layer.fields().indexFromName(name) for name in names]
            request = QgsFeatureRequest()
            request.setFlags(QgsFeatureRequest.NoGeometry)
            request.setSubsetOfAttributes([index for index in indexes if index >= 0])
            i_type, i_horizon, i_name, i_section, i_uid, i_object, i_desc = indexes
            for feat in layer.getFeatures(request):
                attrs = feat.attributes()

                def text(index, attrs=attrs):
                    value = attrs[index] if index >= 0 else None
                    return "" if value is None or str(value) == "NULL" else str(value).strip()

                feat_type = text(i_type).upper()
                if feat_type not in ("H", "F", "L"):
                    continue
                line = {"row_kind": "line", "feature_type": feat_type, "feature_uid": text(i_uid),
                        "section": text(i_section), "desc": text(i_desc)}
                if not line["feature_uid"]:
                    continue
                if feat_type == "L":
                    line.update({"name": "", "object_uid": "", "group_id": ""})
                    generic.append(line)
                    continue
                line_name = (text(i_horizon) or text(i_name)) if feat_type == "H" else (text(i_name) or text(i_horizon))
                object_uid = text(i_object)
                label = labels.get(object_uid) if object_uid else None
                if label is not None and label[0] == feat_type:
                    name, system, missing = label[1], label[2], False
                else:
                    name, system, missing = line_name, "", bool(object_uid)
                group_id = f"{feat_type}:{object_uid}" if object_uid else f"{feat_type}:{UNLINKED_GROUP}"
                group = groups[feat_type].get(group_id)
                if group is None:
                    group = groups[feat_type][group_id] = {
                        "row_kind": "object", "id": group_id, "feature_type": feat_type, "object_uid": object_uid,
                        "key": self._object_key(feat_type, name) if object_uid else "",
                        "name": name if object_uid else "", "system": system, "missing": missing,
                        "unlinked": not object_uid, "lines": []}
                line.update({"name": line_name, "object_uid": object_uid, "group_id": group_id})
                group["lines"].append(line)

        def line_order(line):
            return (not line["section"], line["section"].casefold(), line["feature_uid"])

        result = {}
        for feat_type, by_id in groups.items():
            rows = sorted(by_id.values(), key=lambda g: (g["unlinked"], g["name"].casefold(), g["id"]))
            for group in rows:
                group["lines"].sort(key=line_order)
            result[feat_type] = rows
        result["L"] = sorted(generic, key=line_order)
        return result

    def _collect_dip_groups(self):
        """Dips grouped by their unit or fault (units first, database order), then the unlinked dips."""
        layer = getattr(self, "layer_dip", None)
        if layer is None or not layer.isValid():
            return []
        database = self.workspace_database()
        entries = [(u.uid, _clean(u.name), "Unit") for u in database.units if _clean(u.name)]
        entries += [(uid, name, "Fault") for uid, name, _level in fault_entries(database)]
        known = {uid: (name, kind) for uid, name, kind in entries}
        by_uid, unlinked = {}, []
        for feat in layer.getFeatures():
            names = feat.fields().names()

            def value(field, feat=feat, names=names):
                raw = feat[field] if field in names else None
                return None if raw is None or str(raw) == "NULL" else raw

            desc = str(value("Desc") or "")
            source = "map"
            if desc.startswith(DIP_TAG_PREFIX) and "]" in desc:
                parts = desc[len(DIP_TAG_PREFIX):desc.index("]")].split(":", 1)
                source = parts[1] if len(parts) > 1 and parts[0] == "section" and parts[1] else parts[0] or "map"
            row = {"row_kind": "dip", "dip_uid": str(value("DipUID") or ""), "object_uid": str(value(OBJECT_UID_FIELD) or ""),
                   "formation": str(value("Formation") or ""), "source": source, "azimuth": value("Azimuth"),
                   "dip": value("Dip"), "z": value("Z")}
            if not row["dip_uid"]:
                continue
            if row["object_uid"] in known:
                by_uid.setdefault(row["object_uid"], []).append(row)
            else:
                unlinked.append(row)
        groups = [{"row_kind": "dip_group", "id": uid, "name": name, "kind": kind, "dips": by_uid[uid]}
                  for uid, name, kind in entries if by_uid.get(uid)]
        if unlinked:
            groups.append({"row_kind": "dip_group", "id": UNLINKED_GROUP, "name": "", "kind": "", "dips": unlinked})
        return groups

    # ---- filling the trees -------------------------------------------------------------------
    @staticmethod
    def _set_check(item, column, visible):
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(column, Qt.Checked if visible else Qt.Unchecked)

    @staticmethod
    def _expanded_ids(tree):
        ids = set()
        for index in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(index)
            if item.isExpanded():
                ids.add((item.data(0, TREE_ROW_ROLE) or {}).get("id"))
        return ids

    def _fill_line_tree(self, tree, groups):
        expanded = self._expanded_ids(tree)
        tree.clear()
        italic = QFont()
        italic.setItalic(True)
        for group in groups:
            item = QTreeWidgetItem()
            count = len(group["lines"])
            if group["unlinked"]:
                item.setText(0, "Not in the database")
                item.setFont(0, italic)
                item.setToolTip(0, "Lines linked to no database object. Right click: Move to another database entry...")
            else:
                item.setText(0, group["name"])
                tips = []
                if group["feature_type"] == "F" and group["system"]:
                    tips.append(f"Fault system: {group['system']}")
                if group["missing"]:
                    tips.append(f"This object is not in the database (ObjectUID {group['object_uid']})")
                item.setToolTip(0, "\n".join(tips))
            item.setText(1, "1 polyline" if count == 1 else f"{count} polylines")
            item.setData(0, TREE_ROW_ROLE, {k: v for k, v in group.items() if k != "lines"})
            if group["key"]:
                self._set_check(item, 2, self._object_visibility_state(group["feature_type"], group["name"]).get("2d", True))
            tree.addTopLevelItem(item)
            for line in group["lines"]:
                child = QTreeWidgetItem()
                child.setText(0, (line["name"] or "(no name)") if group["unlinked"] else "Polyline")
                child.setText(1, line["section"] or "map")
                child.setToolTip(0, f"FeatureUID: {line['feature_uid']}" + (f"\n{line['desc']}" if line["desc"] else ""))
                child.setData(0, TREE_ROW_ROLE, dict(line))
                self._set_check(child, 2, self.is_line_visible(line["feature_uid"]))
                item.addChild(child)
            if group["id"] in expanded:
                item.setExpanded(True)

    def _fill_generic_tree(self, tree, lines):
        tree.clear()
        for line in lines:
            item = QTreeWidgetItem([line["section"] or "map", line["desc"]])
            item.setToolTip(0, f"FeatureUID: {line['feature_uid']}")
            item.setData(0, TREE_ROW_ROLE, dict(line))
            self._set_check(item, 2, self.is_line_visible(line["feature_uid"]))
            tree.addTopLevelItem(item)

    def _fill_dip_tree(self, tree, groups):
        expanded = self._expanded_ids(tree)
        tree.clear()
        italic = QFont()
        italic.setItalic(True)

        def number(value, digits):
            try:
                return f"{float(value):.{digits}f}"
            except (TypeError, ValueError):
                return ""

        for group in groups:
            item = QTreeWidgetItem()
            if group["id"] == UNLINKED_GROUP:
                item.setText(0, "Unlinked")
                item.setFont(0, italic)
                item.setToolTip(0, "Dips with no ObjectUID, or one that is no longer in the database. "
                                   "Right click: Move to another database entry...")
            else:
                item.setText(0, group["name"])
                item.setText(1, group["kind"])
            item.setText(2, f"{len(group['dips'])} dip(s)")
            item.setData(0, TREE_ROW_ROLE, {"row_kind": "dip_group", "id": group["id"], "name": group["name"]})
            tree.addTopLevelItem(item)
            for dip in group["dips"]:
                child = QTreeWidgetItem([dip["formation"] if group["id"] == UNLINKED_GROUP else "Dip", dip["source"],
                                         number(dip["azimuth"], 1), number(dip["dip"], 1), number(dip["z"], 1)])
                child.setToolTip(0, f"DipUID: {dip['dip_uid']}")
                child.setData(0, TREE_ROW_ROLE, dict(dip))
                item.addChild(child)
            if group["id"] in expanded:
                item.setExpanded(True)

    def refresh_objects_tab(self, *_args):
        """Rebuild the lists from the layers, keep expanded rows, show the current selection again."""
        if getattr(self, "tree_objects_horizons", None) is None:
            return
        self._objects_ui_updating = True
        trees = self._all_object_trees()
        blocked = [(tree, tree.blockSignals(True)) for tree in trees]
        try:
            if not getattr(self, "workspace_path", ""):
                for tree in trees:
                    tree.clear()
                self.lbl_objects_summary.setText("No workspace open.")
                return
            groups = self._collect_object_groups()
            dips = self._collect_dip_groups()
            self._fill_line_tree(self.tree_objects_horizons, groups["H"])
            self._fill_line_tree(self.tree_objects_faults, groups["F"])
            self._fill_generic_tree(self.tree_objects_generic, groups["L"])
            self._fill_dip_tree(self.tree_objects_dips, dips)
            n_h = sum(len(g["lines"]) for g in groups["H"])
            n_f = sum(len(g["lines"]) for g in groups["F"])
            n_d = sum(len(g["dips"]) for g in dips)
            unlinked_d = sum(len(g["dips"]) for g in dips if g["id"] == UNLINKED_GROUP)
            self.lbl_objects_summary.setText(
                f"{len(groups['H'])} horizon(s) with {n_h} polyline(s), {len(groups['F'])} fault(s) with {n_f} "
                f"polyline(s), {len(groups['L'])} generic line(s), {n_d} dip(s)"
                + (f" ({unlinked_d} unlinked)" if unlinked_d else "") + ".")
            self.tabs_objects.setTabText(3, f"Dips ({n_d})")
        finally:
            for tree, was_blocked in blocked:
                tree.blockSignals(was_blocked)
            self._objects_ui_updating = False
        manager = manager_for(self, create=False)
        if manager is not None:
            self.apply_selection_to_objects_tab(manager.selection(), "refresh")

    def schedule_objects_tab_refresh(self, *_args):
        timer = getattr(self, "_objects_refresh_timer", None)
        if timer is None:
            timer = self._objects_refresh_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(200)
            timer.timeout.connect(self.refresh_objects_tab)
        timer.start()

    def _bind_objects_refresh_events(self):
        """Refresh the lists after any commit of the line and dip layers (also QGIS edits)."""
        bound = self.__dict__.setdefault("_objects_refresh_bound", {})
        for attr in ("layer_horizons_map", "layer_faults_map", "layer_dip"):
            layer = getattr(self, attr, None)
            if layer is None or not layer.isValid() or bound.get(layer.id()) is layer:
                continue
            layer.afterCommitChanges.connect(self.schedule_objects_tab_refresh)
            self.track_layer_connection(layer.afterCommitChanges, self.schedule_objects_tab_refresh)
            bound[layer.id()] = layer

    # ---- visibility check boxes --------------------------------------------------------------
    def _on_objects_item_changed(self, item, column):
        if getattr(self, "_objects_ui_updating", False) or item is None or column != 2:
            return
        data = item.data(0, TREE_ROW_ROLE) or {}
        visible = item.checkState(2) == Qt.Checked
        if data.get("row_kind") == "object":
            if not data.get("key"):
                return
            state = self._visibility_map().setdefault(data["key"], {"2d": True, "3d": True})
            if bool(state.get("2d", True)) == visible:
                return
            state["2d"] = visible
        elif data.get("row_kind") == "line":
            if not self.set_line_visibility(data.get("feature_uid"), "2d", visible):
                return
        else:
            return
        self._after_visibility_change()

    def _set_selected_rows_visibility(self, tree, visible):
        changed = False
        self._objects_ui_updating = True
        try:
            for item in tree.selectedItems():
                data = item.data(0, TREE_ROW_ROLE) or {}
                if data.get("row_kind") == "object" and data.get("key"):
                    state = self._visibility_map().setdefault(data["key"], {"2d": True, "3d": True})
                    changed = changed or bool(state.get("2d", True)) != visible
                    state["2d"] = visible
                elif data.get("row_kind") == "line":
                    changed = self.set_line_visibility(data.get("feature_uid"), "2d", visible) or changed
                else:
                    continue
                self._set_check(item, 2, visible)
        finally:
            self._objects_ui_updating = False
        if changed:
            self._after_visibility_change()

    # ---- selection: the Objects tab ------------------------------------------------------------
    def _tree_selection(self, tree):
        """``(groups, lines)`` of the selected rows of a line tree (an object row gives all its lines)."""
        groups, lines, seen = [], [], set()
        if tree is None:
            return groups, lines
        for item in tree.selectedItems():
            data = item.data(0, TREE_ROW_ROLE) or {}
            rows = []
            if data.get("row_kind") == "object":
                groups.append(data)
                rows = [item.child(i).data(0, TREE_ROW_ROLE) or {} for i in range(item.childCount())]
            elif data.get("row_kind") == "line":
                rows = [data]
            for row in rows:
                uid = row.get("feature_uid")
                if uid and uid not in seen:
                    seen.add(uid)
                    lines.append(dict(row))
        return groups, lines

    def _dip_tree_selection(self):
        """``(groups, dips)`` of the selected rows of the Dips list (a group row gives all its dips)."""
        tree = getattr(self, "tree_objects_dips", None)
        groups, dips, seen = [], [], set()
        if tree is None:
            return groups, dips
        for item in tree.selectedItems():
            data = item.data(0, TREE_ROW_ROLE) or {}
            rows = []
            if data.get("row_kind") == "dip_group":
                groups.append(data)
                rows = [item.child(i).data(0, TREE_ROW_ROLE) or {} for i in range(item.childCount())]
            elif data.get("row_kind") == "dip":
                rows = [data]
            for row in rows:
                if row.get("dip_uid") and row["dip_uid"] not in seen:
                    seen.add(row["dip_uid"])
                    dips.append(dict(row))
        return groups, dips

    def _on_objects_selection_changed(self, tree):
        if getattr(self, "_objects_ui_updating", False):
            return
        if tree is getattr(self, "tree_objects_dips", None):
            keys = sorted(dip["dip_uid"] for dip in self._dip_tree_selection()[1])
            publish_selection(self, (), "objects", other=("dip", keys) if keys else None)
            return
        items = []
        for current in self._line_trees():
            items.extend((line["feature_type"], line["feature_uid"]) for line in self._tree_selection(current)[1])
        publish_selection(self, items, "objects")

    def apply_selection_to_objects_tab(self, items, source):
        """Listener: select the rows of the selected lines (or dips) and expand their groups."""
        if getattr(self, "tree_objects_horizons", None) is None:
            return
        wanted = {uid for _type, uid in items}
        manager = manager_for(self, create=False)
        other = manager.other() if manager is not None else None
        dips = set(other[1]) if other is not None and other[0] == "dip" else set()
        self._objects_ui_updating = True
        trees = self._all_object_trees()
        blocked = [(tree, tree.blockSignals(True)) for tree in trees]
        try:
            for tree in trees:
                field, keys = ("dip_uid", dips) if tree is self.tree_objects_dips else ("feature_uid", wanted)
                tree.clearSelection()
                first = None
                iterator = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
                while iterator:
                    item = iterator.pop(0)
                    iterator[0:0] = [item.child(i) for i in range(item.childCount())]
                    data = item.data(0, TREE_ROW_ROLE) or {}
                    if data.get(field) and data[field] in keys:
                        item.setSelected(True)
                        if item.parent() is not None:
                            item.parent().setExpanded(True)
                        first = first or item
                if first is not None:
                    tree.scrollToItem(first)
        finally:
            for tree, was_blocked in blocked:
                tree.blockSignals(was_blocked)
            self._objects_ui_updating = False

    def clear_selection_everywhere(self, source):
        manager = manager_for(self, create=False)
        if manager is not None:
            manager.clear(source)

    # ---- selection: the section window -----------------------------------------------------------
    def _line_sections(self, feature_uids):
        """``{uid: section}`` of the section copies of ``feature_uids`` (map-only lines are absent)."""
        if not feature_uids:
            return {}
        expression = '"FeatureUID" IN ({})'.format(", ".join(QgsExpression.quotedValue(uid) for uid in feature_uids))
        sections = {}
        for layer in self._iter_digitized_section_layers():
            i_uid, i_section = layer.fields().indexFromName("FeatureUID"), layer.fields().indexFromName("Section")
            if i_uid < 0 or i_section < 0:
                continue
            request = QgsFeatureRequest().setFilterExpression(expression)
            request.setFlags(QgsFeatureRequest.NoGeometry)
            request.setSubsetOfAttributes([i_uid, i_section])
            for feature in layer.getFeatures(request):
                attrs = feature.attributes()
                sections[str(attrs[i_uid] or "")] = str(attrs[i_section] or "")
        return sections

    def _set_section_selection_status(self, text):
        window = getattr(self, "canvas_window", None)
        setter = getattr(window, "set_selection_status", None) if window is not None else None
        if callable(setter):
            setter(text)

    def _publish_section_selection(self):
        """The section changed its own selection: every other view follows."""
        uids = list(getattr(self, "selected_feat_ids", []) or [])
        types = {}
        for layer in self._iter_digitized_section_layers():
            for uid, feature in ((uid, self._find_feature_by_uid(layer, uid)) for uid in uids if uid not in types):
                if feature is not None:
                    types[uid] = str(feature["Type"] or "")
        self._set_section_selection_status("")
        publish_selection(self, [(types.get(uid, ""), uid) for uid in uids], "section")

    def apply_selection_to_section(self, items, source):
        """Listener: the selected lines of the active section are highlighted (magenta); never switches section."""
        if getattr(self, "is_digitizing", False):
            return
        uids = [uid for _type, uid in items]
        active = self.combo_dig_sec.currentText() if hasattr(self, "combo_dig_sec") else ""
        sections = self._line_sections(uids)
        here = [uid for uid in uids if active and sections.get(uid) == active]
        elsewhere = sorted({sections.get(uid) or "" for uid in uids if uid not in here}, key=str.casefold)
        if elsewhere:
            names = ", ".join(name or "the map" for name in elsewhere[:4]) + (", ..." if len(elsewhere) > 4 else "")
            self._set_section_selection_status(f"{len(uids) - len(here)} selected line(s) not in this section: {names}")
        else:
            self._set_section_selection_status("")
        if here == list(getattr(self, "selected_feat_ids", []) or []):
            return
        self.selected_feat_ids = here
        if hasattr(self, "grp_edit"):
            self.grp_edit.setEnabled(bool(here))
        if getattr(self, "canvas_window", None) is not None:
            self.canvas_window.toggle_join_tool(len(here) == 2)
        self.draw_edit_markers()
        self.render_existing_features()

    # ---- selection: the QGIS map -----------------------------------------------------------------
    @staticmethod
    def _feature_ids_for_uids(layer, uids, field="FeatureUID"):
        if not uids or layer is None or layer.fields().indexFromName(field) < 0:
            return []
        request = QgsFeatureRequest().setFilterExpression(
            '"{}" IN ({})'.format(field, ", ".join(QgsExpression.quotedValue(uid) for uid in uids)))
        request.setFlags(QgsFeatureRequest.NoGeometry)
        request.setSubsetOfAttributes([layer.fields().indexFromName(field)])
        return [feature.id() for feature in layer.getFeatures(request)]

    def apply_selection_to_map(self, items, source):
        """Listener: select the map copies of the selected lines, or the selected dips (QGIS highlight)."""
        uids = [uid for _type, uid in items]
        for layer in self._iter_digitized_map_layers():
            if not uids and not layer.selectedFeatureCount():
                continue
            ids = self._feature_ids_for_uids(layer, uids)
            if set(ids) != set(layer.selectedFeatureIds()):
                layer.selectByIds(ids)
        manager = manager_for(self, create=False)
        other = manager.other() if manager is not None else None
        dip_layer = getattr(self, "layer_dip", None)
        if dip_layer is None or not dip_layer.isValid():
            return
        if other is not None and other[0] == "dip":
            dip_layer.selectByIds(self._feature_ids_for_uids(dip_layer, list(other[1]), field="DipUID"))
        elif dip_layer.selectedFeatureCount():
            dip_layer.removeSelection()

    def _bind_line_selection_events(self):
        """Follow the QGIS selection of the line and dip layers (select tools, attribute table)."""
        bound = self.__dict__.setdefault("_bound_line_selection_handlers", {})
        for attr, source in (("layer_horizons_map", "map"), ("layer_faults_map", "map"),
                             ("layer_horizons_section", "section_layer"), ("layer_faults_section", "section_layer"),
                             ("layer_dip", "dip")):
            layer = getattr(self, attr, None)
            if layer is None or not layer.isValid() or bound.get(layer.id()) is layer:
                continue
            def handler(*_args, lyr=layer, src=source, dock=self):
                # never inside the QGIS operation that changed the selection (rollback, edit, delete):
                # the selection is read once that operation is over
                from qgis.PyQt import sip

                if sip.isdeleted(dock):
                    return
                QTimer.singleShot(0, lambda: None if sip.isdeleted(dock) else dock._on_layer_selection_changed(lyr, src))

            layer.selectionChanged.connect(handler)
            self.track_layer_connection(layer.selectionChanged, handler)
            bound[layer.id()] = layer

    def _on_layer_selection_changed(self, layer, source):
        try:
            if layer is None or not layer.isValid():
                return
        except RuntimeError:  # the layer was removed meanwhile
            return
        manager = manager_for(self, create=False)
        if manager is None or manager.is_dispatching():
            return  # a view applying the selection, not the user
        if source == "dip":
            ids = layer.selectedFeatureIds()
            keys = []
            if ids and layer.fields().indexFromName("DipUID") >= 0:
                request = QgsFeatureRequest().setFilterFids(list(ids))
                request.setFlags(QgsFeatureRequest.NoGeometry)
                keys = sorted(str(f["DipUID"] or "") for f in layer.getFeatures(request) if f["DipUID"])
            if keys or (manager.other() or ("",))[0] == "dip":
                publish_selection(self, (), "map", other=("dip", keys) if keys else None)
            return
        layers = self._iter_digitized_map_layers() if source == "map" else [layer]
        items = []
        for current in layers:
            ids = current.selectedFeatureIds()
            i_uid, i_type = current.fields().indexFromName("FeatureUID"), current.fields().indexFromName("Type")
            if not ids or i_uid < 0:
                continue
            request = QgsFeatureRequest().setFilterFids(list(ids))
            request.setFlags(QgsFeatureRequest.NoGeometry)
            for feature in current.getFeatures(request):
                items.append((feature.attribute(i_type) if i_type >= 0 else "", feature.attribute(i_uid)))
        if items or manager.selection():
            publish_selection(self, items, source)

    def zoom_map_to_selection(self):
        """Zoom the QGIS canvas to the selected map lines and dips."""
        layers = [layer for layer in self._iter_digitized_map_layers() + [getattr(self, "layer_dip", None)]
                  if layer is not None and layer.isValid() and layer.selectedFeatureCount()]
        if not layers:
            self.iface.messageBar().pushMessage("Objects", "Nothing selected on the map.", level=0)
            return False
        try:
            canvas = self.iface.mapCanvas()
            try:
                canvas.zoomToSelected(layers)
            except TypeError:
                canvas.zoomToSelected(layers[0])
        except Exception:
            return False
        return True

    # ---- context menus ------------------------------------------------------------------------
    def _show_objects_context_menu(self, tree, pos):
        item = tree.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            tree.clearSelection()
            item.setSelected(True)
        tree.setCurrentItem(item, 0, QItemSelectionModel.NoUpdate)
        if tree is getattr(self, "tree_objects_dips", None):
            self._show_dip_context_menu(tree, pos)
            return
        groups, lines = self._tree_selection(tree)
        if not groups and not lines:
            return
        generic = tree.property("objects_feature_type") == "L"
        menu = QMenu(tree)
        show_action = menu.addAction("Show in 2D (section)")
        hide_action = menu.addAction("Hide in 2D (section)")
        menu.addSeparator()
        zoom_action = menu.addAction("Zoom Map to Selection")
        move_action = menu.addAction("Move to a database entry..." if generic else "Move to another database entry...")
        menu.addSeparator()
        delete_action = menu.addAction(("Delete Selected Objects" if len(groups) > 1 else "Delete Object") if groups
                                       else ("Delete Selected Polylines" if len(lines) > 1 else "Delete Polyline"))
        chosen = menu.exec_(tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen in (show_action, hide_action):
            self._set_selected_rows_visibility(tree, chosen is show_action)
        elif chosen is zoom_action:
            publish_selection(self, [(line["feature_type"], line["feature_uid"]) for line in lines], "objects")
            self.zoom_map_to_selection()
        elif chosen is move_action:
            self.move_lines_to_database_entry_dialog(lines, tree.property("objects_feature_type"), groups)
        elif chosen is delete_action:
            self.delete_lines_from_objects_tab(lines, groups)

    def _show_dip_context_menu(self, tree, pos):
        groups, dips = self._dip_tree_selection()
        if not dips:
            return
        menu = QMenu(tree)
        zoom_action = menu.addAction("Zoom Map to Selection")
        move_action = menu.addAction("Move to another database entry...")
        menu.addSeparator()
        delete_action = menu.addAction("Delete Selected Dips" if len(dips) > 1 else "Delete Dip")
        chosen = menu.exec_(tree.viewport().mapToGlobal(pos))
        if chosen is zoom_action:
            publish_selection(self, (), "objects", other=("dip", [d["dip_uid"] for d in dips]))
            self.zoom_map_to_selection()
        elif chosen is move_action:
            self.move_dips_to_database_entry_dialog(dips, groups)
        elif chosen is delete_action:
            self.delete_dips_from_objects_tab(dips)

    # ---- move to another database entry (as TectoniQ-3D assign_features_to_object) ---------------
    def assign_features_to_object(self, feature_uids, feature_type, target_object_uid):
        """Link lines (H/L/F) or dips (D, DipUID values) to ``target_object_uid``; return the count changed.

        An empty target makes horizon lines generic lines (Type L), and unlinks fault lines and dips.
        Section and map copies get ObjectUID and the name fields together.
        """
        feature_type = str(feature_type or "").strip().upper()
        uids = [str(uid) for uid in feature_uids or [] if str(uid or "").strip()]
        if not uids or feature_type not in ("H", "L", "F", "D"):
            return 0
        target = str(target_object_uid or "").strip()
        database = self.workspace_database()
        name, kind = "", ""
        if target:
            if feature_type in ("F", "D"):
                name = next((_clean(e.name) for e in database.faults() if e.uid == target), "")
                kind = "fault" if name else ""
            if not name and feature_type == "D":
                name = next((_clean(u.name) for u in database.units if u.uid == target), "")
                kind = "unit" if name else ""
            if not name and feature_type in ("H", "L"):
                name = next((_clean(h.name) for h in database.horizons if h.uid == target), "")
            if not name:
                self.iface.messageBar().pushMessage("Objects", "The chosen entry is not in the database.", level=1)
                return 0
        if feature_type == "D":
            values = {OBJECT_UID_FIELD: target, "Formation": name,
                      "Horizon": self._bottom_horizon_for_unit(name) if kind == "unit" else ""}
            layers, key = [getattr(self, "layer_dip", None)], "DipUID"
        else:
            if feature_type == "F":
                values = {OBJECT_UID_FIELD: target, "Name": name}
            elif target:
                values = {OBJECT_UID_FIELD: target, "Name": name, "Horizon": name, "Type": "H"}
            else:
                values = {OBJECT_UID_FIELD: "", "Name": "", "Horizon": "", "Type": "L"}
            map_layer, section_layer = self._digitized_layers_for_type("F" if feature_type == "F" else "H")
            layers, key = [section_layer, map_layer], "FeatureUID"
        found = set()
        for layer in layers:
            if layer is None or not layer.isValid():
                continue
            ids = self._feature_ids_for_uids(layer, uids, field=key)
            if not ids:
                continue
            if layer.isEditable():
                self.iface.messageBar().pushMessage(
                    "Objects", f"The layer '{layer.name()}' is in edit mode: save or discard its edits first.", level=1)
                return 0
            layer.startEditing()
            for fid in ids:
                for field, value in values.items():
                    index = layer.fields().indexFromName(field)
                    if index >= 0:
                        layer.changeAttributeValue(fid, index, value)
            if not layer.commitChanges():
                errors = "; ".join(layer.commitErrors())
                layer.rollBack()
                self.iface.messageBar().pushMessage("Objects", f"Not saved: {errors}", level=2)
                return 0
            request = QgsFeatureRequest().setFilterFids(ids)
            request.setFlags(QgsFeatureRequest.NoGeometry)
            found.update(str(f[key]) for f in layer.getFeatures(request))
        if found:
            self.render_existing_features()
            self.refresh_objects_tab()
        return len(found)

    def move_lines_to_database_entry_dialog(self, lines, feature_type, groups=()):
        uids = list(dict.fromkeys(line["feature_uid"] for line in lines if line.get("feature_uid")))
        if not uids:
            return 0
        feature_type = str(feature_type or "H").strip().upper()
        database = self.workspace_database()
        if feature_type == "F":
            entries, none_label = fault_entries(database), "No object (unlinked fault line)"
        else:
            entries = [(h.uid, _clean(h.name)) for h in database.horizons if _clean(h.name)]
            none_label = "Generic line (not linked, not used in GemPy)"
        current = {str(line.get("object_uid") or "") for line in lines}
        dialog = ObjectChoiceDialog(
            self, "Move to another database entry",
            f"{len(uids)} polyline(s). Choose the database entry they move to; their name becomes the name of that entry.",
            entries, current.pop() if len(current) == 1 else "", none_label)
        if not dialog.exec_():
            return 0
        target, target_name = dialog.choice()
        if groups:
            names = ", ".join(f"'{g['name']}'" if g.get("name") else "Not in the database" for g in groups[:5])
            if QMessageBox.question(self, "Move to another database entry",
                                    f"Move all {len(uids)} polyline(s) of {names} to '{target_name}'?\n\n"
                                    "The database entries they leave are kept.",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return 0
        count = self.assign_features_to_object(uids, "F" if feature_type == "F" else "H", target)
        if count:
            self.iface.messageBar().pushMessage("Objects", f"{count} polyline(s) moved.", level=0)
        return count

    def move_dips_to_database_entry_dialog(self, dips, groups=()):
        uids = [dip["dip_uid"] for dip in dips]
        database = self.workspace_database()
        entries = [(u.uid, f"{_clean(u.name)} (unit)") for u in database.units if _clean(u.name)]
        entries += [(uid, f"{name} (fault)", level) for uid, name, level in fault_entries(database)]
        if not entries:
            self.iface.messageBar().pushMessage("Objects", "The database has no unit or fault.", level=1)
            return 0
        current = {dip.get("object_uid") or "" for dip in dips}
        dialog = ObjectChoiceDialog(self, "Move to another database entry",
                                    f"{len(uids)} dip(s). Choose the unit or fault they belong to.",
                                    entries, current.pop() if len(current) == 1 else "")
        if not dialog.exec_():
            return 0
        target, _name = dialog.choice()
        if groups and QMessageBox.question(self, "Move to another database entry", f"Move {len(uids)} dip(s)?",
                                           QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return 0
        count = self.assign_features_to_object(uids, "D", target)
        if count:
            self.iface.messageBar().pushMessage("Objects", f"{count} dip(s) moved.", level=0)
        return count

    # ---- delete ----------------------------------------------------------------------------------
    def delete_lines_from_objects_tab(self, lines, groups=(), confirm=True):
        uids = list(dict.fromkeys(line["feature_uid"] for line in lines if line.get("feature_uid")))
        if not uids:
            return 0
        if confirm:
            if groups:
                names = ", ".join(f"'{g['name']}'" if g.get("name") else "Not in the database" for g in groups[:5])
                text = (f"Delete all {len(uids)} polyline(s) of {names}?\n\n"
                        "They are removed from the sections and the map. The database entries are kept.")
            else:
                text = f"Delete {len(uids)} polyline(s)?\n\nThey are removed from the sections and the map."
            if QMessageBox.question(self, "Delete", text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) != QMessageBox.Yes:
                return 0
        deleted = [uid for uid in uids if self._delete_feature_pair(uid)]
        for uid in deleted:
            self._visibility_map().pop(self._line_visibility_key(uid), None)
        gone = set(deleted)
        self.selected_feat_ids = [uid for uid in getattr(self, "selected_feat_ids", []) if uid not in gone]
        self.clear_selection_everywhere("objects")
        self.draw_edit_markers()
        self.render_existing_features()
        self.refresh_objects_tab()
        self.iface.messageBar().pushMessage("Objects", f"Deleted {len(deleted)} polyline(s).", level=0)
        return len(deleted)

    def delete_dips_from_objects_tab(self, dips, confirm=True):
        layer = getattr(self, "layer_dip", None)
        uids = [dip["dip_uid"] for dip in dips if dip.get("dip_uid")]
        if layer is None or not layer.isValid() or not uids:
            return 0
        if confirm and QMessageBox.question(self, "Delete", f"Delete {len(uids)} dip(s)?",
                                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return 0
        ids = self._feature_ids_for_uids(layer, uids, field="DipUID")
        if layer.isEditable():
            self.iface.messageBar().pushMessage("Objects", "The dip layer is in edit mode: save or discard first.", level=1)
            return 0
        layer.startEditing()
        layer.deleteFeatures(ids)
        if not layer.commitChanges():
            layer.rollBack()
            self.iface.messageBar().pushMessage("Objects", "The dips were not deleted.", level=2)
            return 0
        self.clear_selection_everywhere("objects")
        self.refresh_objects_tab()
        self.iface.messageBar().pushMessage("Objects", f"Deleted {len(ids)} dip(s).", level=0)
        return len(ids)
