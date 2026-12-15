# -*- coding: utf-8 -*-
"""Export for FaultStudio: one FaultStudio fault per database object, WGS84 points.

Format of the FaultStudio plugin (``faultstudio/T0_class.py``, ``load_from_csv.py``):
``faultId`` integer (FaultStudio builds one fault per id), ``nickname`` the name, ``depth`` in
metres positive up (the map Z of TectoniQ), null value -999999.  A point whose dip, dipDir and
extrusions are all null is a *poor point*; a *rich point* also needs dip, dipDir and the up-dip
and down-dip extrusions.

Every line of an object (section and map lines: their map copies carry the real map Z) and,
for a fault, every dip linked to it (``ObjectUID``) is exported under the same ``faultId``.
Lines not linked to the database (generic lines, unlinked lines) are one fault each.
Dips are exported as poor points; their orientation is written in ``notes``.  To export them
as rich points later, change only :meth:`FaultStudioExportMixin._faultstudio_dip_values`.
"""
import math
import os

from PyQt5.QtCore import Qt, QVariant
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from ..workspace import database as db
from ..workspace.geology import OBJECT_UID_FIELD, fault_entries

NODATA = -999999.0
DIP_TAG_PREFIX = "[TQ_DIP:"


class FaultStudioExportDialog(QDialog):
    def __init__(self, export_items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export for FaultStudio")
        self.resize(620, 460)
        layout = QVBoxLayout(self)
        note = QLabel("Select the objects to export. Each object becomes one FaultStudio fault (integer "
                      "faultId): all its lines, from sections and from the map, and the dips of a fault. "
                      "Points are WGS84; depth = elevation in metres (positive up). Dips are exported as "
                      "poor points, with their strike and dip in 'notes'.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list_features = QListWidget(self)
        self.list_features.setSelectionMode(QAbstractItemView.MultiSelection)
        for export_item in export_items:
            item = QListWidgetItem(export_item["label"])
            item.setData(Qt.UserRole, export_item["feature_key"])
            self.list_features.addItem(item)
        layout.addWidget(self.list_features)
        row = QHBoxLayout()
        select_all, clear = QPushButton("Select All"), QPushButton("Clear")
        select_all.clicked.connect(self.list_features.selectAll)
        clear.clicked.connect(self.list_features.clearSelection)
        row.addWidget(select_all)
        row.addWidget(clear)
        row.addStretch()
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_feature_keys(self):
        return [item.data(Qt.UserRole) for item in self.list_features.selectedItems()]


def _text(feature, field):
    return str(feature[field] or "").strip() if feature.fields().indexFromName(field) >= 0 else ""


def _number(feature, field):
    if feature.fields().indexFromName(field) < 0:
        return None
    try:
        value = float(feature[field])
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


class FaultStudioExportMixin:
    # ---- what can be exported ---------------------------------------------------------------
    def _faultstudio_source_layers(self):
        return [layer for layer in (getattr(self, "layer_faults_map", None), getattr(self, "layer_horizons_map", None))
                if layer is not None and layer.isValid()]

    def _faultstudio_dip_layer(self):
        layer = getattr(self, "layer_dip", None)
        return layer if layer is not None and layer.isValid() else None

    @staticmethod
    def _features_by_uid(layer, uid_field=OBJECT_UID_FIELD):
        """``{ObjectUID: [features]}`` and the features without one."""
        linked, unlinked = {}, []
        if layer is None or layer.fields().indexFromName(uid_field) < 0:
            return linked, list(layer.getFeatures()) if layer is not None else []
        for feature in layer.getFeatures():
            uid = str(feature[uid_field] or "").strip()
            if uid:
                linked.setdefault(uid, []).append(feature)
            else:
                unlinked.append(feature)
        return linked, unlinked

    def _faultstudio_groups(self):
        """Export groups in display order: ``[{key, name, kind, lines: [(layer, feat)], dips: [(layer, feat)]}]``."""
        database = self.workspace_database()
        groups = []
        line_layers = {"F": getattr(self, "layer_faults_map", None), "H": getattr(self, "layer_horizons_map", None)}
        linked = {}
        unlinked = []
        for feature_type, layer in line_layers.items():
            if layer is None or not layer.isValid():
                continue
            by_uid, free = self._features_by_uid(layer)
            for uid, features in by_uid.items():
                linked.setdefault(uid, []).extend((layer, f) for f in features if f.geometry() and not f.geometry().isEmpty())
            unlinked.extend((layer, f) for f in free if f.geometry() and not f.geometry().isEmpty())
        dip_layer = self._faultstudio_dip_layer()
        dips_by_uid = self._features_by_uid(dip_layer)[0] if dip_layer is not None else {}
        objects = [(uid, name, "Fault") for uid, name, _level in fault_entries(database)]
        objects += [(item.uid, db.normalize_name(item.name), "Horizon") for item in database.horizons]
        known = set()
        for uid, name, kind in objects:
            known.add(uid)
            lines = linked.get(uid, [])
            dips = [(dip_layer, f) for f in dips_by_uid.get(uid, [])] if kind == "Fault" else []
            if lines or dips:
                groups.append({"key": f"obj:{uid}", "name": name, "kind": kind, "lines": lines, "dips": dips})
        # lines linked to an object that is no longer in the database, and unlinked lines: one fault each
        for uid, lines in linked.items():
            if uid not in known:
                unlinked.extend(lines)
        for layer, feature in unlinked:
            name = _text(feature, "Name") or _text(feature, "Horizon") or f"Feature {feature.id()}"
            kind = {"F": "Fault", "H": "Horizon", "L": "Generic line"}.get(_text(feature, "Type"), "Line")
            groups.append({"key": f"fid:{layer.id()}:{feature.id()}", "name": name, "kind": f"{kind} (not linked)",
                           "lines": [(layer, feature)], "dips": []})
        return groups

    def get_faultstudio_export_candidates(self):
        items = []
        for group in self._faultstudio_groups():
            sections = sum(1 for _layer, f in group["lines"] if _text(f, "Section"))
            maps = len(group["lines"]) - sections
            parts = [f"{len(group['lines'])} line(s) ({sections} section, {maps} map)"]
            if group["dips"]:
                parts.append(f"{len(group['dips'])} dip(s)")
            items.append({"feature_key": group["key"], "label": f"{group['name']} | {group['kind']} | " + ", ".join(parts)})
        return items

    # ---- point values -------------------------------------------------------------------------
    def _faultstudio_dip_values(self, dip_feature):
        """FaultStudio attributes of a dip point.

        Today a poor point: dip, dipDir and extrusions null (decision 2026-12-04); the orientation
        goes to ``notes``.  To export rich points later, return ``dip`` = Dip, ``dipDir`` =
        Azimuth (dip direction), ``extrudeUD``/``extrudeDD`` (metres along dip) and, if wanted,
        ``typeExtrus``/``extrudeSx``/``extrudeDx`` here.
        """
        dip, azimuth, strike = _number(dip_feature, "Dip"), _number(dip_feature, "Azimuth"), _number(dip_feature, "Strike")
        desc = _text(dip_feature, "Desc")
        if desc.startswith(DIP_TAG_PREFIX) and "]" in desc:
            desc = desc.split("]", 1)[1].strip()
        orientation = " ".join(f"{label} {value:g}" for label, value in (("dip", dip), ("dipDir", azimuth), ("strike", strike))
                               if value is not None)
        notes = f"{orientation} (TectoniQ dip {_text(dip_feature, 'DipUID')})".strip()
        return {"pointType": "poor", "typeExtrus": "", "dip": NODATA, "dipDir": NODATA, "extrudeUD": NODATA,
                "extrudeDD": NODATA, "extrudeDx": NODATA, "extrudeSx": NODATA,
                "notes": f"{notes}; {desc}" if desc else notes}

    @staticmethod
    def _faultstudio_line_values(feature):
        return {"pointType": "poor", "typeExtrus": "", "dip": NODATA, "dipDir": NODATA, "extrudeUD": NODATA,
                "extrudeDD": NODATA, "extrudeDx": NODATA, "extrudeSx": NODATA, "notes": _text(feature, "Desc")}

    # ---- the point layer ------------------------------------------------------------------------
    @staticmethod
    def _faultstudio_fields():
        fields = QgsFields()
        for name, kind, length, precision in (
                ("faultId", QVariant.Int, 10, 0), ("pointId", QVariant.Int, 10, 0),
                ("pointType", QVariant.String, 20, 0), ("typeExtrus", QVariant.String, 40, 0),
                ("lat", QVariant.Double, 20, 8), ("lon", QVariant.Double, 20, 8), ("depth", QVariant.Double, 20, 3),
                ("dip", QVariant.Double, 20, 3), ("dipDir", QVariant.Double, 20, 3),
                ("extrudeUD", QVariant.Double, 20, 3), ("extrudeDD", QVariant.Double, 20, 3),
                ("extrudeDx", QVariant.Double, 20, 3), ("extrudeSx", QVariant.Double, 20, 3),
                ("nickname", QVariant.String, 80, 0), ("srcIdfs", QVariant.String, 40, 0),
                ("notes", QVariant.String, 254, 0)):
            fields.append(QgsField(name, kind, len=length, prec=precision))
        return fields

    def build_faultstudio_point_layer(self, groups):
        """Memory point layer (EPSG:4326) of the given export groups; returns ``(layer, point count)``."""
        layer_out = QgsVectorLayer("Point?crs=EPSG:4326", "FaultStudio_Export", "memory")
        provider = layer_out.dataProvider()
        provider.addAttributes(self._faultstudio_fields())
        layer_out.updateFields()
        dest_crs = QgsCoordinateReferenceSystem("EPSG:4326")
        transforms = {}

        def transform_for(layer):
            source = layer.crs() if layer.crs().isValid() else QgsProject.instance().crs()
            key = source.authid() or source.toWkt()
            if key not in transforms:
                transforms[key] = QgsCoordinateTransform(source, dest_crs, QgsProject.instance())
            return transforms[key]

        out = []

        def add_point(fault_id, point_id, nickname, x_val, y_val, z_val, values, transform):
            wgs = transform.transform(QgsPointXY(x_val, y_val))
            feature = QgsFeature(layer_out.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(wgs))
            z_out = z_val if z_val is not None and math.isfinite(z_val) else NODATA
            attrs = {"faultId": fault_id, "pointId": point_id, "lat": wgs.y(), "lon": wgs.x(), "depth": z_out,
                     "nickname": nickname, "srcIdfs": None}
            attrs.update(values)
            attrs["notes"] = str(attrs.get("notes") or "")[:254]
            for name, value in attrs.items():
                feature.setAttribute(name, value)
            out.append(feature)

        for fault_id, group in enumerate(groups, start=1):
            point_id = 0
            lines = sorted(group["lines"], key=lambda item: (0 if _text(item[1], "Section") else 1,
                                                              _text(item[1], "Section").casefold(), item[1].id()))
            for layer, feature in lines:
                transform = transform_for(layer)
                values = self._faultstudio_line_values(feature)
                for vertex in feature.geometry().vertices():
                    point_id += 1
                    z_val = vertex.z()
                    add_point(fault_id, point_id, group["name"], vertex.x(), vertex.y(),
                              None if math.isnan(z_val) else z_val, values, transform)
            for layer, feature in sorted(group["dips"], key=lambda item: item[1].id()):
                geometry = feature.geometry()
                if geometry is None or geometry.isEmpty():
                    continue
                point = geometry.asPoint()
                point_id += 1
                add_point(fault_id, point_id, group["name"], point.x(), point.y(), _number(feature, "Z"),
                          self._faultstudio_dip_values(feature), transform_for(layer))
        provider.addFeatures(out)
        layer_out.updateExtents()
        return layer_out, len(out)

    def export_for_faultstudio(self):
        if not self.workspace_path:
            self.iface.messageBar().pushMessage("FaultStudio", "Select a workspace first.", level=1)
            return
        if getattr(self, "is_digitizing_on_map", False):
            self.stop_map_digitizing(commit_changes=True)  # the lines being drawn are part of the export
            if getattr(self, "is_digitizing_on_map", False):
                return  # the commit failed; the message says why
        self.init_workspace_layers()
        items = self.get_faultstudio_export_candidates()
        if not items:
            self.iface.messageBar().pushMessage("FaultStudio", "No digitized lines or dips were found.", level=1)
            return
        dialog = FaultStudioExportDialog(items, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        keys = set(dialog.selected_feature_keys())
        if not keys:
            QMessageBox.information(self, "FaultStudio", "Select at least one object to export.")
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Save FaultStudio Shapefile",
                                                  os.path.join(self.workspace_path, "faultstudio_export.shp"),
                                                  "Shapefile (*.shp)")
        if not out_path:
            return
        if not out_path.lower().endswith(".shp"):
            out_path += ".shp"
        if os.path.exists(out_path):
            if QMessageBox.question(self, "Overwrite Output",
                                    f"The file already exists:\n{out_path}\n\nOverwrite it?") != QMessageBox.Yes:
                return
        groups = [group for group in self._faultstudio_groups() if group["key"] in keys]
        count, error = self.write_faultstudio_shapefile(groups, out_path)
        if error:
            QMessageBox.critical(self, "FaultStudio", f"Export failed:\n{error}")
            return
        self.iface.messageBar().pushMessage(
            "FaultStudio", f"Export completed: {len(groups)} fault(s), {count} points written to "
            f"{os.path.basename(out_path)}.", level=0)

    def write_faultstudio_shapefile(self, groups, out_path):
        """Write the groups to ``out_path``; returns ``(point count, error text or "")``."""
        layer, count = self.build_faultstudio_point_layer(groups)
        if count == 0:
            return 0, "The selected objects contain no exportable points."
        for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj"):
            sidecar = os.path.splitext(out_path)[0] + ext
            if os.path.exists(sidecar):
                os.remove(sidecar)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "ESRI Shapefile"
        options.fileEncoding = "UTF-8"
        options.layerName = os.path.splitext(os.path.basename(out_path))[0]
        result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, out_path, QgsProject.instance().transformContext(), options)
        code = result[0] if isinstance(result, tuple) else result
        if code != QgsVectorFileWriter.NoError:
            message = next((part for part in (result[1:] if isinstance(result, tuple) else ()) if isinstance(part, str) and part), "")
            return 0, message or "The shapefile could not be written."
        return count, ""
