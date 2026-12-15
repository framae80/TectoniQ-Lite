# -*- coding: utf-8 -*-
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QPainterPath, QPen
from PyQt5.QtWidgets import QGraphicsItemGroup


class RenderingMixin:
    def is_feature_visible_2d(self, _feat):
        return True

    def _section_scene_point(self, geo_x, geo_z):
        if not self.pixmap_item:
            return None
        res = self.transformer.geology_to_pixel(float(geo_x), float(geo_z))
        if not res:
            return None
        return self.pixmap_item.mapToScene(QPointF(res[0], res[1]))

    def render_existing_features(self):
        if not self._iter_digitized_section_layers():
            return
        if self.pixmap_item and not self.transformer.is_calibrated:
            return
        if self.transformer.trace_geometry is None:
            return

        self.snapping_points = []
        self.snapping_segments = []

        if getattr(self, "feature_group", None):
            try:
                self.scene.removeItem(self.feature_group)
            except RuntimeError:
                pass
            self.feature_group = None

        self.feature_group = QGraphicsItemGroup()
        self.scene.addItem(self.feature_group)

        active_sec = self.combo_dig_sec.currentText()
        fault_width = self.spin_fault_width.value()
        selected_ids = set(getattr(self, "selected_feat_ids", []))

        for layer in self._iter_digitized_section_layers():
            for feat in layer.getFeatures():
                if feat["Section"] != active_sec:
                    continue
                if not self.is_feature_visible_2d(feat):
                    continue

                geom = feat.geometry()
                if geom.isEmpty():
                    continue
                polylines = geom.asMultiPolyline() if geom.isMultipart() else [geom.asPolyline()]
                f_type = feat["Type"]

                pen = QPen(QColor("yellow"))
                pen.setCosmetic(True)

                if f_type == "F":
                    # one colour per fault, from the database (by ObjectUID, then by name; grey otherwise)
                    pen.setColor(QColor(self.fault_display_color(feat)))
                    pen.setWidthF(fault_width)
                elif f_type == "H":
                    h_color, h_width = self.horizon_display_style(feat)
                    pen.setColor(QColor(h_color))
                    pen.setWidthF(h_width)
                elif f_type == "L":  # generic line: linked to nothing
                    pen.setColor(QColor("#555555"))
                    pen.setWidthF(1.5)
                    pen.setStyle(Qt.DashLine)

                if self._feature_uid(feat) in selected_ids:
                    pen.setColor(QColor("magenta"))
                    pen.setWidthF(pen.widthF() + 2.0)

                for polyline in polylines:
                    path = QPainterPath()
                    first = True
                    prev_pos = None
                    for pt in polyline:
                        pos_scene = self._section_scene_point(pt.x(), pt.y())
                        if pos_scene is None:
                            continue
                        self.snapping_points.append((pos_scene.x(), pos_scene.y(), pt.x(), pt.y(), self._feature_uid(feat)))
                        if not first and prev_pos:
                            self.snapping_segments.append((prev_pos, pos_scene, self._feature_uid(feat)))
                        if first:
                            path.moveTo(pos_scene)
                            first = False
                        else:
                            path.lineTo(pos_scene)
                        prev_pos = pos_scene
                    if not first:
                        path_item = self.scene.addPath(path, pen)
                        self.feature_group.addToGroup(path_item)

        self.update_3d_map_style()
