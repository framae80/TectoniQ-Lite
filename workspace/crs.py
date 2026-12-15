# -*- coding: utf-8 -*-
import os
from uuid import uuid4

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)


class TraceCrsMixin:
    def _get_section_feature(self, sec_name):
        sec_name = str(sec_name or "").strip()
        if not sec_name:
            return None

        workspace_feature = getattr(self, "workspace_sections", {}).get(sec_name)
        if workspace_feature is not None and workspace_feature.isValid():
            return workspace_feature

        if not getattr(self, "layer_sections", None) or not self.layer_sections.isValid():
            return None
        for feature in self.layer_sections.getFeatures():
            if str(feature["Section"] or "").strip() == sec_name:
                return feature
        return None

    def _upsert_section_feature(self, sec_name, geometry=None, layer=None, extra_config=None):
        if not getattr(self, "layer_sections", None) or not self.layer_sections.isValid():
            return None

        conf = self.section_configs.setdefault(sec_name, {})
        extra_config = extra_config or {}
        if geometry is None:
            resolved = self.resolve_section_trace(sec_name, conf)
            geometry = resolved.get("geometry") if resolved else None
        geometry = self._normalize_section_trace_geometry(geometry)
        if geometry is None or geometry.isEmpty():
            return None

        target_crs = self.layer_sections.crs() if self.layer_sections.crs().isValid() else self._workspace_crs()
        source_crs = layer.crs() if layer is not None and layer.crs().isValid() else QgsCoordinateReferenceSystem(
            str(conf.get("trace_crs_authid", "")).strip()
        )
        geometry = self._transform_geometry_to_crs(geometry, source_crs, target_crs)
        geometry = self._normalize_section_trace_geometry(geometry)
        if geometry is None or geometry.isEmpty():
            return None

        if layer is not None:
            conf["trace_layer_name"] = layer.name()
        if target_crs.isValid():
            conf["trace_crs_authid"] = target_crs.authid()
            conf["trace_wkt"] = geometry.asWkt()
        conf.update(extra_config)
        conf.setdefault("section_uid", uuid4().hex)

        existing = self._get_section_feature(sec_name)
        record = QgsFeature(existing) if existing is not None else QgsFeature(self.layer_sections.fields())
        record.setGeometry(geometry)
        record.setAttribute("Section", sec_name)
        record.setAttribute("SectionUID", conf.get("section_uid", sec_name))
        record.setAttribute("SourcePath", conf.get("source_path", ""))
        record.setAttribute("VerticalDomain", conf.get("vertical_domain", "elevation"))
        record.setAttribute("PositiveDown", bool(conf.get("positive_down", False)))
        record.setAttribute("SectionSource", conf.get("section_source", "image"))
        record.setAttribute("TraceLayer", conf.get("trace_layer_name", ""))
        record.setAttribute("TraceIdField", conf.get("trace_id_field", ""))
        record.setAttribute("TraceIdValue", str(conf.get("trace_id_value", "")))
        record.setAttribute("TraceCRS", target_crs.authid() if target_crs.isValid() else conf.get("trace_crs_authid", ""))

        self.layer_sections.startEditing()
        write_ok = self.layer_sections.updateFeature(record) if existing is not None else self.layer_sections.addFeature(record)
        if not write_ok:
            self.layer_sections.rollBack()
            return None
        if not self.layer_sections.commitChanges():
            self.layer_sections.rollBack()
            return None
        self.refresh_workspace_sections()
        return self._get_section_feature(sec_name)

    def _normalize_section_trace_geometry(self, geometry):
        if geometry is None or geometry.isEmpty():
            return None
        geom_type = QgsWkbTypes.geometryType(geometry.wkbType())
        if geom_type != QgsWkbTypes.LineGeometry:
            return None
        if geometry.isMultipart():
            parts = geometry.asMultiPolyline()
            if not parts:
                return None
            merged_points = []
            for part in parts:
                if not part:
                    continue
                if not merged_points:
                    merged_points.extend(part)
                elif merged_points[-1] == part[0]:
                    merged_points.extend(part[1:])
                else:
                    merged_points.extend(part)
            if len(merged_points) < 2:
                return None
            return QgsGeometry.fromPolylineXY(merged_points)
        single_part = geometry.asPolyline()
        if len(single_part) < 2:
            return None
        return QgsGeometry.fromPolylineXY(single_part)

    def _legacy_workspace_layer(self, layer_name):
        gpkg_path = self._workspace_gpkg_path()
        if not gpkg_path or not os.path.exists(gpkg_path):
            return None
        layer = QgsVectorLayer(f"{gpkg_path}|layername={layer_name}", layer_name, "ogr")
        return layer if layer.isValid() else None

    def migrate_legacy_workspace_storage(self):
        self._migrate_sections_from_config()
        self._migrate_legacy_digitized_layers()
        self.refresh_workspace_sections()

    def _migrate_sections_from_config(self):
        for sec_name, conf in list(self.section_configs.items()):
            if not isinstance(conf, dict):
                continue
            existing = self._get_section_feature(sec_name)
            if existing is not None and existing.geometry() and not existing.geometry().isEmpty():
                continue
            resolved = self.resolve_section_trace(sec_name, conf)
            if not resolved or resolved.get("geometry") is None or resolved["geometry"].isEmpty():
                continue
            self._upsert_section_feature(
                sec_name,
                geometry=resolved["geometry"],
                extra_config={
                    "trace_layer_name": resolved.get("layer_name", conf.get("trace_layer_name", "")),
                    "trace_id_field": resolved.get("id_field", conf.get("trace_id_field", "")),
                    "trace_id_value": resolved.get("id_value", conf.get("trace_id_value", "")),
                    "trace_crs_authid": resolved.get("crs_authid", conf.get("trace_crs_authid", "")),
                },
            )

    def _copy_legacy_feature_pair(self, section_feature, map_feature):
        feature_type = section_feature["Type"] if "Type" in section_feature.fields().names() else "H"
        map_layer, section_layer = self._digitized_layers_for_type(feature_type)
        if not map_layer or not section_layer:
            return
        feature_uid = self._new_feature_uid()
        common_attrs = {
            "FeatureUID": feature_uid,
            "DataSource": "section",
            "Section": section_feature["Section"],
            "Type": feature_type,
            "Kinematics": section_feature["Kinematics"] if "Kinematics" in section_feature.fields().names() else "",
            "Horizon": section_feature["Horizon"] if "Horizon" in section_feature.fields().names() else "",
            "Name": section_feature["Name"] if "Name" in section_feature.fields().names() else "",
            "Desc": section_feature["Desc"] if "Desc" in section_feature.fields().names() else "",
            "VerticalDomain": self._section_vertical_domain(section_feature["Section"]),
            "PositiveDown": self._section_positive_down(section_feature["Section"]),
            "SectionSource": self.section_configs.get(section_feature["Section"], {}).get("section_source", "image"),
        }

        section_record = QgsFeature(section_layer.fields())
        section_record.setGeometry(section_feature.geometry())
        for field_name, value in common_attrs.items():
            if section_layer.fields().indexFromName(field_name) >= 0:
                section_record.setAttribute(field_name, value)

        map_record = QgsFeature(map_layer.fields())
        map_record.setGeometry(map_feature.geometry())
        for field_name, value in common_attrs.items():
            if map_layer.fields().indexFromName(field_name) >= 0:
                map_record.setAttribute(field_name, value)

        section_layer.startEditing()
        section_layer.addFeature(section_record)
        section_layer.commitChanges()
        map_layer.startEditing()
        map_layer.addFeature(map_record)
        map_layer.commitChanges()

    def _migrate_legacy_digitized_layers(self):
        if any(layer.featureCount() > 0 for layer in self._iter_digitized_section_layers()):
            return
        legacy_section = self._legacy_workspace_layer("Digitized_Section_2D")
        legacy_map = self._legacy_workspace_layer("Digitized_Map_3D")
        if not legacy_section or not legacy_map:
            return
        map_by_id = {feature.id(): feature for feature in legacy_map.getFeatures()}
        for section_feature in legacy_section.getFeatures():
            map_feature = map_by_id.get(section_feature.id())
            if map_feature is None or map_feature.geometry().isEmpty():
                continue
            self._copy_legacy_feature_pair(section_feature, map_feature)

    def _infer_trace_crs_authid(self, _sec_name):
        project_crs = QgsProject.instance().crs()
        return project_crs.authid() if project_crs.isValid() else ""

    def _existing_path(self, path_value):
        if not path_value:
            return ""
        candidates = [str(path_value)]
        if self.workspace_path and not os.path.isabs(str(path_value)):
            candidates.append(os.path.join(self.workspace_path, str(path_value)))
            candidates.append(os.path.join(self.workspace_path, "raster", str(path_value)))
        for candidate in candidates:
            if candidate and os.path.exists(candidate):
                return candidate
        return ""

    def infer_section_image_path(self, sec_name, conf=None):
        conf = conf or self.section_configs.get(sec_name, {})
        if not isinstance(conf, dict):
            return ""
        for key in ("image_path", "img_path", "raster_path", "image", "raster"):
            existing = self._existing_path(conf.get(key, ""))
            if existing:
                return existing
        return ""

    def resolve_section_trace(self, sec_name, conf=None):
        conf = conf or self.section_configs.get(sec_name, {})
        if not isinstance(conf, dict):
            return None

        section_feature = self._get_section_feature(sec_name)
        if section_feature is not None and section_feature.geometry() and not section_feature.geometry().isEmpty():
            section_layer_crs = self.layer_sections.crs() if self.layer_sections and self.layer_sections.isValid() else QgsCoordinateReferenceSystem()
            feature_fields = section_feature.fields().names()
            feature_trace_crs = section_feature["TraceCRS"] if "TraceCRS" in feature_fields else ""
            return {
                "geometry": section_feature.geometry(),
                "layer_name": section_feature["TraceLayer"] if "TraceLayer" in feature_fields else conf.get("trace_layer_name", ""),
                "id_field": section_feature["TraceIdField"] if "TraceIdField" in feature_fields else conf.get("trace_id_field", ""),
                "id_value": section_feature["TraceIdValue"] if "TraceIdValue" in feature_fields else conf.get("trace_id_value", ""),
                "crs_authid": section_layer_crs.authid() if section_layer_crs.isValid() else (
                    str(feature_trace_crs or "").strip() or conf.get("trace_crs_authid", self._infer_trace_crs_authid(sec_name))
                ),
            }

        if conf.get("trace_wkt"):
            geometry = QgsGeometry.fromWkt(conf["trace_wkt"])
            if geometry and not geometry.isEmpty():
                return {
                    "geometry": geometry,
                    "layer_name": conf.get("trace_layer_name", sec_name.rsplit(" - ", 1)[0] if " - " in sec_name else ""),
                    "id_field": conf.get("trace_id_field", ""),
                    "id_value": conf.get("trace_id_value", ""),
                    "crs_authid": conf.get("trace_crs_authid", self._infer_trace_crs_authid(sec_name)),
                }

        layer_name = str(conf.get("trace_layer_name", "") or "").strip()
        id_field = str(conf.get("trace_id_field", "") or "").strip()
        id_value = conf.get("trace_id_value", None)
        if not layer_name:
            parts = sec_name.rsplit(" - ", 1)
            layer_name = parts[0] if parts else ""
            if id_value in (None, "") and len(parts) == 2:
                id_value = parts[1]
        if id_value is None:
            id_value = ""
        id_value = str(id_value)

        candidate_layers = [
            lyr for lyr in QgsProject.instance().mapLayers().values()
            if isinstance(lyr, QgsVectorLayer) and lyr.geometryType() == QgsWkbTypes.LineGeometry and lyr.name() == layer_name
        ]
        for lyr in candidate_layers:
            field_names = [field.name() for field in lyr.fields()]
            if id_field and id_field in field_names:
                for feat in lyr.getFeatures():
                    if str(feat[id_field]) == id_value:
                        return {
                            "geometry": feat.geometry(),
                            "layer_name": lyr.name(),
                            "id_field": id_field,
                            "id_value": id_value,
                            "crs_authid": lyr.crs().authid() if lyr.crs().isValid() else "",
                        }
        return None

    def migrate_section_configs(self):
        if not isinstance(self.section_configs, dict):
            return False
        migrated = False
        for sec_name, conf in self.section_configs.items():
            if not isinstance(conf, dict):
                continue
            inferred_image = self.infer_section_image_path(sec_name, conf)
            if inferred_image and conf.get("image_path") != inferred_image:
                # the path is made absolute for this session; a relative path that already finds
                # the file (as TectoniQ-3D writes it) is no change to save
                current = self._existing_path(conf.get("image_path"))
                same_file = bool(current) and os.path.normcase(os.path.abspath(current)) == os.path.normcase(
                    os.path.abspath(inferred_image))
                conf["image_path"] = inferred_image
                migrated = migrated or not same_file
            if "positive_down" not in conf:
                conf["positive_down"] = bool(conf.get("calibration", {}).get("positive_down", False))
                migrated = True
            if "vertical_domain" not in conf:
                conf["vertical_domain"] = "time" if conf.get("positive_down") else "elevation"
                migrated = True
            if "section_source" not in conf:
                conf["section_source"] = "image"
                migrated = True
            resolved = self.resolve_section_trace(sec_name, conf)
            if resolved and resolved["geometry"] and not resolved["geometry"].isEmpty():
                if not conf.get("trace_wkt"):
                    conf["trace_wkt"] = resolved["geometry"].asWkt()
                    migrated = True
                if not conf.get("trace_crs_authid") and resolved.get("crs_authid"):
                    conf["trace_crs_authid"] = resolved["crs_authid"]
                    migrated = True
                if not conf.get("trace_layer_name") and resolved.get("layer_name"):
                    conf["trace_layer_name"] = resolved["layer_name"]
                    migrated = True
                if not conf.get("trace_id_field") and resolved.get("id_field"):
                    conf["trace_id_field"] = resolved["id_field"]
                    migrated = True
                if conf.get("trace_id_value") in (None, "") and resolved.get("id_value") not in (None, ""):
                    conf["trace_id_value"] = resolved["id_value"]
                    migrated = True
        return migrated

    def _clone_geometry(self, geom):
        if geom is None:
            return None
        try:
            return QgsGeometry(geom)
        except Exception:
            return QgsGeometry.fromWkt(geom.asWkt())

    def _transform_geometry_to_crs(self, geom, source_crs, target_crs):
        cloned = self._clone_geometry(geom)
        if cloned is None:
            return None
        if source_crs and source_crs.isValid() and target_crs and target_crs.isValid() and source_crs != target_crs:
            try:
                transform = QgsCoordinateTransform(source_crs, target_crs, QgsProject.instance().transformContext())
                cloned.transform(transform)
            except Exception:
                return None
        return cloned
