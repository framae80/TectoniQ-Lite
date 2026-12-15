# -*- coding: utf-8 -*-
"""Lightweight dock composition for TectoniQ-Lite."""

from .dock.logic import DockLogicMixin
from .dock.ui import DockUiMixin
from .legacy_dock_widget import GeoSectionDigitizerDock as LegacyGeoSectionDigitizerDock


class GeoSectionDigitizerDock(DockLogicMixin, DockUiMixin, LegacyGeoSectionDigitizerDock):
    """Temporary thin wrapper around the legacy monolith.

    This keeps the plugin functional while the logic is progressively moved
    into the new package-oriented architecture.
    """

    def __init__(self, iface, parent=None):
        # set before the legacy __init__ builds the tabs (their slots read these)
        self._bound_map_feature_handlers = {}
        self._workspace_database = None
        self._workspace_database_writable = False
        self._pending_database_report = None
        # map digitizing (lines draped on a DEM) and map dips
        self.is_digitizing_on_map = False
        self.is_picking_dip_on_map = False
        self._map_digitize_layer = None
        self._map_digitize_layer_started_editing = False
        self._previous_map_tool = None
        self._previous_active_layer = None
        super().__init__(iface, parent)
        from .map_tools import DipPointMapTool

        self.tool_pick_dip_point = DipPointMapTool(self.iface.mapCanvas())
        self.tool_pick_dip_point.dipPointSelected.connect(self.on_dip_map_point_selected)
        self._add_objects_tab()

    def _add_objects_tab(self):
        """The Objects tab, after Digitize (as in TectoniQ-3D)."""
        from qgis.PyQt.QtWidgets import QWidget

        self.object_visibility = {}
        self.tab_objects = QWidget()
        self.tabs.insertTab(3, self.tab_objects, "4. Objects")
        for index in range(4, self.tabs.count()):
            text = self.tabs.tabText(index)
            if text[:1].isdigit() and ". " in text:
                self.tabs.setTabText(index, f"{index + 1}. {text.split('. ', 1)[1]}")
        self.setup_tab_objects()
        self.setWindowTitle("TectoniQ-Lite")
        self._workspace_dirty = False
        self._loading_workspace_ui = False
        self.workspace_crs_authid = ""

    def mark_workspace_dirty(self):
        if not getattr(self, "_loading_workspace_ui", False):
            self._workspace_dirty = True

    def clear_workspace_dirty(self):
        self._workspace_dirty = False

    def refresh_3d_sources(self):
        return None


    def update_mesh_layer_styles(self):
        return None
