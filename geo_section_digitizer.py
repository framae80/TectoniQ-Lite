# -*- coding: utf-8 -*-
"""
Created on Thu Feb 12 18:34:29 2026

@author: frama
"""

from qgis.PyQt.QtCore import Qt, QTimer, QSize
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction
from .dock_widget import GeoSectionDigitizerDock
import os

class GeoSectionDigitizer:
    DEFAULT_FLOATING_HEIGHT = 900

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.dock_widget = None
        self.action = None

    def _show_dock_floating(self, reset_size=False):
        if not self.dock_widget:
            return

        min_width = self.dock_widget.minimumSizeHint().width()
        if min_width <= 0:
            min_width = self.dock_widget.sizeHint().width()
        default_width = max(520, min(int(min_width), 860))
        default_size = QSize(default_width, max(self.DEFAULT_FLOATING_HEIGHT, self.dock_widget.sizeHint().height()))

        self.dock_widget.setFloating(True)
        if (
            reset_size
            or self.dock_widget.size().width() < max(500, int(default_size.width() * 0.8))
            or self.dock_widget.size().height() < 600
        ):
            self.dock_widget.resize(default_size)
        self.dock_widget.show()
        self.dock_widget.raise_()
        self.dock_widget.activateWindow()

    def _show_existing_dock(self):
        if not self.dock_widget:
            return
        self.dock_widget.show()
        if self.dock_widget.isFloating():
            self.dock_widget.raise_()
            self.dock_widget.activateWindow()

    def initGui(self):
        icon_path = os.path.join(self.plugin_dir, 'icon.png')
        self.action = QAction(QIcon(icon_path), "TectoniQ-Lite", self.iface.mainWindow())
        self.action.triggered.connect(self.run)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&TectoniQ-Lite", self.action)

    def unload(self):
        if self.dock_widget:
            # stop the edit modes and cut every connection to the workspace layers: after a reload
            # the layers stay in the project, the old dock does not
            for name in ("stop_all_editing_modes", "disconnect_layer_signals"):
                try:
                    getattr(self.dock_widget, name)()
                except Exception:
                    pass
            self.iface.removeDockWidget(self.dock_widget)
            self.dock_widget.deleteLater()
            self.dock_widget = None
        self.iface.removePluginMenu("&TectoniQ-Lite", self.action)
        self.iface.removeToolBarIcon(self.action)

    def run(self):
        created = False
        if not self.dock_widget:
            self.dock_widget = GeoSectionDigitizerDock(self.iface)
            self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock_widget)
            created = True
            self.dock_widget.closingPlugin.connect(self.on_dock_close)

        if created:
            self._show_dock_floating(reset_size=True)
            QTimer.singleShot(0, lambda: self._show_dock_floating(reset_size=True))
            return

        self._show_existing_dock()

    def on_dock_close(self):
        pass
