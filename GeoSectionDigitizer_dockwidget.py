from PyQt5.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
    QLabel, QDoubleSpinBox, QFileDialog, QGroupBox, QGraphicsView, 
    QGraphicsScene, QSizePolicy
)
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from qgis.core import QgsProject, QgsMapLayer
from qgis.gui import QgsMapToolIdentifyFeature

class GeoSectionDigitizerDock(QDockWidget):
    # Custom signals used to communicate with the main plugin class
    closingPlugin = pyqtSignal()

    def __init__(self, iface, parent=None):
        super(GeoSectionDigitizerDock, self).__init__(parent)
        self.iface = iface
        self.setWindowTitle("GeoDigitizer Lite")
        
        # Main Container
        self.main_widget = QWidget()
        self.layout_main = QVBoxLayout()
        self.main_widget.setLayout(self.layout_main)
        self.setWidget(self.main_widget)

        # UI Construction
        self.setup_input_section()
        self.setup_view_section()
        self.setup_calibration_section()
        self.setup_digitizing_section()
        
        # Variables for logic
        self.current_trace_feature = None
        self.calibration_points = {
            'trace_start': None, 'trace_end': None,
            'z1_pixel': None, 'z2_pixel': None
        }

    def setup_input_section(self):
        """Section 1: Input (Trace and Image)."""
        group = QGroupBox("1. Input Data")
        layout = QHBoxLayout()

        self.btn_select_trace = QPushButton("Select Trace (Map)")
        self.btn_select_trace.setToolTip("Select a LineString feature from the map canvas")
        self.btn_select_trace.clicked.connect(self.select_trace_tool)

        self.btn_load_image = QPushButton("Load Image")
        self.btn_load_image.clicked.connect(self.load_image_dialog)

        layout.addWidget(self.btn_select_trace)
        layout.addWidget(self.btn_load_image)
        group.setLayout(layout)
        self.layout_main.addWidget(group)

    def setup_view_section(self):
        """Graphics view used to display the seismic/geological image."""
        self.scene = QGraphicsScene()
        self.view = QGraphicsView(self.scene)
        self.view.setMinimumHeight(300)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag) # Pan abilitato
        self.view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        
        # Click handling on the scene (to be implemented with an event filter or subclassing)
        # self.view.viewport().installEventFilter(self) 
        
        self.layout_main.addWidget(self.view)

    def setup_calibration_section(self):
        """Section 2: Calibration (Reference Mapping)."""
        group = QGroupBox("2. Calibration")
        layout = QVBoxLayout()

        # Horizontal Calibration
        hbox_horiz = QHBoxLayout()
        self.btn_set_start = QPushButton("Set Start (Trace A)")
        self.btn_set_end = QPushButton("Set End (Trace B)")
        self.btn_set_start.setCheckable(True)
        self.btn_set_end.setCheckable(True)
        
        hbox_horiz.addWidget(QLabel("Horiz:"))
        hbox_horiz.addWidget(self.btn_set_start)
        hbox_horiz.addWidget(self.btn_set_end)
        layout.addLayout(hbox_horiz)

        # Vertical Calibration
        hbox_vert = QHBoxLayout()
        
        # Z1 (High)
        self.btn_ref_z1 = QPushButton("Set Ref Z1")
        self.btn_ref_z1.setCheckable(True)
        self.spin_z1 = QDoubleSpinBox()
        self.spin_z1.setRange(-10000, 10000)
        self.spin_z1.setValue(0)
        self.spin_z1.setPrefix("Z: ")
        
        # Z2 (Low)
        self.btn_ref_z2 = QPushButton("Set Ref Z2")
        self.btn_ref_z2.setCheckable(True)
        self.spin_z2 = QDoubleSpinBox()
        self.spin_z2.setRange(-10000, 10000)
        self.spin_z2.setValue(-2000)
        self.spin_z2.setPrefix("Z: ")

        hbox_vert.addWidget(self.btn_ref_z1)
        hbox_vert.addWidget(self.spin_z1)
        hbox_vert.addWidget(self.btn_ref_z2)
        hbox_vert.addWidget(self.spin_z2)
        
        layout.addLayout(hbox_vert)
        group.setLayout(layout)
        self.layout_main.addWidget(group)

    def setup_digitizing_section(self):
        """Section 3: Digitizing."""
        group = QGroupBox("3. Digitizing")
        layout = QHBoxLayout()

        self.btn_start_dig = QPushButton("Start Digitizing")
        self.btn_start_dig.setStyleSheet("font-weight: bold; color: green;")
        # self.btn_start_dig.clicked.connect(self.activate_digitizer)

        layout.addWidget(self.btn_start_dig)
        group.setLayout(layout)
        self.layout_main.addWidget(group)

    # --- Logic Slots ---

    def load_image_dialog(self):
        """Load a raster into the QGraphicsScene."""
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open Section Image", "", "Images (*.png *.jpg *.tif)"
        )
        if filename:
            pixmap = QPixmap(filename)
            self.scene.clear()
            self.scene.addPixmap(pixmap)
            self.view.fitInView(self.scene.itemsBoundingRect(), Qt.KeepAspectRatio)

    def select_trace_tool(self):
        """Activate the tool used to select the trace on the map."""
        # QgsMapToolIdentifyFeature should be instantiated here
        # connected to the active layer
        print("Log: Activate Map Tool for Trace Selection")
        pass

    def closeEvent(self, event):
        self.closingPlugin.emit()
        event.accept()