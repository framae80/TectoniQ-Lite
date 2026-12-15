# -*- coding: utf-8 -*-
import os
import json
import math
import configparser
from datetime import datetime
from PyQt5.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
    QLabel, QDoubleSpinBox, QFileDialog, QGroupBox, QGraphicsView, 
    QGraphicsScene, QGraphicsPathItem, QGraphicsPixmapItem,
    QInputDialog, QFormLayout, QTabWidget, QTableWidget, QTableWidgetItem, 
    QListWidget, QListWidgetItem, QComboBox, QRadioButton, QHeaderView, QDialog, QLineEdit, QDialogButtonBox,
    QAbstractItemView, QTextEdit, QScrollArea,
    QGraphicsItemGroup, QGraphicsLineItem, QGraphicsTextItem, QSplitter, QCheckBox, QColorDialog,
    QSizePolicy, QMessageBox
)
from PyQt5.QtCore import Qt, pyqtSignal, QEvent, QPoint, QPointF, QVariant, QUrl
from PyQt5.QtGui import QPixmap, QPen, QColor, QPainterPath, QTransform, QFont, QBrush, QDesktopServices, QFontMetrics
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeature, 
                       QgsGeometry, QgsPoint, QgsPointXY, QgsField, QgsFields,
                       QgsLineString, QgsVectorFileWriter, QgsCoordinateTransformContext,
                       QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsWkbTypes, QgsRuleBasedRenderer, QgsLineSymbol)
from qgis.gui import QgsVertexMarker
from qgis.utils import iface

from .core_logic import SectionTransformer
from .map_tools import SelectTraceMapTool


class FeatureAttributesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Feature Attributes")
        self.layout = QFormLayout(self)
        self.name_edit = QLineEdit(self)
        self.desc_edit = QLineEdit(self)
        self.layout.addRow("Name:", self.name_edit)
        self.layout.addRow("Description:", self.desc_edit)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addRow(self.buttons)

    def get_values(self):
        return self.name_edit.text().strip(), self.desc_edit.text().strip()


class ElidedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setFullText(text)

    def setFullText(self, text):
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._update_elided_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elided_text()

    def _update_elided_text(self):
        metrics = QFontMetrics(self.font())
        available_width = max(self.contentsRect().width(), 10)
        QLabel.setText(self, metrics.elidedText(self._full_text, Qt.ElideMiddle, available_width))


class CustomSectionView(QGraphicsView):
    def __init__(self, scene, dock_widget=None):
        super().__init__(scene)
        self.dock = dock_widget
        self.x_labels = []  
        self.z_labels = []
        self.rubberband = None
        self.measure_line = None
        self.measure_text = None

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.update_labels_position()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_labels_position()

    def update_labels_position(self):
        if not self.x_labels and not self.z_labels: return
        top_left_scene = self.mapToScene(0, 0)
        for item, fixed_x in self.x_labels: item.setPos(fixed_x, top_left_scene.y())
        for item, fixed_y in self.z_labels: item.setPos(top_left_scene.x(), fixed_y)

    def leaveEvent(self, event):
        if self.dock and self.dock.map_marker: self.dock.map_marker.hide()
        super().leaveEvent(event)

    def get_clicked_marker_idx(self, event_pos):
        item = self.itemAt(event_pos)
        if item and self.dock:
            for rect, idx in getattr(self.dock, 'edit_markers', []):
                if rect == item: return idx
        return None

    def mouseMoveEvent(self, event):
        if not self.dock: return super().mouseMoveEvent(event)
            
        if self.dock._pan_active:
            delta = event.pos() - self.dock._pan_start_pos
            self.dock._pan_start_pos = event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return
            
        pos_scene = self.mapToScene(event.pos())
        res_geo, snapped_pos = self.dock.get_snapped_geology(pos_scene)
        if snapped_pos != pos_scene: pos_scene = snapped_pos 

        # --- LOGICA RIGHELLO ---
        if getattr(self.dock, 'is_measuring', False) and getattr(self.dock, 'measure_start_pt', None):
            if not self.measure_line:
                self.measure_line = self.scene().addLine(
                    self.dock.measure_start_pt.x(), self.dock.measure_start_pt.y(), 
                    pos_scene.x(), pos_scene.y(), 
                    QPen(QColor("cyan"), 2, Qt.DashLine)
                )
            else:
                self.measure_line.setLine(
                    self.dock.measure_start_pt.x(), self.dock.measure_start_pt.y(), 
                    pos_scene.x(), pos_scene.y()
                )
                self.measure_line.show()

            if self.dock.transformer.is_calibrated and self.dock.pixmap_item:
                p1_img = self.dock.pixmap_item.mapFromScene(self.dock.measure_start_pt)
                p2_img = self.dock.pixmap_item.mapFromScene(pos_scene)
                res1 = self.dock.transformer.pixel_to_geology(p1_img.x(), p1_img.y())
                res2 = self.dock.transformer.pixel_to_geology(p2_img.x(), p2_img.y())

                if res1 and res2:
                    dist = math.hypot(res2[0]-res1[0], res2[1]-res1[1])
                    dx = abs(res2[0]-res1[0])
                    dz = abs(res2[1]-res1[1])
                    
                    if not self.measure_text:
                        self.measure_text = self.scene().addText("")
                        self.measure_text.setDefaultTextColor(QColor("cyan"))
                        font = self.measure_text.font()
                        font.setBold(True); font.setPointSize(12)
                        self.measure_text.setFont(font)
                        from PyQt5.QtWidgets import QGraphicsItem
                        self.measure_text.setFlag(QGraphicsItem.ItemIgnoresTransformations)
                        self.measure_text.setZValue(1000)
                        
                    self.measure_text.setPos(pos_scene.x() + 15, pos_scene.y() + 15)
                    self.measure_text.setPlainText(f"Dist: {dist:.1f} m\n  dx: {dx:.1f} m\n  dz: {dz:.1f} m")
                    self.measure_text.show()
            return
        # ------------------------------

        if self.dock.dragged_vertex_idx is not None and not (event.buttons() & Qt.LeftButton):
            # the release was never received (e.g. a dialog or another window took it): cancel the drag
            self.dock.dragged_vertex_idx = None
            self._vertex_drag_start = None
            self.dock.draw_edit_markers()

        if self.dock.dragged_vertex_idx is not None:
            for rect, idx in getattr(self.dock, 'edit_markers', []):
                if idx == self.dock.dragged_vertex_idx:
                    rect.setPos(pos_scene)
                    break
            self.dock.map_marker.hide()
            return

        if self.dock.is_digitizing and len(self.dock.temp_scene_points) > 0:
            last_pt = self.dock.temp_scene_points[-1]
            if not self.rubberband:
                pen = QPen(QColor("red"), 2, Qt.DashLine)
                self.rubberband = self.scene().addLine(last_pt.x(), last_pt.y(), pos_scene.x(), pos_scene.y(), pen)
            else:
                self.rubberband.setLine(last_pt.x(), last_pt.y(), pos_scene.x(), pos_scene.y())
                self.rubberband.show()
        elif self.rubberband:
            self.rubberband.hide()

        if self.dock.transformer.is_calibrated and res_geo:
            pt3d = self.dock.transformer.section_to_map(res_geo[0], res_geo[1])
            if pt3d:
                self.dock.map_marker.setCenter(QgsPointXY(pt3d.x(), pt3d.y()))
                self.dock.map_marker.show()
            else: self.dock.map_marker.hide()
        else: self.dock.map_marker.hide()
            
        super().mouseMoveEvent(event)

    def wheelEvent(self, event):
        sf = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(sf, sf)
        self.update_labels_position()

    def mouseDoubleClickEvent(self, event):
        if not self.dock: return super().mouseDoubleClickEvent(event)
        if event.button() == Qt.LeftButton and self.dock.radio_mode_edit.isChecked() and len(getattr(self.dock, 'selected_feat_ids', [])) == 1:
            pos_scene = self.mapToScene(event.pos())
            self.dock.insert_vertex_at(pos_scene)
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if not self.dock: return super().mousePressEvent(event)
            
        if event.button() == Qt.MiddleButton:
            self.dock._pan_active = True
            self.dock._pan_start_pos = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            return
            
        if not self.dock.pixmap_item: return super().mousePressEvent(event)
            
        pos_scene = self.mapToScene(event.pos())
        pos_img = self.dock.pixmap_item.mapFromScene(pos_scene)

        if event.button() == Qt.LeftButton:
            # --- MEASUREMENT (click to start, click to lock) ---
            if getattr(self.dock, 'is_measuring', False):
                res, snapped_pos = self.dock.get_snapped_geology(pos_scene)
                if getattr(self.dock, 'measure_start_pt', None) is None:
                    # First click: start measurement and clear the previous one
                    self.dock.measure_start_pt = snapped_pos
                    if self.measure_line: self.measure_line.hide()
                    if self.measure_text: self.measure_text.hide()
                else:
                    # Second click: lock the measurement
                    self.dock.measure_start_pt = None
                return
            # ---------------------------------
                
            if self.dock.calib_step:
                self.dock.handle_calib_click(pos_img.x(), pos_img.y())
                return
            
            if self.dock.radio_mode_edit.isChecked():
                clicked_idx = self.get_clicked_marker_idx(event.pos())
                if clicked_idx is not None:
                    self.dock.dragged_vertex_idx = clicked_idx
                    self._vertex_drag_start = event.pos()
                else:
                    add_to_sel = bool(event.modifiers() & Qt.ControlModifier)
                    self.dock.select_feature_at(pos_scene, add_to_selection=add_to_sel)
                return
                
            elif self.dock.is_digitizing:
                self.dock.add_vertex(pos_scene) 
                return
                
        elif event.button() == Qt.RightButton:
            if self.dock.radio_mode_edit.isChecked() and len(getattr(self.dock, 'selected_feat_ids', [])) == 1:
                clicked_idx = self.get_clicked_marker_idx(event.pos())
                if clicked_idx is not None:
                    self.dock.delete_vertex(clicked_idx)
                return
            elif self.dock.is_digitizing:
                self.dock.finish_geometry()
                return
            elif getattr(self.dock, 'is_measuring', False):
                # Annulla la misura col tasto destro e spegne il tool
                self.dock.canvas_window.btn_measure.setChecked(False)
                self.dock.toggle_measure_tool()
                return
            
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.dock: return super().mouseReleaseEvent(event)
            
        if event.button() == Qt.MiddleButton:
            self.dock._pan_active = False
            self.setCursor(Qt.CrossCursor if self.dock.is_digitizing else Qt.ArrowCursor)
            return
            
        elif event.button() == Qt.LeftButton and self.dock.dragged_vertex_idx is not None:
            self._finish_vertex_drag(event.pos())
            return
            
        super().mouseReleaseEvent(event)

    def _finish_vertex_drag(self, view_pos):
        """Drop the dragged vertex. Whatever happens, the vertex is released from the pointer."""
        vertex_idx = self.dock.dragged_vertex_idx
        start = getattr(self, "_vertex_drag_start", None)
        self._vertex_drag_start = None
        try:
            # a click on a vertex without moving it changes nothing
            if start is None or (view_pos - start).manhattanLength() >= 3:
                # still flagged as dragged here: the line does not snap to itself
                res, _pos = self.dock.get_snapped_geology(self.mapToScene(view_pos))
                if res:
                    self.dock.move_selected_vertex(vertex_idx, res[0], res[1])
        finally:
            self.dock.dragged_vertex_idx = None
            self.dock.draw_edit_markers()


class SectionCanvasWindow(QDialog):
    def __init__(self, dock_widget, parent=None):
        super().__init__(parent)
        self.dock_widget = dock_widget
        self.setWindowTitle("GeoDigitizer Lite Canvas")
        self.setWindowFlags(Qt.Window | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint | Qt.WindowCloseButtonHint)
        self.resize(1200, 700)
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        hbox = QHBoxLayout()
        hbox.setContentsMargins(10, 5, 10, 5)
        
        self.chk_grid = QCheckBox("Show Grid")
        self.chk_grid.setChecked(True)
        self.chk_grid.stateChanged.connect(self.dock_widget.toggle_grid)
        
        self.chk_snap = QCheckBox("Snap")
        self.chk_snap.setChecked(True)

        self.btn_measure = QPushButton("Measure (M)")
        self.btn_measure.setCheckable(True)
        self.btn_measure.clicked.connect(self.dock_widget.toggle_measure_tool)
        
        # --- NEW: PURELY VISUAL FLIP VIEW BUTTON ---
        self.btn_flip_view = QPushButton("Flip View")
        self.btn_flip_view.setCheckable(True)
        self.btn_flip_view.clicked.connect(self.dock_widget.toggle_view_flip)
        # --------------------------------------------------
        
        self.lbl_current_sec = QLabel("No active section")
        self.lbl_current_sec.setStyleSheet("font-weight: bold; color: #333;")
        
        self.btn_undo = QPushButton("⎌ Undo (Backspace)")
        self.btn_undo.clicked.connect(self.dock_widget.undo_last_vertex)
        self.btn_cancel = QPushButton("Cancel Line (Esc)")
        self.btn_cancel.clicked.connect(self.dock_widget.cancel_digitizing)
        self.btn_save = QPushButton("Save Line (Enter)")
        self.btn_save.setStyleSheet("font-weight: bold; color: darkgreen;")
        self.btn_save.clicked.connect(self.dock_widget.finish_geometry)
        
        self.btn_join = QPushButton("Join Selected Lines")
        self.btn_join.setStyleSheet("font-weight: bold; color: #0055ff; background-color: #e6f0ff;")
        self.btn_join.clicked.connect(self.dock_widget.join_selected_features)
        
        self.btn_undo.setVisible(False)
        self.btn_cancel.setVisible(False)
        self.btn_save.setVisible(False)
        self.btn_join.setVisible(False)
        
        hbox.addWidget(self.chk_grid)
        hbox.addWidget(self.chk_snap)
        hbox.addWidget(self.btn_measure)
        hbox.addWidget(self.btn_flip_view) # Aggiunto alla barra
        hbox.addStretch()
        hbox.addWidget(self.btn_join)
        hbox.addWidget(self.btn_undo)
        hbox.addWidget(self.btn_cancel)
        hbox.addWidget(self.btn_save)
        hbox.addSpacing(20)
        hbox.addWidget(self.lbl_current_sec)
        
        self.layout.addLayout(hbox)
        self.layout.addWidget(self.dock_widget.view)
        self.lbl_selection_status = QLabel("")
        self.lbl_selection_status.setStyleSheet("color: #8a2be2; padding: 2px 10px;")
        self.lbl_selection_status.setVisible(False)
        self.layout.addWidget(self.lbl_selection_status)

    def set_selection_status(self, text):
        """Selected lines that are not in this section are named here (the section is not switched)."""
        self.lbl_selection_status.setText(text or "")
        self.lbl_selection_status.setVisible(bool(text))
        
    def set_section_title(self, title):
        self.lbl_current_sec.setText(f"Active Section: {title}")
        self.setWindowTitle(f"GeoSection Canvas - {title}")

    def closeEvent(self, event):
        self.hide()
        event.ignore()

    def toggle_digitize_tools(self, is_digitizing):
        self.btn_undo.setVisible(is_digitizing)
        self.btn_cancel.setVisible(is_digitizing)
        self.btn_save.setVisible(is_digitizing)
        
    def toggle_join_tool(self, show):
        """Show the Join button when exactly two lines are selected."""
        self.btn_join.setVisible(show)


class GeoSectionDigitizerDock(QDockWidget):
    closingPlugin = pyqtSignal()

    def __init__(self, iface, parent=None):
        super(GeoSectionDigitizerDock, self).__init__(parent)
        self.iface = iface
        self.setWindowTitle("GeoDigitizer Lite")
        
        self.transformer = SectionTransformer()
        self.tool_select_trace = SelectTraceMapTool(self.iface.mapCanvas())
        self.tool_select_trace.traceSelected.connect(self.on_trace_selected)
        
        self.workspace_path = ""
        self.strat_scheme = []
        self.workspace_sections = {} 
        self.section_configs = {} 
        self.temp_selected_feature = None 
        
        self.map_marker = QgsVertexMarker(self.iface.mapCanvas())
        self.map_marker.setColor(QColor(255, 0, 0))
        self.map_marker.setIconSize(10)
        self.map_marker.setIconType(QgsVertexMarker.ICON_X)
        self.map_marker.setPenWidth(3)
        self.map_marker.hide()

        self.pixmap_item = None
        self.grid_group = None
        self.grid_lines = []
        self.feature_group = None
        self.canvas_window = None 
        
        self.calib_step = None
        self.trace_length_geo = 0.0
        self.calib_pts = {'start_x': None, 'end_x': None, 'z1_y': None, 'z2_y': None}
        
        # --- EDITING STATE ---
        self.is_digitizing = False
        self.selected_feat_id = None
        self.dragged_vertex_idx = None
        self.edit_markers = [] # Store tuple (QGraphicsRectItem, vertex_index)
        
        self._pan_active = False
        self._pan_start_pos = QPoint()
        
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []
        self.temp_markers_group = []
        self.current_path_item = None
        
        self.layer_section_2d = None
        self.layer_map_3d = None

        self.init_ui()
        # self.view.viewport().installEventFilter(self)

    def init_ui(self):
        main_widget = QWidget()
        layout = QVBoxLayout()
        main_widget.setLayout(layout)
        self.setWidget(main_widget)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 6)
        header_layout.setSpacing(12)

        self.lbl_plugin_logo = QLabel()
        self.lbl_plugin_logo.setAlignment(Qt.AlignCenter)
        self.lbl_plugin_logo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        logo_path = os.path.join(os.path.dirname(__file__), "icon.png")
        logo_pixmap = QPixmap(logo_path)
        if not logo_pixmap.isNull():
            self.lbl_plugin_logo.setPixmap(logo_pixmap.scaledToHeight(56, Qt.SmoothTransformation))
            self.lbl_plugin_logo.setToolTip("TectoniQ-Lite")

        self.lbl_plugin_header = QLabel(
            "<div style='font-size:22px; font-weight:700; color:#17324a;'>TectoniQ-Lite</div>"
            "<div style='font-size:11px; color:#5c6b78;'>Cross-section digitizing for QGIS</div>"
        )
        self.lbl_plugin_header.setTextFormat(Qt.RichText)
        self.lbl_plugin_header.setWordWrap(True)
        self.lbl_plugin_header.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        header_layout.addWidget(self.lbl_plugin_logo)
        header_layout.addWidget(self.lbl_plugin_header, 1)
        layout.addLayout(header_layout)

        self.tabs = QTabWidget()
        self.tab_workspace = QWidget()
        self.tab_calib = QWidget()
        self.tab_digitize = QWidget()
        self.tab_utilities = QWidget()
        self.tab_about = QWidget()
        
        self.tabs.addTab(self.tab_workspace, "1. Workspace")
        self.tabs.addTab(self.tab_calib, "2. Calibration")
        self.tabs.addTab(self.tab_digitize, "3. Digitize")
        self.tabs.addTab(self.tab_utilities, "4. Utilities")
        self.tabs.addTab(self.tab_about, "5. About")
        
        # The scene and view are created and sent DIRECTLY to the floating window
        self.scene = QGraphicsScene()
        # NOTE: We now pass "self" to the view so it can access the plugin variables!
        self.view = CustomSectionView(self.scene, dock_widget=self) 
        self.view.setDragMode(QGraphicsView.NoDrag)
        self.view.setCursor(Qt.ArrowCursor)
        self.view.setMouseTracking(True)
        self.view.setRenderHint(0) 
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.view.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        
        self.canvas_window = SectionCanvasWindow(self, self.iface.mainWindow())

        self.setup_tab_workspace()
        self.setup_tab_calibration()
        self.setup_tab_digitize()
        self.setup_tab_utilities()
        self.setup_tab_about()
        
        layout.addWidget(self.tabs)
        

    def toggle_measure_tool(self):
        """Enable or disable the ruler tool."""
        if not hasattr(self, 'is_measuring'):
            self.is_measuring = False
            self.measure_start_pt = None
            
        self.is_measuring = self.canvas_window.btn_measure.isChecked()
        
        if self.is_measuring:
            self.view.setCursor(Qt.CrossCursor)
            # Turn off the digitizer if it was active to avoid conflicts
            if getattr(self, 'is_digitizing', False):
                self.toggle_digitizer()
        else:
            self.view.setCursor(Qt.ArrowCursor)
            self.measure_start_pt = None
            if hasattr(self.view, 'measure_line') and self.view.measure_line:
                self.view.measure_line.hide()
            if hasattr(self.view, 'measure_text') and self.view.measure_text:
                self.view.measure_text.hide()
                
    def toggle_view_flip(self):
        """Enable or disable the visual camera flip without touching the data."""
        if not hasattr(self, 'is_view_flipped'):
            self.is_view_flipped = False
            
        self.is_view_flipped = self.canvas_window.btn_flip_view.isChecked()
        self.apply_view_transform()

    def apply_view_transform(self):
        """Apply scaling and optional mirroring to the view camera."""
        if not self.transformer.is_calibrated:
            return
            
        self.view.resetTransform()
        
        # Se la vista è flippata, la scala X diventa negativa!
        scale_x = -1.0 if getattr(self, 'is_view_flipped', False) else 1.0
        
        self.view.scale(scale_x, self.transformer.get_aspect_ratio())
        self.view.update_labels_position()

    def show_canvas_window(self):
        """Restore, unlock, and bring the section window to the front."""
        try:
            if not self.canvas_window:
                self.canvas_window = SectionCanvasWindow(self, self.iface.mainWindow())
            
            # 1. Force the window out of the minimized state
            self.canvas_window.showNormal()
            
            # 2. Show it and bring it above the other windows
            self.canvas_window.show()
            self.canvas_window.raise_()
            
            # 3. Ask the operating system to give it focus
            self.canvas_window.activateWindow()
            
        except RuntimeError:
            # Scudo Anti-Crash: se la finestra è stata distrutta in background da QGIS, la ricrea al volo
            self.canvas_window = SectionCanvasWindow(self, self.iface.mainWindow())
            self.canvas_window.showNormal()
            self.canvas_window.raise_()
            self.canvas_window.activateWindow()

    def set_btn_color(self, btn, color_hex):
        if not color_hex: color_hex = "#ffffff"
        btn.setStyleSheet(f"background-color: {color_hex}; border: 1px solid gray; border-radius: 4px; min-height: 20px;")
        btn.setProperty("hex_color", color_hex)

    def pick_color(self, btn):
        current_color = QColor(btn.property("hex_color"))
        new_color = QColorDialog.getColor(current_color, self, "Select Color")
        if new_color.isValid():
            self.set_btn_color(btn, new_color.name())
            self.render_existing_features() 

    def setup_tab_calibration(self):
        layout = QVBoxLayout()
        self.btn_show_canvas_cal = QPushButton("Open Section Window")
        self.btn_show_canvas_cal.clicked.connect(self.show_canvas_window)
        layout.addWidget(self.btn_show_canvas_cal)

        form_calib_in = QFormLayout()
        self.combo_calib_sec = QComboBox()
        self.combo_calib_sec.currentTextChanged.connect(self.on_section_combo_changed)
        self.btn_img = QPushButton("Load Image")
        self.btn_img.clicked.connect(self.load_image_dialog)
        form_calib_in.addRow("Target Section:", self.combo_calib_sec)
        form_calib_in.addRow("Raster Image:", self.btn_img)
        layout.addLayout(form_calib_in)
        
        grp_cal = QGroupBox("Reference Mapping")
        vbox_cal = QVBoxLayout()
        hbox_btns = QHBoxLayout()
        
        self.btn_start = QPushButton("Start (A)"); self.btn_start.setCheckable(True)
        self.btn_end = QPushButton("End (B)"); self.btn_end.setCheckable(True)
        self.btn_z1 = QPushButton("Ref Z1"); self.btn_z1.setCheckable(True)
        self.btn_z2 = QPushButton("Ref Z2"); self.btn_z2.setCheckable(True)
        for b in [self.btn_start, self.btn_end, self.btn_z1, self.btn_z2]:
            b.setFixedWidth(80)
            hbox_btns.addWidget(b)
        
        self.lbl_cal_status = QLabel("Ready.")
        self.lbl_cal_status.setStyleSheet("color: gray; font-style: italic;")
        
        hbox_z_vals = QHBoxLayout()
        self.spin_z1 = QDoubleSpinBox(); self.spin_z1.setPrefix("Z1: "); self.spin_z1.setRange(-99999, 99999); self.spin_z1.setValue(0)
        self.spin_z2 = QDoubleSpinBox(); self.spin_z2.setPrefix("Z2: "); self.spin_z2.setRange(-99999, 99999); self.spin_z2.setValue(-2000)
        hbox_z_vals.addWidget(self.spin_z1)
        hbox_z_vals.addWidget(self.spin_z2)

        self.btn_apply_cal = QPushButton("Approve Calibration & Scale Image")
        self.btn_apply_cal.setEnabled(False)
        self.btn_apply_cal.clicked.connect(self.finalize_calibration)

        self.btn_start.clicked.connect(lambda: self.set_calib_mode('start'))
        self.btn_end.clicked.connect(lambda: self.set_calib_mode('end'))
        self.btn_z1.clicked.connect(lambda: self.set_calib_mode('z1'))
        self.btn_z2.clicked.connect(lambda: self.set_calib_mode('z2'))

        # NEW BUTTON: Reverse X Direction (FLIP)
        self.btn_flip = QPushButton("Invert X Direction (Flip Section)")
        self.btn_flip.setEnabled(False)
        self.btn_flip.clicked.connect(self.flip_active_section)

        vbox_cal.addLayout(hbox_btns)
        vbox_cal.addWidget(self.lbl_cal_status)
        vbox_cal.addLayout(hbox_z_vals)
        vbox_cal.addWidget(self.btn_apply_cal)
        vbox_cal.addWidget(self.btn_flip)
        grp_cal.setLayout(vbox_cal)
        
        layout.addWidget(grp_cal)
        layout.addStretch()
        self.tab_calib.setLayout(layout)

    def get_plugin_metadata(self):
        metadata_path = os.path.join(os.path.dirname(__file__), "metadata.txt")
        metadata = {
            "name": "GeoDigitizer Lite",
            "author": "[to be defined]",
            "version": "[to be defined]",
            "description": "[Add a short plugin description here.]",
            "year": "[to be defined]"
        }

        if not os.path.exists(metadata_path):
            return metadata

        parser = configparser.ConfigParser()
        parser.read(metadata_path, encoding="utf-8")

        if parser.has_section("general"):
            general = parser["general"]
            metadata["name"] = general.get("name", metadata["name"]).strip() or metadata["name"]
            metadata["author"] = general.get("author", metadata["author"]).strip() or metadata["author"]
            metadata["version"] = general.get("version", metadata["version"]).strip() or metadata["version"]
            metadata["description"] = general.get("description", metadata["description"]).strip() or metadata["description"]

        metadata["year"] = str(datetime.fromtimestamp(os.path.getmtime(metadata_path)).year)
        return metadata

    def setup_tab_about(self):
        layout = QVBoxLayout()
        metadata = self.get_plugin_metadata()

        self.txt_about_info = QTextEdit()
        self.txt_about_info.setReadOnly(True)
        self.txt_about_info.setPlainText(
            f"{metadata['name']}\n\n"
            f"Author: {metadata['author']}\n"
            f"Version: {metadata['version']}\n"
            f"Year: {metadata['year']}\n"
            "Copyright (C) 2026 Francesco E. Maesano (SismoLab-3D, INGV)\n"
            "License: GNU General Public License, version 3 (GPL-3.0).\n"
            "This program comes with no warranty. See the LICENSE file in the plugin folder.\n\n"
            "Short description:\n"
            f"{metadata['description']}"
        )
        layout.addWidget(self.txt_about_info)

        self.btn_help = QPushButton("Help")
        self.btn_help.clicked.connect(self.open_help_pdf)
        layout.addWidget(self.btn_help)

        layout.addStretch()
        self.tab_about.setLayout(layout)

    def open_help_pdf(self):
        pdf_path = os.path.join(os.path.dirname(__file__), "docs", "GeoDigitizerLite_Help.pdf")
        if not os.path.exists(pdf_path):
            QMessageBox.information(
                self,
                "Help",
                f"Il file PDF della documentazione non e' ancora disponibile.\n\nPercorso previsto:\n{pdf_path}"
            )
            return

        QDesktopServices.openUrl(QUrl.fromLocalFile(pdf_path))

    def on_mode_changed(self):
        if self.radio_mode_edit.isChecked():
            self.btn_dig.setEnabled(False) 
            self.grp_draw.setEnabled(False)
            self.grp_attr.setEnabled(False)
            if self.is_digitizing: self.toggle_digitizer() 
            self.view.setCursor(Qt.ArrowCursor)
        else:
            self.btn_dig.setEnabled(self.transformer.is_calibrated)
            self.grp_draw.setEnabled(True)
            self.grp_attr.setEnabled(True)
            self.clear_edit_markers()
            self.selected_feat_id = None
            self.grp_edit.setEnabled(False)
            self.render_existing_features()

    def on_section_combo_changed(self, sec_name):
        self.set_active_section(sec_name)

    def set_active_section(self, sec_name):
        if not sec_name: return
        
        for combo in [self.combo_calib_sec, self.combo_dig_sec]:
            if combo.currentText() != sec_name:
                combo.blockSignals(True)
                combo.setCurrentText(sec_name)
                combo.blockSignals(False)
                
        self.selected_feat_ids = []
        self.dragged_vertex_idx = None
        self.edit_markers = []
        self.grp_edit.setEnabled(False)
        self.grid_lines = []
        self.view.x_labels = []
        self.view.z_labels = []
        self.current_path_item = None
        self.temp_markers_group = []
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []
        
        # --- CRASH FIX: detach pointers before C++ destroys the scene ---
        if self.view:
            self.view.rubberband = None
            self.view.measure_line = None
            self.view.measure_text = None
        # ------------------------------------------------------------------------
        
        self.scene.clear()
        
        self.scene.clear()
        
        self.grid_group = None
        self.feature_group = None
        self.pixmap_item = None
        
        self.canvas_window.set_section_title(sec_name)
        conf = self.section_configs.get(sec_name, {})
        img_path = conf.get("image_path", "")
        
        wkt = conf.get("trace_wkt", "")
        if wkt:
            geom = QgsGeometry.fromWkt(wkt)
            self.transformer.set_trace_geometry(geom)
            self.trace_length_geo = geom.length()
        elif sec_name in self.workspace_sections:
            feat = self.workspace_sections[sec_name]
            self.transformer.set_trace_geometry(feat.geometry())
            self.trace_length_geo = feat.geometry().length()
            conf["trace_wkt"] = feat.geometry().asWkt()
        else:
            self.transformer.trace_geometry = None
            self.trace_length_geo = 0.0
            self.iface.messageBar().pushMessage(
                "Missing Geometry", 
                f"The trace for '{sec_name}' is not in the saved file.", level=2
            )
        
        if img_path and os.path.exists(img_path):
            self.pixmap_item = QGraphicsPixmapItem(QPixmap(img_path))
            self.scene.addItem(self.pixmap_item)
            self.view.fitInView(self.pixmap_item, Qt.KeepAspectRatio)
            self.pixmap_item.setTransformationMode(Qt.SmoothTransformation)
            
            calib_dict = conf.get("calibration", {})
            if calib_dict and calib_dict.get("is_calibrated"):
                self.transformer.from_dict(calib_dict)
                self.calib_pts = conf.get("calib_pts", {'start_x': None, 'end_x': None, 'z1_y': None, 'z2_y': None})
                self.spin_z1.setValue(conf.get("z1", 0))
                self.spin_z2.setValue(conf.get("z2", -2000))
                
                self.is_view_flipped = False
                if self.canvas_window:
                    self.canvas_window.btn_flip_view.setChecked(False)
                self.apply_view_transform()
                if self.transformer.is_flipped:
                    w = self.pixmap_item.pixmap().width()
                    self.pixmap_item.setTransform(QTransform.fromScale(-1.0, 1.0))
                    self.pixmap_item.setPos(w, 0)
                    self.btn_flip.setStyleSheet("background-color: #ffcccc; font-weight: bold; color: darkred;")
                else:
                    self.pixmap_item.setTransform(QTransform())
                    self.pixmap_item.setPos(0, 0)
                    self.btn_flip.setStyleSheet("")
                self.draw_grid()
                self.render_existing_features()
                
                # Enable the buttons
                if self.radio_mode_draw.isChecked():
                    self.btn_dig.setEnabled(True)
                self.btn_flip.setEnabled(True)
                
                # Cambia il colore del bottone se è attualmente specchiata
                if self.transformer.is_flipped:
                    self.btn_flip.setStyleSheet("background-color: #ffcccc; font-weight: bold; color: darkred;")
                else:
                    self.btn_flip.setStyleSheet("")
            else:
                self.transformer.is_calibrated = False
                self.btn_dig.setEnabled(False)
                self.btn_flip.setEnabled(False)
                self.calib_pts = {'start_x': None, 'end_x': None, 'z1_y': None, 'z2_y': None}
            
            self.show_canvas_window()
        else:
            self.transformer.is_calibrated = False
            self.btn_dig.setEnabled(False)
            self.btn_flip.setEnabled(False)
            self.calib_pts = {'start_x': None, 'end_x': None, 'z1_y': None, 'z2_y': None}

    def set_workspace(self):
        path = QFileDialog.getExistingDirectory(self, "Select Workspace Directory")
        if not path: return
        self.workspace_path = path
        self.lbl_ws_path.setFullText(path)
        for folder in ['shp', 'raster', 'symbol']:
            os.makedirs(os.path.join(path, folder), exist_ok=True)
        self.load_workspace_config()

    def activate_trace_tool(self):
        self.iface.mapCanvas().setMapTool(self.tool_select_trace)

    def on_trace_selected(self, feature, layer):
        self.temp_selected_feature = feature
        self.lbl_layer_name.setText(layer.name())
        self.combo_trace_id.clear()
        self.combo_trace_id.addItems([f.name() for f in layer.fields()])
        self.btn_add_section.setEnabled(True)
        self.iface.mapCanvas().unsetMapTool(self.tool_select_trace)

    def add_section_to_workspace(self):
        if not self.temp_selected_feature: return
        id_field = self.combo_trace_id.currentText()
        sec_id = str(self.temp_selected_feature[id_field]) if id_field else "Unknown"
        sec_name = f"{self.lbl_layer_name.text()} - {sec_id}"
        
        self.workspace_sections[sec_name] = self.temp_selected_feature
        
        if sec_name not in self.section_configs:
            self.section_configs[sec_name] = {}
            self.list_sections.addItem(sec_name)
            self.combo_calib_sec.addItem(sec_name)
            self.combo_dig_sec.addItem(sec_name)
            
        self.section_configs[sec_name]["trace_wkt"] = self.temp_selected_feature.geometry().asWkt()
            
        self.set_active_section(sec_name)
        self.temp_selected_feature = None
        self.btn_add_section.setEnabled(False)
        self.lbl_layer_name.setText("None")
        self.combo_trace_id.clear()
        
    def remove_selected_section(self):
        """Delete a section from the workspace and remove all associated vectors from the GeoPackage."""
        current_item = self.list_sections.currentItem()
        if not current_item:
            self.iface.messageBar().pushMessage("Warning", "Select a section from the list to remove it.", level=1)
            return
        
        sec_name = current_item.text()
        
        # Ask the user for confirmation
        reply = QMessageBox.question(
            self, 'Delete Confirmation', 
            f"Are you sure you want to delete section '{sec_name}'?\n\nWARNING: All 2D and 3D geometries drawn on this section will also be permanently deleted!", 
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            # 1. Remove it from lists and combo boxes
            row = self.list_sections.row(current_item)
            self.list_sections.takeItem(row)
            
            idx_cal = self.combo_calib_sec.findText(sec_name)
            if idx_cal >= 0: self.combo_calib_sec.removeItem(idx_cal)
            
            idx_dig = self.combo_dig_sec.findText(sec_name)
            if idx_dig >= 0: self.combo_dig_sec.removeItem(idx_dig)
            
            # 2. Remove it from JSON-backed memory
            if sec_name in self.section_configs:
                del self.section_configs[sec_name]
            if sec_name in self.workspace_sections:
                del self.workspace_sections[sec_name]
                
            # 3. Physically delete the associated vectors from the GeoPackage
            if self.layer_section_2d and self.layer_map_3d:
                self.layer_section_2d.startEditing()
                self.layer_map_3d.startEditing()
                
                ids_2d = [f.id() for f in self.layer_section_2d.getFeatures() if f["Section"] == sec_name]
                ids_3d = [f.id() for f in self.layer_map_3d.getFeatures() if f["Section"] == sec_name]
                
                if ids_2d: self.layer_section_2d.deleteFeatures(ids_2d)
                if ids_3d: self.layer_map_3d.deleteFeatures(ids_3d)
                
                self.layer_section_2d.commitChanges()
                self.layer_map_3d.commitChanges()
            
            # 4. Save the workspace to make the changes permanent
            self.save_workspace_config()
            
            # 5. Clear the on-screen view if the deleted section was the active one
            if self.combo_dig_sec.currentText() == "":
                self.scene.clear()
                self.pixmap_item = None
                if self.canvas_window:
                    self.canvas_window.set_section_title("No active section")
            
            self.iface.messageBar().pushMessage("Deleted", f"Section '{sec_name}' was deleted successfully.", level=0)

    def load_image_dialog(self):
        fname, _ = QFileDialog.getOpenFileName(self, "Open Raster Section", "", "Images (*.png *.jpg *.tif)")
        if fname:
            active_sec = self.combo_calib_sec.currentText()
            if not active_sec:
                self.iface.messageBar().pushMessage("Error", "Select a section first.", level=2)
                return
                
            # --- NEW: SAFETY BLOCK ---
            if active_sec in self.section_configs and self.section_configs[active_sec].get("calibration", {}).get("is_calibrated"):
                reply = QMessageBox.question(
                    self, 
                    "Warning", 
                        "This section is already calibrated.\n\nIf you load a new image, the previous calibration will be permanently deleted.\nDo you want to continue anyway?",
                    QMessageBox.Yes | QMessageBox.No, 
                    QMessageBox.No
                )
                if reply == QMessageBox.No:
                    return # Cancel everything and keep your calibration!
            # ----------------------------------

            if active_sec not in self.section_configs:
                self.section_configs[active_sec] = {}
                
            self.section_configs[active_sec]["image_path"] = fname
            self.section_configs[active_sec]["calibration"] = {} # Reset the calibration only after confirmation
            self.set_active_section(active_sec)

    def set_calib_mode(self, mode):
        for b in [self.btn_start, self.btn_end, self.btn_z1, self.btn_z2]: b.setChecked(False)
        self.calib_step = mode
        if not mode: return
        {'start': self.btn_start, 'end': self.btn_end, 'z1': self.btn_z1, 'z2': self.btn_z2}[mode].setChecked(True)

    def handle_calib_click(self, px, py):
        if self.calib_step == 'start': self.calib_pts['start_x'] = px
        elif self.calib_step == 'end': self.calib_pts['end_x'] = px
        elif self.calib_step == 'z1': self.calib_pts['z1_y'] = py
        elif self.calib_step == 'z2': self.calib_pts['z2_y'] = py
        
        txt = f"Pts: StartX={self.calib_pts['start_x'] or '-'} | EndX={self.calib_pts['end_x'] or '-'} | Z1_Y={self.calib_pts['z1_y'] or '-'} | Z2_Y={self.calib_pts['z2_y'] or '-'}"
        self.lbl_cal_status.setText(txt)
        self.set_calib_mode(None)
        self.check_calibration_ready()

    def check_calibration_ready(self):
        ready = all(v is not None for v in self.calib_pts.values()) and self.trace_length_geo > 0 and self.pixmap_item is not None
        self.btn_apply_cal.setEnabled(ready)

    def finalize_calibration(self, show_msg=True):
        active_sec = self.combo_calib_sec.currentText()
        if not self.transformer.is_calibrated:
            ok = self.transformer.calibrate(
                self.calib_pts['start_x'], self.calib_pts['end_x'],
                self.calib_pts['z1_y'], self.calib_pts['z2_y'],
                self.spin_z1.value(), self.spin_z2.value(), self.trace_length_geo
            )
        else:
            ok = True 

        if ok:
            if active_sec in self.section_configs:
                self.section_configs[active_sec]["calibration"] = self.transformer.to_dict()
                self.section_configs[active_sec]["calib_pts"] = self.calib_pts
                self.section_configs[active_sec]["z1"] = self.spin_z1.value()
                self.section_configs[active_sec]["z2"] = self.spin_z2.value()

            self.apply_view_transform()
            
            self.draw_grid()
            self.render_existing_features()
            
            # --- BUTTON ENABLEMENT ---
            if self.radio_mode_draw.isChecked():
                self.btn_dig.setEnabled(True)
                
            self.btn_flip.setEnabled(True) # Enable it as soon as calibration succeeds
            # -----------------------------
            
            if show_msg:
                self.iface.messageBar().pushMessage("Calibration", "Applied with Grid", level=0)

    def flip_active_section(self):
        active_sec = self.combo_calib_sec.currentText()
        if not active_sec or not self.transformer.is_calibrated:
            return
            
        # 1. Flip ONLY the mathematical state of the transformer
        self.transformer.is_flipped = not self.transformer.is_flipped
        
        # 2. Save the new state to the JSON configuration file
        if active_sec in self.section_configs:
            self.section_configs[active_sec]["calibration"] = self.transformer.to_dict()
        self.save_workspace_config()

        # --- [The block that altered GeoPackage data has been removed for good!] ---

        # 3. Update the button style so the current state is clear
        if self.transformer.is_flipped:
            self.btn_flip.setStyleSheet("background-color: #ffcccc; font-weight: bold; color: darkred;")
            state_text = "ENABLED (data mirrored mathematically)"
        else:
            self.btn_flip.setStyleSheet("")
            state_text = "DISABLED (normal)"
            
        # 4. Redraw on-screen geometries by reading from the raw database
        self.draw_grid()
        self.render_existing_features()
        self.iface.messageBar().pushMessage("Data Flip", f"State: {state_text}. The original data in the GeoPackage is untouched.", level=0)
            
    # --- EDITING LOGIC ---
    def point_to_segment_dist(self, p, p1, p2):
        """Compute the mathematical distance between a point and a segment in pixels."""
        x = p.x(); y = p.y()
        x1 = p1.x(); y1 = p1.y()
        x2 = p2.x(); y2 = p2.y()
        A = x - x1; B = y - y1
        C = x2 - x1; D = y2 - y1
        dot = A * C + B * D
        len_sq = C * C + D * D
        param = -1
        if len_sq != 0:
            param = dot / len_sq
        if param < 0:
            xx = x1; yy = y1
        elif param > 1:
            xx = x2; yy = y2
        else:
            xx = x1 + param * C
            yy = y1 + param * D
        dx = x - xx; dy = y - yy
        return math.sqrt(dx * dx + dy * dy)

    def select_feature_at(self, pos_scene, add_to_selection=False):
        if not hasattr(self, 'selected_feat_ids'): self.selected_feat_ids = []
        if not self.layer_section_2d: return
        active_sec = self.combo_dig_sec.currentText()
        
        min_dist = float('inf')
        closest_id = None
        
        for feat in self.layer_section_2d.getFeatures():
            if feat["Section"] != active_sec: continue
            geom = feat.geometry()
            if geom.isEmpty(): continue
            pts = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]
            
            for i in range(len(pts)-1):
                p1 = pts[i]; p2 = pts[i+1]
                res1 = self.transformer.geology_to_pixel(p1.x(), p1.y())
                res2 = self.transformer.geology_to_pixel(p2.x(), p2.y())
                if not res1 or not res2: continue
                
                sp1 = self.pixmap_item.mapToScene(QPointF(res1[0], res1[1]))
                sp2 = self.pixmap_item.mapToScene(QPointF(res2[0], res2[1]))
                
                dist = self.point_to_segment_dist(pos_scene, sp1, sp2)
                if dist < min_dist:
                    min_dist = dist
                    closest_id = feat.id()
        
        if closest_id is not None and min_dist < 15:
            if add_to_selection:
                if closest_id not in self.selected_feat_ids:
                    if len(self.selected_feat_ids) < 2:
                        self.selected_feat_ids.append(closest_id)
                    else:
                        self.iface.messageBar().pushMessage("Info", "You can select at most 2 lines to join.", level=1)
            else:
                self.selected_feat_ids = [closest_id]
        else:
            if not add_to_selection:
                self.selected_feat_ids = []

        if self.canvas_window:
            self.canvas_window.toggle_join_tool(len(self.selected_feat_ids) == 2)
            
        self.grp_edit.setEnabled(len(self.selected_feat_ids) > 0)
        self.draw_edit_markers()
        self.render_existing_features()

    def clear_edit_markers(self):
        for rect, _ in self.edit_markers:
            try:
                self.scene.removeItem(rect)
            except RuntimeError:
                pass # Ignora se QGIS lo ha già cancellato
        self.edit_markers = []

    def draw_edit_markers(self):
        for rect, _ in getattr(self, 'edit_markers', []):
            try: self.scene.removeItem(rect)
            except RuntimeError: pass
        self.edit_markers = []

        # Draw node handles only when exactly one line is selected
        if not hasattr(self, 'selected_feat_ids') or len(self.selected_feat_ids) != 1 or not self.transformer.is_calibrated or not self.pixmap_item:
            return

        feat = self.layer_section_2d.getFeature(self.selected_feat_ids[0])
        geom = feat.geometry()
        if geom.isEmpty(): return
        
        if geom.isMultipart(): pts2d = geom.asMultiPolyline()[0]
        else: pts2d = geom.asPolyline()

        pen = QPen(QColor("black")); pen.setWidth(1); pen.setCosmetic(True)
        brush = QBrush(QColor("white"))

        for i, pt in enumerate(pts2d):
            res = self.transformer.geology_to_pixel(pt.x(), pt.y())
            if not res: continue
            px, py = res
            pos_scene = self.pixmap_item.mapToScene(QPointF(px, py))
            
            rect_item = self.scene.addRect(-5, -5, 10, 10, pen, brush)
            rect_item.setPos(pos_scene.x(), pos_scene.y())
            from PyQt5.QtWidgets import QGraphicsItem
            rect_item.setFlag(QGraphicsItem.ItemIgnoresTransformations)
            rect_item.setZValue(999) 
            self.edit_markers.append((rect_item, i))
            # --------------------------------------------

    def delete_selected_feature(self):
        if not getattr(self, 'selected_feat_ids', []): return
        
        self.layer_section_2d.startEditing()
        self.layer_map_3d.startEditing()
        
        for fid in self.selected_feat_ids:
            self.layer_section_2d.deleteFeature(fid)
            self.layer_map_3d.deleteFeature(fid)
            
        self.layer_section_2d.commitChanges()
        self.layer_map_3d.commitChanges()
        
        self.selected_feat_ids = []
        if self.canvas_window: self.canvas_window.toggle_join_tool(False)
        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()

    def resample_selected_feature(self):
        """Resample the selected line by adding vertices at a regular interval."""
        if not hasattr(self, 'selected_feat_ids') or len(self.selected_feat_ids) != 1:
            self.iface.messageBar().pushMessage("Info", "Select exactly ONE line to resample.", level=1)
            return
            
        # 1. Read the step directly from the UI (replace 'self.spin_resample_step' with the exact input name if needed!)
        try:
            step = self.spin_resample_step.value() 
        except AttributeError:
            self.iface.messageBar().pushMessage("UI Error", "Make sure you use the correct SpinBox name in the code.", level=2)
            return

        if step <= 0:
            return
            
        feat_id = self.selected_feat_ids[0]
        feat = self.layer_section_2d.getFeature(feat_id)
        geom = feat.geometry()
        
        if geom.isEmpty(): return
        
        length = geom.length()
        if length <= step:
            self.iface.messageBar().pushMessage("Info", "The line is shorter than the specified spacing.", level=1)
            return
            
        new_pts_2d = []
        d = 0.0
        while d < length:
            pt = geom.interpolate(d).asPoint()
            new_pts_2d.append(QgsPointXY(pt.x(), pt.y()))
            d += step
            
        # 2. FIX CRASH: Estrae i punti vettoriali per trovare la fine (Compatibilità QGIS 3)
        if geom.isMultipart():
            pts2d = geom.asMultiPolyline()[0]
        else:
            pts2d = geom.asPolyline()
            
        last_pt = pts2d[-1]
        
        # Aggiunge l'ultimo punto originale solo se non è troppo vicino all'ultimo step calcolato
        dist_to_last = math.hypot(new_pts_2d[-1].x() - last_pt.x(), new_pts_2d[-1].y() - last_pt.y())
        if dist_to_last > 0.1:
            new_pts_2d.append(QgsPointXY(last_pt.x(), last_pt.y()))
        
        geom_new_2d = QgsGeometry.fromPolylineXY(new_pts_2d)
        
        # 3. 3D projection
        new_pts_3d = []
        valid = True
        for p in new_pts_2d:
            pt3d = self.transformer.section_to_map(p.x(), p.y())
            if pt3d: new_pts_3d.append(pt3d)
            else: valid = False
            
        if valid and len(new_pts_3d) > 1:
            geom_new_3d = QgsGeometry(QgsLineString(new_pts_3d))
            
            self.layer_section_2d.startEditing()
            self.layer_section_2d.changeGeometry(feat_id, geom_new_2d)
            self.layer_section_2d.commitChanges()
            
            self.layer_map_3d.startEditing()
            self.layer_map_3d.changeGeometry(feat_id, geom_new_3d)
            self.layer_map_3d.commitChanges()
            
            self.draw_edit_markers()
            self.render_existing_features()
            self.save_layers_to_disk()
            
            self.iface.messageBar().pushMessage("Success", f"Line resampled with vertices every {step} m.", level=0)
        else:
            self.iface.messageBar().pushMessage("Error", "Unable to project the resampling into 3D.", level=2)
        
    def delete_vertex(self, vertex_idx):
        if not getattr(self, 'selected_feat_ids', []) or len(self.selected_feat_ids) != 1: return
        feat_id = self.selected_feat_ids[0]
        feat = self.layer_section_2d.getFeature(feat_id)
        geom = feat.geometry()
        pts2d = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]

        if len(pts2d) <= 2: return

        pts2d.pop(vertex_idx)
        geom_new_2d = QgsGeometry.fromPolylineXY(pts2d)

        new_3d_pts = []
        for p in pts2d:
            pt3d = self.transformer.section_to_map(p.x(), p.y())
            if pt3d: new_3d_pts.append(pt3d)

        geom_new_3d = QgsGeometry(QgsLineString(new_3d_pts))

        self.layer_section_2d.startEditing()
        self.layer_section_2d.changeGeometry(feat_id, geom_new_2d)
        self.layer_section_2d.commitChanges()

        self.layer_map_3d.startEditing()
        self.layer_map_3d.changeGeometry(feat_id, geom_new_3d)
        self.layer_map_3d.commitChanges()

        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()

    def insert_vertex_at(self, pos_scene):
        if not getattr(self, 'selected_feat_ids', []) or len(self.selected_feat_ids) != 1 or not self.pixmap_item: return
        pos_img = self.pixmap_item.mapFromScene(pos_scene)
        res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
        if not res: return

        geo_x, geo_z = res
        click_pt = QgsPointXY(geo_x, geo_z)

        feat_id = self.selected_feat_ids[0]
        feat = self.layer_section_2d.getFeature(feat_id)
        geom = feat.geometry()
        pts2d = geom.asPolyline() if not geom.isMultipart() else geom.asMultiPolyline()[0]

        min_dist = float('inf')
        insert_idx = -1

        for i in range(len(pts2d) - 1):
            p1 = pts2d[i]
            p2 = pts2d[i+1]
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
            for p in pts2d:
                pt3d = self.transformer.section_to_map(p.x(), p.y())
                if pt3d: new_3d_pts.append(pt3d)
                else: valid = False

            if valid:
                geom_new_3d = QgsGeometry(QgsLineString(new_3d_pts))
                self.layer_section_2d.startEditing()
                self.layer_section_2d.changeGeometry(feat_id, geom_new_2d)
                self.layer_section_2d.commitChanges()

                self.layer_map_3d.startEditing()
                self.layer_map_3d.changeGeometry(feat_id, geom_new_3d)
                self.layer_map_3d.commitChanges()

                self.draw_edit_markers()
                self.render_existing_features()
                self.save_layers_to_disk()

    # --- NEW: JOIN LOGIC ---
    def join_selected_features(self):
        if not hasattr(self, 'selected_feat_ids') or len(self.selected_feat_ids) != 2:
            return

        id1, id2 = self.selected_feat_ids[0], self.selected_feat_ids[1]
        feat1 = self.layer_section_2d.getFeature(id1)
        feat2 = self.layer_section_2d.getFeature(id2)

        geom1 = feat1.geometry()
        geom2 = feat2.geometry()

        pts1 = geom1.asPolyline() if not geom1.isMultipart() else geom1.asMultiPolyline()[0]
        pts2 = geom2.asPolyline() if not geom2.isMultipart() else geom2.asMultiPolyline()[0]

        # Trova gli estremi più vicini per unirle in modo geometricamente corretto
        p1_start, p1_end = pts1[0], pts1[-1]
        p2_start, p2_end = pts2[0], pts2[-1]

        def dist(pa, pb): return math.hypot(pa.x()-pb.x(), pa.y()-pb.y())

        d_ee = dist(p1_end, p2_start)
        d_es = dist(p1_end, p2_end)
        d_se = dist(p1_start, p2_start)
        d_ss = dist(p1_start, p2_end)

        min_d = min(d_ee, d_es, d_se, d_ss)

        # Concatenate the point lists in the correct direction
        if min_d == d_ee:   new_pts2d = pts1 + pts2
        elif min_d == d_es: new_pts2d = pts1 + pts2[::-1]
        elif min_d == d_se: new_pts2d = pts1[::-1] + pts2
        else:               new_pts2d = pts2 + pts1

        # Reproject everything into 3D
        new_pts3d = []
        valid = True
        for p in new_pts2d:
            pt3d = self.transformer.section_to_map(p.x(), p.y())
            if pt3d: new_pts3d.append(pt3d)
            else: valid = False

        if not valid or len(new_pts3d) < 2:
            self.iface.messageBar().pushMessage("Error", "Unable to project the join into 3D.", level=2)
            return

        geom_new_2d = QgsGeometry.fromPolylineXY(new_pts2d)
        geom_new_3d = QgsGeometry(QgsLineString(new_pts3d))

        self.layer_section_2d.startEditing()
        self.layer_map_3d.startEditing()

        # Update the first line...
        self.layer_section_2d.changeGeometry(id1, geom_new_2d)
        self.layer_map_3d.changeGeometry(id1, geom_new_3d)

        # ...e cancella la seconda (che è stata assorbita)
        self.layer_section_2d.deleteFeature(id2)
        self.layer_map_3d.deleteFeature(id2)

        self.layer_section_2d.commitChanges()
        self.layer_map_3d.commitChanges()

        # Deselect the second one and hide the button
        self.selected_feat_ids = [id1]
        if self.canvas_window: self.canvas_window.toggle_join_tool(False)
        self.draw_edit_markers()
        self.render_existing_features()
        self.save_layers_to_disk()
        self.iface.messageBar().pushMessage("Joined", "Lines joined successfully!", level=0)

    # --- RENDER EXISTING & GRID ---
    def get_nice_step(self, val_range, target_steps=10):
        if val_range <= 0: return 1
        raw_step = val_range / target_steps
        mag = math.floor(math.log10(raw_step))
        mag_pow = 10 ** mag
        norm = raw_step / mag_pow
        if norm < 1.5: step = 1
        elif norm < 3: step = 2
        elif norm < 7: step = 5
        else: step = 10
        return step * mag_pow

    def toggle_grid(self, state):
        is_visible = (state == Qt.Checked)
        for line in self.grid_lines:
            line.setVisible(is_visible)

    def draw_grid(self):
        if self.grid_group:
            try: self.scene.removeItem(self.grid_group)
            except RuntimeError: pass
        
        if not self.pixmap_item: return

        self.grid_group = QGraphicsItemGroup()
        self.scene.addItem(self.grid_group)
        
        self.grid_lines.clear()
        self.view.x_labels.clear()
        self.view.z_labels.clear()
        
        pen = QPen(QColor(0, 255, 255, 150)) 
        pen.setStyle(Qt.SolidLine)
        pen.setCosmetic(True) 
        
        font = QFont("Arial", 10, QFont.Bold)

        rect = self.pixmap_item.pixmap().rect()
        w, h = rect.width(), rect.height()
        
        res_0_0 = self.transformer.pixel_to_geology(0, 0)
        res_w_h = self.transformer.pixel_to_geology(w, h)
        if not res_0_0 or not res_w_h: return

        d1, z1 = res_0_0
        d2, z2 = res_w_h
        
        min_x, max_x = min(d1, d2), max(d1, d2)
        min_z, max_z = min(z1, z2), max(z1, z2)
        
        step_x = self.get_nice_step(max_x - min_x)
        step_z = self.get_nice_step(max_z - min_z)
        
        # FIX: Draw X labels by querying the geological engine
        val_x = math.ceil(min_x / step_x) * step_x
        while val_x <= max_x:
            res = self.transformer.geology_to_pixel(val_x, min_z)
            if res:
                px = res[0]
                pt1 = self.pixmap_item.mapToScene(QPointF(px, 0))
                pt2 = self.pixmap_item.mapToScene(QPointF(px, h))
                
                line = QGraphicsLineItem(pt1.x(), pt1.y(), pt2.x(), pt2.y())
                line.setPen(pen)
                self.grid_group.addToGroup(line)
                self.grid_lines.append(line)
                
                txt = QGraphicsTextItem(f"{val_x:.0f} m")
                txt.setFont(font)
                txt.setDefaultTextColor(QColor("yellow"))
                txt.setFlag(QGraphicsTextItem.ItemIgnoresTransformations)
                self.grid_group.addToGroup(txt)
                
                self.view.x_labels.append((txt, pt1.x()))
            val_x += step_x

        # FIX: Draw Z labels by querying the geological engine
        val_z = math.ceil(min_z / step_z) * step_z
        while val_z <= max_z:
            res = self.transformer.geology_to_pixel(min_x, val_z)
            if res:
                py = res[1]
                pt1 = self.pixmap_item.mapToScene(QPointF(0, py))
                pt2 = self.pixmap_item.mapToScene(QPointF(w, py))
                
                line = QGraphicsLineItem(pt1.x(), pt1.y(), pt2.x(), pt2.y())
                line.setPen(pen)
                self.grid_group.addToGroup(line)
                self.grid_lines.append(line)
                
                txt = QGraphicsTextItem(f"{val_z:.0f} m")
                txt.setFont(font)
                txt.setDefaultTextColor(QColor("cyan"))
                txt.setFlag(QGraphicsTextItem.ItemIgnoresTransformations)
                self.grid_group.addToGroup(txt)
                
                self.view.z_labels.append((txt, pt1.y()))
            val_z += step_z

        self.view.update_labels_position()
        self.toggle_grid(self.canvas_window.chk_grid.checkState())

    # --- DIGITIZING ---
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
            self.cancel_digitizing() # Clear any pending in-memory geometry if it was not saved
    
    def cancel_digitizing(self):
        """Discard the line currently being drawn without saving it."""
        if self.current_path_item:
            try: self.scene.removeItem(self.current_path_item)
            except RuntimeError: pass
            self.current_path_item = None
            
        for item in self.temp_markers_group:
            try: self.scene.removeItem(item)
            except RuntimeError: pass
            
        self.temp_markers_group = []
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []
        
        # --- CRASH FIX: remove and detach instead of hiding ---
        if self.view.rubberband:
            try: 
                self.scene.removeItem(self.view.rubberband)
            except RuntimeError: 
                pass
            self.view.rubberband = None
        # ----------------------------------------------------------

    def undo_last_vertex(self):
        """Remove the last clicked vertex (Ctrl+Z / Backspace)."""
        if not self.is_digitizing or len(self.temp_points_2d) == 0:
            return

        # Remove coordinates from memory
        self.temp_points_2d.pop()
        self.temp_points_3d.pop()
        self.temp_scene_points.pop()

        # Remove the visual marker
        last_marker = self.temp_markers_group.pop()
        try: self.scene.removeItem(last_marker)
        except RuntimeError: pass

        # Redraw the red line
        if len(self.temp_scene_points) == 0:
            if self.current_path_item:
                try: self.scene.removeItem(self.current_path_item)
                except RuntimeError: pass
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
                self.view.rubberband.hide() # Si aggiornerà da solo appena muovi il mouse

    def init_workspace_layers(self):
        """Initialize or load layers directly from a GeoPackage file."""
        if not self.workspace_path:
            return

        gpkg_path = os.path.join(self.workspace_path, "geosection_data.gpkg")
        proj = QgsProject.instance()
        
        # Cerca se i layer sono già caricati in QGIS
        map_layers = proj.mapLayersByName("Digitized_Map_3D")
        sec_layers = proj.mapLayersByName("Digitized_Section_2D")
        self.layer_map_3d = map_layers[0] if map_layers else None
        self.layer_section_2d = sec_layers[0] if sec_layers else None

        if self.layer_map_3d and self.layer_section_2d:
            return

        # Create the GeoPackage file if it does not already exist on disk
        if not os.path.exists(gpkg_path):
            fields = QgsFields()
            # Do not force a manual ID anymore; the GeoPackage uses its native 'fid' primary key
            fields.append(QgsField("Section", QVariant.String))
            fields.append(QgsField("Type", QVariant.String))
            fields.append(QgsField("Kinematics", QVariant.String))
            fields.append(QgsField("Horizon", QVariant.String))
            fields.append(QgsField("Name", QVariant.String))
            fields.append(QgsField("Desc", QVariant.String))

            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = "GPKG"
            options.layerName = "Digitized_Map_3D"
            options.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
            
            ctx = QgsCoordinateTransformContext()
            
            # Create the real 3D layer
            QgsVectorFileWriter.create(
                gpkg_path, fields, QgsWkbTypes.LineStringZ, proj.crs(), ctx, options
            )
            
            # Create the 2D layer in the same folder (same GeoPackage DB)
            options.layerName = "Digitized_Section_2D"
            options.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            QgsVectorFileWriter.create(
                gpkg_path, fields, QgsWkbTypes.LineString, QgsCoordinateReferenceSystem("EPSG:3857"), ctx, options
            )

        # --- LOAD INTO QGIS ---
        # 1. Real 3D layers (visible on the map)
        if not self.layer_map_3d:
            self.layer_map_3d = QgsVectorLayer(f"{gpkg_path}|layername=Digitized_Map_3D", "Digitized_Map_3D", "ogr")
            proj.addMapLayer(self.layer_map_3d) # Default (True): visible
            
        if getattr(self, 'layer_poly_3d', None) is None:
            # Use try/except or isValid in case the layer does not exist yet
            layer_p3d = QgsVectorLayer(f"{gpkg_path}|layername=Stratigraphy_Map_3D", "Stratigraphy_Map_3D", "ogr")
            if layer_p3d.isValid():
                self.layer_poly_3d = layer_p3d
                proj.addMapLayer(self.layer_poly_3d)

        # 2. Local 2D layers (hidden from the canvas and legend)
        if not self.layer_section_2d:
            self.layer_section_2d = QgsVectorLayer(f"{gpkg_path}|layername=Digitized_Section_2D", "Digitized_Section_2D", "ogr")
            proj.addMapLayer(self.layer_section_2d, False) # <--- FALSE: hide the layer!

        if getattr(self, 'layer_poly_2d', None) is None:
            layer_p2d = QgsVectorLayer(f"{gpkg_path}|layername=Stratigraphy_Section_2D", "Stratigraphy_Section_2D", "ogr")
            if layer_p2d.isValid():
                self.layer_poly_2d = layer_p2d
                proj.addMapLayer(self.layer_poly_2d, False) # <--- FALSE: hide the layer!

    def save_layers_to_disk(self):
        # Con il GeoPackage, ogni startEditing/commitChanges scrive già fisicamente e in sicurezza su disco.
        # Keep the function empty to avoid breaking existing code and just provide feedback.
        if self.workspace_path:
            self.iface.messageBar().pushMessage("Save", "GeoPackage save updated.", level=0)

    
    def add_vertex(self, pos_scene):
        res, final_pos = self.get_snapped_geology(pos_scene)
        if not res: return
        
        pt3d = self.transformer.section_to_map(res[0], res[1])
        if not pt3d:
            self.iface.messageBar().pushMessage("Warning", "Unable to project into 3D.", level=1)
            return
            
        self.temp_points_2d.append(QgsPoint(res[0], res[1]))
        self.temp_points_3d.append(pt3d)
        self.temp_scene_points.append(final_pos)
        
        pen = QPen(QColor("red")); pen.setCosmetic(True); pen.setWidth(2)
        mark = self.scene.addEllipse(final_pos.x()-3, final_pos.y()-3, 6, 6, pen, QColor("yellow"))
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
        """Advanced snapping engine (points + lines for native trim/extend)."""
        if not self.pixmap_item: return None, raw_pos_scene
        
        snap_enabled = True
        if self.canvas_window and hasattr(self.canvas_window, 'chk_snap'):
            snap_enabled = self.canvas_window.chk_snap.isChecked()
        
        if snap_enabled:
            min_dist = float('inf')
            best_snap_scene = None
            
            # 1. PRIORITÀ AI VERTICI (Snap ai Punti)
            for sx, sy, gx, gz in getattr(self, 'snapping_points', []):
                dist = math.hypot(raw_pos_scene.x() - sx, raw_pos_scene.y() - sy)
                if dist < 15 and dist < min_dist:
                    min_dist = dist
                    best_snap_scene = QPointF(sx, sy)
                    
            # 2. EDGE SNAPPING (snap to segments for cut-offs)
            # Interviene solo se non siamo già incollati a un vertice esistente
            if min_dist > 8: 
                x, y = raw_pos_scene.x(), raw_pos_scene.y()
                
                for p1, p2 in getattr(self, 'snapping_segments', []):
                    x1, y1 = p1.x(), p1.y()
                    x2, y2 = p2.x(), p2.y()

                    # Vectors for the orthogonal projection of the mouse onto the segment
                    A = x - x1
                    B = y - y1
                    C = x2 - x1
                    D = y2 - y1

                    dot = A * C + B * D
                    len_sq = C * C + D * D
                    param = -1
                    if len_sq != 0: param = dot / len_sq

                    # Check whether the projection falls within the segment
                    if param < 0:
                        xx, yy = x1, y1
                    elif param > 1:
                        xx, yy = x2, y2
                    else:
                        xx = x1 + param * C
                        yy = y1 + param * D

                    dist = math.hypot(x - xx, y - yy)

                    if dist < 15 and dist < min_dist:
                        min_dist = dist
                        best_snap_scene = QPointF(xx, yy)
                        
            # If a snap target was found (vertex or line), convert it to geology coordinates
            if best_snap_scene:
                pos_img = self.pixmap_item.mapFromScene(best_snap_scene)
                res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
                return res, best_snap_scene
            
        # No snap target found (or snap disabled): use the free position
        pos_img = self.pixmap_item.mapFromScene(raw_pos_scene)
        res = self.transformer.pixel_to_geology(pos_img.x(), pos_img.y())
        return res, raw_pos_scene

    def get_map_display_width(self, section_width):
        """Compress section line widths so the map view stays readable."""
        return max(0.35, round(0.25 + (section_width * 0.35), 2))

    def closeEvent(self, event):
        if self.map_marker: 
            try:
                self.iface.mapCanvas().scene().removeItem(self.map_marker)
            except RuntimeError:
                pass
                
        if self.canvas_window:
            try:
                self.canvas_window.hide() # Hide instead of destroying
            except RuntimeError:
                pass
                
        self.closingPlugin.emit()
        event.accept()
