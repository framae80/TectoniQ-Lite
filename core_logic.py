# -*- coding: utf-8 -*-
from qgis.core import QgsPoint, QgsVector, QgsWkbTypes

class SectionTransformer:
    def __init__(self):
        self.is_calibrated = False
        self.scale_x = 1.0  
        self.scale_y = 1.0 
        self.px_start = 0.0
        self.py_ref1 = 0.0
        self.z_ref1 = 0.0
        self.trace_geometry = None
        self.total_length = 0.0
        self.is_flipped = False  # NEW: flip state
        # As TectoniQ-3D: a positive-down section (time or depth) stores map Z = datum - value.
        self.positive_down = False
        self.datum = 0.0

    def set_trace_geometry(self, geometry):
        if geometry.type() != QgsWkbTypes.LineGeometry:
            raise ValueError("Geometry must be a LineString or MultiLineString.")
        self.trace_geometry = geometry
        self.total_length = geometry.length()

    def calibrate(self, px_start, px_end, py_ref1, py_ref2, z_val_1, z_val_2, trace_length):
        try:
            delta_px_x = px_end - px_start
            if delta_px_x == 0: raise ValueError("Horizontal pixel distance = 0")
            self.scale_x = trace_length / abs(delta_px_x) 

            delta_px_y = py_ref2 - py_ref1
            if delta_px_y == 0: raise ValueError("Vertical pixel distance = 0")
            
            delta_z = z_val_2 - z_val_1
            self.scale_y = delta_z / delta_px_y 

            self.px_start = px_start
            self.py_ref1 = py_ref1
            self.z_ref1 = z_val_1
            
            self.is_calibrated = True
            return True
        except Exception as e:
            print(f"Calibration Error: {e}")
            self.is_calibrated = False
            return False

    def get_aspect_ratio(self):
        if not self.is_calibrated or self.scale_y == 0: return 1.0
        return abs(self.scale_x / self.scale_y)

    def pixel_to_geology(self, px, py):
        if not self.is_calibrated: return None
        distance_m = (px - self.px_start) * self.scale_x
        # If flipped, reverse the distance
        if self.is_flipped:
            distance_m = self.total_length - distance_m
        z_geol = self.z_ref1 + (py - self.py_ref1) * self.scale_y
        return distance_m, z_geol

    def geology_to_pixel(self, distance_m, z_geol):
        if not self.is_calibrated: return None
        # If flipped, reverse the distance before computing the pixel
        if self.is_flipped:
            distance_m = self.total_length - distance_m
        px = (distance_m / self.scale_x) + self.px_start
        py = ((z_geol - self.z_ref1) / self.scale_y) + self.py_ref1
        return px, py

    def section_to_map(self, distance_m, z_geol):
        if self.trace_geometry is None: return None
        x_map, y_map = 0.0, 0.0
        
        if self.trace_geometry.isMultipart():
            multipoly = self.trace_geometry.asMultiPolyline()
            if not multipoly: return None
            first_part = multipoly[0]
            last_part = multipoly[-1]
        else:
            first_part = self.trace_geometry.asPolyline()
            last_part = first_part

        if distance_m < 0:
            if len(first_part) < 2: return None
            p0, p1 = first_part[0], first_part[1]
            vec_p0 = QgsVector(p0.x(), p0.y())
            vec_p1 = QgsVector(p1.x(), p1.y())
            direction = (vec_p1 - vec_p0).normalized()
            new_vec = vec_p0 + (direction * distance_m)
            x_map, y_map = new_vec.x(), new_vec.y()
            
        elif distance_m > self.total_length:
            if len(last_part) < 2: return None
            pn, pn_1 = last_part[-1], last_part[-2]
            vec_pn = QgsVector(pn.x(), pn.y())
            vec_pn_1 = QgsVector(pn_1.x(), pn_1.y())
            direction = (vec_pn - vec_pn_1).normalized()
            delta_dist = distance_m - self.total_length
            new_vec = vec_pn + (direction * delta_dist)
            x_map, y_map = new_vec.x(), new_vec.y()
            
        else:
            point_geom = self.trace_geometry.interpolate(distance_m)
            if point_geom.isEmpty(): return None
            point = point_geom.asPoint()
            x_map, y_map = point.x(), point.y()

        z_display = (self.datum - z_geol) if self.positive_down else z_geol
        return QgsPoint(x_map, y_map, z_display)

    def to_dict(self):
        return {
            "is_calibrated": self.is_calibrated,
            "scale_x": self.scale_x,
            "scale_y": self.scale_y,
            "px_start": self.px_start,
            "py_ref1": self.py_ref1,
            "z_ref1": self.z_ref1,
            "total_length": self.total_length,
            "is_flipped": self.is_flipped,
            "positive_down": self.positive_down,
        }

    def from_dict(self, data):
        self.is_calibrated = data.get("is_calibrated", False)
        self.scale_x = data.get("scale_x", 1.0)
        self.scale_y = data.get("scale_y", 1.0)
        self.px_start = data.get("px_start", 0.0)
        self.py_ref1 = data.get("py_ref1", 0.0)
        self.z_ref1 = data.get("z_ref1", 0.0)
        self.total_length = data.get("total_length", 0.0)
        self.is_flipped = data.get("is_flipped", False)
        self.positive_down = data.get("positive_down", False)
