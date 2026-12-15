# -*- coding: utf-8 -*-
import math
from uuid import uuid4

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QBrush, QColor, QPainterPath, QPen
from PyQt5.QtWidgets import QGraphicsItem
from qgis.core import QgsFeature, QgsGeometry, QgsLineString, QgsPoint, QgsPointXY

from ..ui.dialogs import FeatureAttributesDialog


class DigitizingMixin:
    def _feature_uid(self, feature):
        if feature is None:
            return ""
        value = feature["FeatureUID"] if "FeatureUID" in feature.fields().names() else ""
        return str(value or "")

    def _new_feature_uid(self):
        return uuid4().hex

    def refresh_workspace_sections(self, prune_configs=False):
        self.workspace_sections = {}
        if getattr(self, "layer_sections", None) and self.layer_sections.isValid():
            for feature in self.layer_sections.getFeatures():
                sec_name = str(feature["Section"] or "").strip()
                if not sec_name:
                    continue
                self.workspace_sections[sec_name] = feature
                if sec_name not in self.section_configs:
                    self.section_configs[sec_name] = {}
        removed_sections = []
        if prune_configs and getattr(self, "layer_sections", None) and self.layer_sections.isValid():
            valid_sections = set(self.workspace_sections.keys())
            for sec_name in list(self.section_configs.keys()):
                if sec_name not in valid_sections:
                    self.section_configs.pop(sec_name, None)
                    removed_sections.append(sec_name)
        return removed_sections

    def _find_feature_by_uid(self, layer, feature_uid):
        if not layer or not layer.isValid() or not feature_uid:
            return None
        for feature in layer.getFeatures():
            if str(feature["FeatureUID"] or "") == str(feature_uid):
                return feature
        return None

    def _find_section_feature_by_uid(self, feature_uid):
        for layer in self._iter_digitized_section_layers():
            feature = self._find_feature_by_uid(layer, feature_uid)
            if feature is not None:
                return layer, feature
        return None, None

    def _find_map_feature_by_uid(self, feature_uid, feature_type=None):
        candidate_layers = self._iter_digitized_map_layers()
        if feature_type:
            candidate_layers = [self._digitized_layers_for_type(feature_type)[0]]
        for layer in candidate_layers:
            feature = self._find_feature_by_uid(layer, feature_uid)
            if feature is not None:
                return layer, feature
        return None, None

    def _update_feature_pair_geometry(self, feature_uid, geom_section, geom_map):
        section_layer, section_feature = self._find_section_feature_by_uid(feature_uid)
        if section_layer is None or section_feature is None:
            return False
        feature_type = section_feature["Type"] if "Type" in section_feature.fields().names() else "H"
        map_layer, map_feature = self._find_map_feature_by_uid(feature_uid, feature_type=feature_type)
        if map_layer is None or map_feature is None:
            return False
        section_layer.startEditing()
        section_layer.changeGeometry(section_feature.id(), geom_section)
        section_layer.commitChanges()
        map_layer.startEditing()
        map_layer.changeGeometry(map_feature.id(), geom_map)
        map_layer.commitChanges()
        return True

    def _delete_feature_pair(self, feature_uid):
        changed = False
        for layer in self._iter_digitized_section_layers() + self._iter_digitized_map_layers():
            feature = self._find_feature_by_uid(layer, feature_uid)
            if feature is None:
                continue
            layer.startEditing()
            layer.deleteFeature(feature.id())
            layer.commitChanges()
            changed = True
        return changed

    def _selected_feature_uid(self):
        if not getattr(self, "selected_feat_ids", []):
            return ""
        return self.selected_feat_ids[0]

    def _selected_section_feature(self):
        feature_uid = self._selected_feature_uid()
        return self._find_section_feature_by_uid(feature_uid)

    def select_feature_at(self, pos_scene, add_to_selection=False):
        if not hasattr(self, "selected_feat_ids"):
            self.selected_feat_ids = []
        if not self._iter_digitized_section_layers():
            return
        active_sec = self.combo_dig_sec.currentText()
        min_dist = float("inf")
        closest_uid = None
        for layer in self._iter_digitized_section_layers():
            for feat in layer.getFeatures():
                if feat["Section"] != active_sec:
                    continue
                geom = feat.geometry()
                if geom.isEmpty():
                    continue
                pts = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]
                for i in range(len(pts) - 1):
                    p1 = pts[i]
                    p2 = pts[i + 1]
                    res1 = self.transformer.geology_to_pixel(p1.x(), p1.y())
                    res2 = self.transformer.geology_to_pixel(p2.x(), p2.y())
                    if not res1 or not res2:
                        continue
                    sp1 = self.pixmap_item.mapToScene(QPointF(res1[0], res1[1]))
                    sp2 = self.pixmap_item.mapToScene(QPointF(res2[0], res2[1]))
                    dist = self.point_to_segment_dist(pos_scene, sp1, sp2)
                    if dist < min_dist:
                        min_dist = dist
                        closest_uid = self._feature_uid(feat)
        if closest_uid is not None and min_dist < 15:
            if add_to_selection:  # Ctrl+click: add the line, or remove it when it is selected
                if closest_uid in self.selected_feat_ids:
                    self.selected_feat_ids = [uid for uid in self.selected_feat_ids if uid != closest_uid]
                else:
                    self.selected_feat_ids = list(self.selected_feat_ids) + [closest_uid]
            else:
                self.selected_feat_ids = [closest_uid]
        elif not add_to_selection:
            self.selected_feat_ids = []
        self.grp_edit.setEnabled(len(self.selected_feat_ids) > 0)
        if self.canvas_window:
            self.canvas_window.toggle_join_tool(len(self.selected_feat_ids) == 2)
        self.draw_edit_markers()
        self.render_existing_features()
        self._publish_section_selection()  # the Objects tab and the map follow

    def point_to_segment_dist(self, p, p1, p2):
        x = p.x()
        y = p.y()
        x1 = p1.x()
        y1 = p1.y()
        x2 = p2.x()
        y2 = p2.y()
        a_val = x - x1
        b_val = y - y1
        c_val = x2 - x1
        d_val = y2 - y1
        dot = a_val * c_val + b_val * d_val
        len_sq = c_val * c_val + d_val * d_val
        param = dot / len_sq if len_sq != 0 else -1
        if param < 0:
            xx, yy = x1, y1
        elif param > 1:
            xx, yy = x2, y2
        else:
            xx = x1 + param * c_val
            yy = y1 + param * d_val
        dx = x - xx
        dy = y - yy
        return math.sqrt(dx * dx + dy * dy)

    def clear_edit_markers(self):
        for rect, _vertex_idx in getattr(self, "edit_markers", []):
            try:
                self.scene.removeItem(rect)
            except RuntimeError:
                pass
        self.edit_markers = []

    def draw_edit_markers(self):
        for rect, _vertex_idx in getattr(self, "edit_markers", []):
            try:
                self.scene.removeItem(rect)
            except RuntimeError:
                pass
        self.edit_markers = []

        if (
            not hasattr(self, "selected_feat_ids")
            or len(self.selected_feat_ids) != 1
            or not self.transformer.is_calibrated
            or not self.pixmap_item
        ):
            return
        _layer, feat = self._selected_section_feature()
        if feat is None:
            return
        geom = feat.geometry()
        if geom.isEmpty():
            return
        pts2d = geom.asMultiPolyline()[0] if geom.isMultipart() else geom.asPolyline()
        pen = QPen(QColor("black"))
        pen.setWidth(1)
        pen.setCosmetic(True)
        brush = QBrush(QColor("white"))
        for i, pt in enumerate(pts2d):
            res = self.transformer.geology_to_pixel(pt.x(), pt.y())
            if not res:
                continue
            px, py = res
            pos_scene = self.pixmap_item.mapToScene(QPointF(px, py))
            rect_item = self.scene.addRect(-5, -5, 10, 10, pen, brush)
            rect_item.setPos(pos_scene.x(), pos_scene.y())
            rect_item.setFlag(QGraphicsItem.ItemIgnoresTransformations)
            rect_item.setZValue(999)
            self.edit_markers.append((rect_item, i))

    def init_workspace_layers(self):
        if not self.workspace_path:
            return
        for spec in self._workspace_layer_specs():
            setattr(self, spec["attr"], self._ensure_workspace_layer(spec))
        self.layer_map_3d = self.layer_horizons_map
        self.layer_section_2d = self.layer_horizons_section
        self.layer_segy_traces = self.layer_sections
        self._configure_digitized_map_layer_defaults(self.layer_faults_map, "F")
        self._configure_digitized_map_layer_defaults(self.layer_horizons_map, "H")
        self._apply_digitized_feature_backfill(self.layer_faults_map, "F")
        self._apply_digitized_feature_backfill(self.layer_horizons_map, "H")
        self._bind_digitized_map_layer_events(self.layer_faults_map, "F")
        self._bind_digitized_map_layer_events(self.layer_horizons_map, "H")
        self._bind_line_selection_events()
        self._bind_objects_refresh_events()
        self.refresh_workspace_sections()
        self.migrate_legacy_workspace_storage()

    def save_layers_to_disk(self):
        if self.workspace_path:
            self.iface.messageBar().pushMessage("Save", "Changes were written to the GeoPackage.", level=0)

    def add_vertex(self, pos_scene):
        res, final_pos = self.get_snapped_geology(pos_scene)
        if not res:
            return
        pt3d = self.transformer.section_to_map(res[0], res[1])
        if not pt3d:
            self.iface.messageBar().pushMessage("Warning", "Unable to project into map space.", level=1)
            return
        self.temp_points_2d.append(QgsPoint(res[0], res[1]))
        self.temp_points_3d.append(pt3d)
        self.temp_scene_points.append(final_pos)
        pen = QPen(QColor("red"))
        pen.setCosmetic(True)
        pen.setWidth(2)
        mark = self.scene.addEllipse(final_pos.x() - 3, final_pos.y() - 3, 6, 6, pen, QColor("yellow"))
        self.temp_markers_group.append(mark)
        path = QPainterPath()
        path.moveTo(self.temp_scene_points[0])
        for pt in self.temp_scene_points[1:]:
            path.lineTo(pt)
        if not self.current_path_item:
            self.current_path_item = self.scene.addPath(path, pen)
        else:
            self.current_path_item.setPath(path)

    def get_snapped_geology(self, raw_pos_scene):
        if not self.pixmap_item:
            return None, raw_pos_scene

        snap_enabled = True
        if self.canvas_window and hasattr(self.canvas_window, "chk_snap"):
            snap_enabled = self.canvas_window.chk_snap.isChecked()

        if snap_enabled:
            min_dist = float("inf")
            best_snap_scene = None

            # a vertex being dragged must not snap back to the line it belongs to
            dragged_uid = self._selected_feature_uid() if self.dragged_vertex_idx is not None else None

            for sx, sy, _gx, _gz, line_uid in getattr(self, "snapping_points", []):
                if dragged_uid and line_uid == dragged_uid:
                    continue
                dist = math.hypot(raw_pos_scene.x() - sx, raw_pos_scene.y() - sy)
                if dist < 15 and dist < min_dist:
                    min_dist = dist
                    best_snap_scene = QPointF(sx, sy)

            if min_dist > 8:
                x_val = raw_pos_scene.x()
                y_val = raw_pos_scene.y()

                for p1, p2, line_uid in getattr(self, "snapping_segments", []):
                    if dragged_uid and line_uid == dragged_uid:
                        continue
                    x1 = p1.x()
                    y1 = p1.y()
                    x2 = p2.x()
                    y2 = p2.y()

                    a_val = x_val - x1
                    b_val = y_val - y1
                    c_val = x2 - x1
                    d_val = y2 - y1

                    dot = a_val * c_val + b_val * d_val
                    len_sq = c_val * c_val + d_val * d_val
                    param = -1
                    if len_sq != 0:
                        param = dot / len_sq

                    if param < 0:
                        xx, yy = x1, y1
                    elif param > 1:
                        xx, yy = x2, y2
                    else:
                        xx = x1 + param * c_val
                        yy = y1 + param * d_val

                    dist = math.hypot(x_val - xx, y_val - yy)
                    if dist < 15 and dist < min_dist:
                        min_dist = dist
                        best_snap_scene = QPointF(xx, yy)

            if best_snap_scene:
                pos_img = self.pixmap_item.mapFromScene(best_snap_scene)
                res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
                return res, best_snap_scene

        pos_img = self.pixmap_item.mapFromScene(raw_pos_scene)
        res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
        return res, raw_pos_scene

    def delete_selected_feature(self):
        if not getattr(self, "selected_feat_ids", []):
            return

        for feature_uid in list(self.selected_feat_ids):
            self._delete_feature_pair(feature_uid)

        self.selected_feat_ids = []
        if self.canvas_window:
            self.canvas_window.toggle_join_tool(False)
        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()
        self.refresh_objects_tab()
        self._publish_section_selection()

    def resample_selected_feature(self):
        if not hasattr(self, "selected_feat_ids") or len(self.selected_feat_ids) != 1:
            self.iface.messageBar().pushMessage("Info", "Select exactly one line to resample.", level=1)
            return

        try:
            step = self.spin_resample_step.value()
        except AttributeError:
            self.iface.messageBar().pushMessage("UI Error", "Make sure the correct SpinBox name is used in the code.", level=2)
            return

        if step <= 0:
            return

        feat_uid = self.selected_feat_ids[0]
        _layer, feat = self._find_section_feature_by_uid(feat_uid)
        if feat is None:
            return
        geom = feat.geometry()
        if geom.isEmpty():
            return

        length = geom.length()
        if length <= step:
            self.iface.messageBar().pushMessage("Info", "The line is shorter than the specified spacing.", level=1)
            return

        new_pts_2d = []
        distance = 0.0
        while distance < length:
            pt = geom.interpolate(distance).asPoint()
            new_pts_2d.append(QgsPointXY(pt.x(), pt.y()))
            distance += step

        pts2d = geom.asMultiPolyline()[0] if geom.isMultipart() else geom.asPolyline()
        last_pt = pts2d[-1]
        dist_to_last = math.hypot(new_pts_2d[-1].x() - last_pt.x(), new_pts_2d[-1].y() - last_pt.y())
        if dist_to_last > 0.1:
            new_pts_2d.append(QgsPointXY(last_pt.x(), last_pt.y()))

        geom_new_2d = QgsGeometry.fromPolylineXY(new_pts_2d)
        new_pts_3d = []
        valid = True
        for point in new_pts_2d:
            pt3d = self.transformer.section_to_map(point.x(), point.y())
            if pt3d:
                new_pts_3d.append(pt3d)
            else:
                valid = False

        if valid and len(new_pts_3d) > 1:
            geom_new_3d = QgsGeometry(QgsLineString(new_pts_3d))
            self._update_feature_pair_geometry(feat_uid, geom_new_2d, geom_new_3d)
            self.draw_edit_markers()
            self.render_existing_features()
            self.save_layers_to_disk()
            self.refresh_objects_tab()
            self.iface.messageBar().pushMessage("Success", f"Line resampled with vertices every {step} m.", level=0)
        else:
            self.iface.messageBar().pushMessage("Error", "Unable to project the resampling into 3D.", level=2)

    def move_selected_vertex(self, vertex_idx, geo_x, geo_z):
        """Move one vertex of the selected line, in its section and map copies (horizon or fault layers)."""
        if len(getattr(self, "selected_feat_ids", []) or []) != 1:
            return False
        feat_uid = self.selected_feat_ids[0]
        _layer, feat = self._find_section_feature_by_uid(feat_uid)
        if feat is None:
            return False
        geom = feat.geometry()
        pts2d = geom.asMultiPolyline()[0] if geom.isMultipart() else geom.asPolyline()
        if not 0 <= vertex_idx < len(pts2d):
            return False
        pts2d[vertex_idx] = QgsPointXY(geo_x, geo_z)
        pts3d = [self.transformer.section_to_map(point.x(), point.y()) for point in pts2d]
        if not all(pts3d):
            self.iface.messageBar().pushMessage("Warning", "Move cancelled.", level=1)
            return False
        if not self._update_feature_pair_geometry(
                feat_uid, QgsGeometry.fromPolylineXY(pts2d), QgsGeometry(QgsLineString(pts3d))):
            self.iface.messageBar().pushMessage(
                "Warning", "Move cancelled: the map copy of this line was not found.", level=1)
            return False
        self.render_existing_features()
        self.save_layers_to_disk()
        return True

    def delete_vertex(self, vertex_idx):
        if not getattr(self, "selected_feat_ids", []) or len(self.selected_feat_ids) != 1:
            return
        feat_uid = self.selected_feat_ids[0]
        _layer, feat = self._find_section_feature_by_uid(feat_uid)
        if feat is None:
            return
        geom = feat.geometry()
        pts2d = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]
        if len(pts2d) <= 2:
            return

        pts2d.pop(vertex_idx)
        geom_new_2d = QgsGeometry.fromPolylineXY(pts2d)
        new_3d_pts = []
        for point in pts2d:
            pt3d = self.transformer.section_to_map(point.x(), point.y())
            if pt3d:
                new_3d_pts.append(pt3d)
        geom_new_3d = QgsGeometry(QgsLineString(new_3d_pts))
        self._update_feature_pair_geometry(feat_uid, geom_new_2d, geom_new_3d)
        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()
        self.refresh_objects_tab()

    def insert_vertex_at(self, pos_scene):
        if not getattr(self, "selected_feat_ids", []) or len(self.selected_feat_ids) != 1 or not self.pixmap_item:
            return
        pos_img = self.pixmap_item.mapFromScene(pos_scene)
        res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
        if not res:
            return

        geo_x, geo_z = res
        click_pt = QgsPointXY(geo_x, geo_z)
        feat_uid = self.selected_feat_ids[0]
        _layer, feat = self._find_section_feature_by_uid(feat_uid)
        if feat is None:
            return
        geom = feat.geometry()
        pts2d = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]

        min_dist = float("inf")
        insert_idx = -1
        for i in range(len(pts2d) - 1):
            p1 = pts2d[i]
            p2 = pts2d[i + 1]
            seg_geom = QgsGeometry.fromPolylineXY([p1, p2])
            dist = seg_geom.distance(QgsGeometry.fromPointXY(click_pt))
            if dist < min_dist:
                min_dist = dist
                insert_idx = i + 1

        if insert_idx != -1 and min_dist < 100:
            pts2d.insert(insert_idx, click_pt)
            geom_new_2d = QgsGeometry.fromPolylineXY(pts2d)
            new_3d_pts = []
            valid = True
            for point in pts2d:
                pt3d = self.transformer.section_to_map(point.x(), point.y())
                if pt3d:
                    new_3d_pts.append(pt3d)
                else:
                    valid = False
            if valid:
                geom_new_3d = QgsGeometry(QgsLineString(new_3d_pts))
                self._update_feature_pair_geometry(feat_uid, geom_new_2d, geom_new_3d)
                self.draw_edit_markers()
                self.render_existing_features()
                self.save_layers_to_disk()
                self.refresh_objects_tab()

    def join_selected_features(self):
        if not hasattr(self, "selected_feat_ids") or len(self.selected_feat_ids) != 2:
            return

        id1 = self.selected_feat_ids[0]
        id2 = self.selected_feat_ids[1]
        layer1, feat1 = self._find_section_feature_by_uid(id1)
        layer2, feat2 = self._find_section_feature_by_uid(id2)
        if feat1 is None or feat2 is None:
            return
        if layer1 != layer2 or feat1["Type"] != feat2["Type"]:
            self.iface.messageBar().pushMessage("Info", "You can only join lines of the same type.", level=1)
            return
        if self.feature_object_uid(feat1) != self.feature_object_uid(feat2):
            self.iface.messageBar().pushMessage(
                "Info", "These lines belong to different database objects: they cannot be joined.", level=1)
            return

        geom1 = feat1.geometry()
        geom2 = feat2.geometry()
        pts1 = geom1.asPolyline() if not geom1.isMultipart() else geom1.asMultiPolyline()[0]
        pts2 = geom2.asPolyline() if not geom2.isMultipart() else geom2.asMultiPolyline()[0]

        p1_start = pts1[0]
        p1_end = pts1[-1]
        p2_start = pts2[0]
        p2_end = pts2[-1]

        def dist(pa, pb):
            return math.hypot(pa.x() - pb.x(), pa.y() - pb.y())

        d_ee = dist(p1_end, p2_start)
        d_es = dist(p1_end, p2_end)
        d_se = dist(p1_start, p2_start)
        d_ss = dist(p1_start, p2_end)
        min_d = min(d_ee, d_es, d_se, d_ss)

        if min_d == d_ee:
            new_pts2d = pts1 + pts2
        elif min_d == d_es:
            new_pts2d = pts1 + pts2[::-1]
        elif min_d == d_se:
            new_pts2d = pts1[::-1] + pts2
        else:
            new_pts2d = pts2 + pts1

        new_pts3d = []
        valid = True
        for point in new_pts2d:
            pt3d = self.transformer.section_to_map(point.x(), point.y())
            if pt3d:
                new_pts3d.append(pt3d)
            else:
                valid = False

        if not valid or len(new_pts3d) < 2:
            self.iface.messageBar().pushMessage("Error", "Unable to project the joined line into 3D.", level=2)
            return

        geom_new_2d = QgsGeometry.fromPolylineXY(new_pts2d)
        geom_new_3d = QgsGeometry(QgsLineString(new_pts3d))
        self._update_feature_pair_geometry(id1, geom_new_2d, geom_new_3d)
        self._delete_feature_pair(id2)

        self.selected_feat_ids = [id1]
        self._publish_section_selection()
        if self.canvas_window:
            self.canvas_window.toggle_join_tool(False)
        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()
        self.refresh_objects_tab()
        self.iface.messageBar().pushMessage("Joined", "Lines joined successfully.", level=0)

    def toggle_digitizer(self):
        if not self.is_digitizing:
            self.init_workspace_layers()
            self.is_digitizing = True
            self.btn_dig.setText("Stop Digitizing & Save")
            self.btn_dig.setStyleSheet("font-weight: bold; color: darkred;")
            self.view.setCursor(Qt.CrossCursor)
            if self.canvas_window:
                self.canvas_window.toggle_digitize_tools(True)
        else:
            self.is_digitizing = False
            self.btn_dig.setText("Start Digitizing")
            self.btn_dig.setStyleSheet("font-weight: bold; color: darkgreen;")
            self.view.setCursor(Qt.ArrowCursor)
            if self.canvas_window:
                self.canvas_window.toggle_digitize_tools(False)
            self.cancel_digitizing()

    def cancel_digitizing(self):
        if self.current_path_item:
            try:
                self.scene.removeItem(self.current_path_item)
            except RuntimeError:
                pass
            self.current_path_item = None

        for item in self.temp_markers_group:
            try:
                self.scene.removeItem(item)
            except RuntimeError:
                pass

        self.temp_markers_group = []
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []

        if self.view.rubberband:
            try:
                self.scene.removeItem(self.view.rubberband)
            except RuntimeError:
                pass
            self.view.rubberband = None

    def undo_last_vertex(self):
        if not self.is_digitizing or len(self.temp_points_2d) == 0:
            return

        self.temp_points_2d.pop()
        self.temp_points_3d.pop()
        self.temp_scene_points.pop()

        last_marker = self.temp_markers_group.pop()
        try:
            self.scene.removeItem(last_marker)
        except RuntimeError:
            pass

        if len(self.temp_scene_points) == 0:
            if self.current_path_item:
                try:
                    self.scene.removeItem(self.current_path_item)
                except RuntimeError:
                    pass
                self.current_path_item = None
            if self.view.rubberband:
                self.view.rubberband.hide()
        else:
            path = QPainterPath()
            path.moveTo(self.temp_scene_points[0])
            for pt in self.temp_scene_points[1:]:
                path.lineTo(pt)
            self.current_path_item.setPath(path)
            if self.view.rubberband:
                self.view.rubberband.hide()

    def _require_line_object(self, feature_type):
        """False (with a message) when a horizon or fault line has no database object chosen."""
        if feature_type == "L":
            return True
        uid, _name = self.selected_line_object(feature_type)
        if uid:
            return True
        kind = "horizons" if feature_type == "H" else "faults"
        combo = self.combo_horizon if feature_type == "H" else self.combo_fault
        if combo.count() == 0:
            text = (f"The database has no {kind} to choose from. Define them with 'Define Database...' "
                    "in the Workspace tab first.")
        else:
            text = "Choose an object in the list of the Digitize tab first."
        self.iface.messageBar().pushMessage("Digitizing", text, level=1)
        return False

    def finish_geometry(self):
        if len(self.temp_points_3d) < 2:
            return
        active_sec = self.combo_dig_sec.currentText()
        vertical_domain = self._section_vertical_domain(active_sec)
        positive_down = self._section_positive_down(active_sec)
        section_source = self.section_configs.get(active_sec, {}).get("section_source", "image")

        # The horizon or fault comes from the database list (as TectoniQ-3D DB-04): no free name.
        feat_type = self.selected_line_feature_type()
        if not self._require_line_object(feat_type):
            return  # the digitized points stay on screen
        object_uid, object_name = self.selected_line_object(feat_type)
        kinematics = self.fault_kinematics(object_uid) if feat_type == "F" else ""
        name_attrs = self.line_name_attributes(feat_type, object_uid, object_name)

        label = object_name if object_uid else "Generic line (not linked to the database)"
        dlg = FeatureAttributesDialog(self, object_label=label, kinematics=kinematics if feat_type == "F" else None)
        if dlg.exec_():
            desc_val = dlg.get_description()
        else:
            return

        map_layer, section_layer = self._digitized_layers_for_type(feat_type)
        if not map_layer or not section_layer:
            self.iface.messageBar().pushMessage("Error", "Workspace layers are not available.", level=2)
            return

        feature_uid = self._new_feature_uid()
        f3 = QgsFeature(map_layer.fields())
        f3.setGeometry(QgsGeometry(QgsLineString(self.temp_points_3d)))
        f3.setAttribute("FeatureUID", feature_uid)
        if map_layer.fields().indexFromName("DataSource") >= 0:
            f3.setAttribute("DataSource", "section")
        f3.setAttribute("Section", active_sec)
        f3.setAttribute("Type", feat_type)
        f3.setAttribute("Kinematics", kinematics)
        for field_name, value in name_attrs.items():
            if f3.fields().indexFromName(field_name) >= 0:
                f3.setAttribute(field_name, value)
        f3.setAttribute("Desc", desc_val)
        if map_layer.fields().indexFromName("VerticalDomain") >= 0:
            f3.setAttribute("VerticalDomain", vertical_domain)
        if map_layer.fields().indexFromName("PositiveDown") >= 0:
            f3.setAttribute("PositiveDown", positive_down)
        if map_layer.fields().indexFromName("SectionSource") >= 0:
            f3.setAttribute("SectionSource", section_source)
        map_layer.startEditing()
        map_layer.addFeature(f3)
        if not map_layer.commitChanges():
            self.iface.messageBar().pushMessage("Map Error", str(map_layer.commitErrors()), level=2)

        f2 = QgsFeature(section_layer.fields())
        pts_2d_xy = [QgsPointXY(pt.x(), pt.y()) for pt in self.temp_points_2d]
        f2.setGeometry(QgsGeometry.fromPolylineXY(pts_2d_xy))
        f2.setAttribute("FeatureUID", feature_uid)
        if section_layer.fields().indexFromName("DataSource") >= 0:
            f2.setAttribute("DataSource", "section")
        f2.setAttribute("Section", active_sec)
        f2.setAttribute("Type", feat_type)
        f2.setAttribute("Kinematics", kinematics)
        for field_name, value in name_attrs.items():
            if f2.fields().indexFromName(field_name) >= 0:
                f2.setAttribute(field_name, value)
        f2.setAttribute("Desc", desc_val)
        if section_layer.fields().indexFromName("VerticalDomain") >= 0:
            f2.setAttribute("VerticalDomain", vertical_domain)
        if section_layer.fields().indexFromName("PositiveDown") >= 0:
            f2.setAttribute("PositiveDown", positive_down)
        if section_layer.fields().indexFromName("SectionSource") >= 0:
            f2.setAttribute("SectionSource", section_source)
        section_layer.startEditing()
        section_layer.addFeature(f2)
        if not section_layer.commitChanges():
            self.iface.messageBar().pushMessage("Section Error", str(section_layer.commitErrors()), level=2)

        if self.current_path_item:
            try:
                self.scene.removeItem(self.current_path_item)
            except RuntimeError:
                pass
            self.current_path_item = None
        self.render_existing_features()
        for item in self.temp_markers_group:
            try:
                self.scene.removeItem(item)
            except RuntimeError:
                pass
        if self.view.rubberband:
            self.view.rubberband.hide()
        self.temp_markers_group = []
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []
        if self.view.rubberband:
            try:
                self.scene.removeItem(self.view.rubberband)
            except RuntimeError:
                pass
            self.view.rubberband = None
