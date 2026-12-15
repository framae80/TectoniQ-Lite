# -*- coding: utf-8 -*-
from PyQt5.QtCore import pyqtSignal, Qt
from PyQt5.QtGui import QColor
from qgis.gui import QgsMapToolEmitPoint, QgsMapToolIdentifyFeature, QgsRubberBand
from qgis.core import QgsMapLayer, QgsPointXY, QgsWkbTypes
from qgis.utils import iface

class SelectTraceMapTool(QgsMapToolIdentifyFeature):
    # Updated signal: emits (Feature, Layer)
    traceSelected = pyqtSignal(object, object)  

    def __init__(self, canvas):
        super(SelectTraceMapTool, self).__init__(canvas)
        self.canvas = canvas
        self.rubber_band = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.rubber_band.setColor(QColor(255, 0, 0, 200))
        self.rubber_band.setWidth(3)
        self.setCursor(Qt.PointingHandCursor)

    def canvasReleaseEvent(self, event):
        active_layer = iface.activeLayer()
        if not active_layer or active_layer.type() != QgsMapLayer.VectorLayer or active_layer.geometryType() != QgsWkbTypes.LineGeometry:
            iface.messageBar().pushMessage("Error", "Select a linear vector layer in the TOC.", level=2)
            return

        found_features = self.identify(event.x(), event.y(), [active_layer], self.TopDownStopAtFirst)

        if found_features:
            feature = found_features[0].mFeature
            if feature.geometry().type() == QgsWkbTypes.LineGeometry:
                self.rubber_band.reset()
                self.rubber_band.setToGeometry(feature.geometry(), active_layer)
                self.rubber_band.show()
                # Emit the feature and the layer
                self.traceSelected.emit(feature, active_layer)
            else:
                iface.messageBar().pushMessage("Error", "Invalid geometry.", level=2)
        else:
            self.rubber_band.reset()
        
        super(SelectTraceMapTool, self).canvasReleaseEvent(event)

    def deactivate(self):
        self.rubber_band.reset()
        super(SelectTraceMapTool, self).deactivate()


# Copy of TectoniQ-3D map_tools.py DipPointMapTool.
class DipPointMapTool(QgsMapToolEmitPoint):
    dipPointSelected = pyqtSignal(object)

    def __init__(self, canvas):
        super(DipPointMapTool, self).__init__(canvas)
        self.canvas = canvas
        self.rubber_band = QgsRubberBand(self.canvas, QgsWkbTypes.PointGeometry)
        self.rubber_band.setColor(QColor(0, 120, 255, 220))
        self.rubber_band.setWidth(3)
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        point = self.toMapCoordinates(event.pos())
        self.rubber_band.reset(QgsWkbTypes.PointGeometry)
        self.rubber_band.addPoint(QgsPointXY(point.x(), point.y()))
        self.rubber_band.show()
        self.dipPointSelected.emit(point)
        super(DipPointMapTool, self).canvasReleaseEvent(event)

    def deactivate(self):
        self.rubber_band.reset(QgsWkbTypes.PointGeometry)
        super(DipPointMapTool, self).deactivate()
