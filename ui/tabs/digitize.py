# -*- coding: utf-8 -*-
from PyQt5.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)


class UiDigitizeTabMixin:
    """Digitize tab: the horizon or fault of a new line is chosen from the database lists."""

    def setup_tab_digitize(self):
        layout = QVBoxLayout()
        self.btn_show_canvas_dig = QPushButton("Open Section Window")
        self.btn_show_canvas_dig.clicked.connect(self.show_canvas_window)
        layout.addWidget(self.btn_show_canvas_dig)

        form_dig_sec = QFormLayout()
        self.combo_digitize_target = QComboBox()
        self.combo_digitize_target.addItem("In Section", "section")
        self.combo_digitize_target.addItem("On Map", "map")
        self.combo_digitize_target.setToolTip("Digitize in the section window, or on the QGIS map with Z from a DEM.")
        form_dig_sec.addRow("Digitize / Edit:", self.combo_digitize_target)
        self.combo_dig_sec = QComboBox()
        self.combo_dig_sec.currentTextChanged.connect(self.on_section_combo_changed)
        form_dig_sec.addRow("Active Section:", self.combo_dig_sec)
        layout.addLayout(form_dig_sec)

        grp_mode = self.grp_mode = QGroupBox("Tool Mode")
        hbox_mode = QHBoxLayout()
        self.radio_mode_draw = QRadioButton("✎ Draw New")
        self.radio_mode_edit = QRadioButton("↖ Select / Edit")
        self.radio_mode_draw.setChecked(True)
        self.radio_mode_draw.toggled.connect(self.on_mode_changed)
        hbox_mode.addWidget(self.radio_mode_draw)
        hbox_mode.addWidget(self.radio_mode_edit)
        grp_mode.setLayout(hbox_mode)
        layout.addWidget(grp_mode)

        self.grp_edit = QGroupBox("Edit Selected Feature")
        vbox_edit = QVBoxLayout()
        self.btn_delete_feat = QPushButton("🗑️ Delete Selected Line")
        self.btn_delete_feat.setStyleSheet("color: darkred; font-weight: bold;")
        self.btn_delete_feat.clicked.connect(self.delete_selected_feature)
        hbox_resample = QHBoxLayout()
        self.spin_resample_step = QDoubleSpinBox()
        self.spin_resample_step.setSuffix(" m")
        self.spin_resample_step.setRange(1.0, 10000.0)
        self.spin_resample_step.setValue(50.0)
        self.btn_resample = QPushButton("⚯ Resample Line")
        self.btn_resample.clicked.connect(self.resample_selected_feature)
        hbox_resample.addWidget(QLabel("Step:"))
        hbox_resample.addWidget(self.spin_resample_step)
        hbox_resample.addWidget(self.btn_resample)
        vbox_edit.addWidget(self.btn_delete_feat)
        vbox_edit.addLayout(hbox_resample)
        self.grp_edit.setLayout(vbox_edit)
        self.grp_edit.setEnabled(False)
        layout.addWidget(self.grp_edit)

        self.grp_draw = QGroupBox("Feature Type")
        hbox_type = QHBoxLayout()
        self.radio_fault = QRadioButton("Fault (F)")
        self.radio_horizon = QRadioButton("Horizon (H)")
        self.radio_line = QRadioButton("Line (L)")
        self.radio_line.setToolTip("A generic line: linked to no database object, not used in GemPy.")
        self.radio_horizon.setChecked(True)
        hbox_type.addWidget(self.radio_fault)
        hbox_type.addWidget(self.radio_horizon)
        hbox_type.addWidget(self.radio_line)
        self.grp_draw.setLayout(hbox_type)
        layout.addWidget(self.grp_draw)

        self.grp_attr = QGroupBox("Database Object")
        form_attr = QFormLayout()
        self.combo_horizon = QComboBox()
        self.combo_horizon.setToolTip("Horizons of the database (Define Database in the Workspace tab).")
        self.combo_fault = QComboBox()
        self.combo_fault.setToolTip("Faults of the database; secondary faults are indented under their master.")
        self.lbl_fault_kinematics = QLabel("-")
        self.lbl_fault_kinematics.setToolTip("Default kinematics of the fault, set in Define Database. "
                                             "It is written on every new line of the fault.")
        form_attr.addRow("Horizon:", self.combo_horizon)
        form_attr.addRow("Fault:", self.combo_fault)
        form_attr.addRow("Kinematics (database):", self.lbl_fault_kinematics)
        self.grp_attr.setLayout(form_attr)
        layout.addWidget(self.grp_attr)

        def update_enabled(*_args):
            self.combo_horizon.setEnabled(self.radio_horizon.isChecked())
            self.combo_fault.setEnabled(self.radio_fault.isChecked())

        for radio in (self.radio_fault, self.radio_horizon, self.radio_line):
            radio.toggled.connect(update_enabled)
        update_enabled()
        self.combo_fault.currentIndexChanged.connect(self.update_fault_kinematics_label)
        self.combo_fault.currentIndexChanged.connect(self.apply_map_layer_object_defaults)
        self.combo_horizon.currentIndexChanged.connect(self.apply_map_layer_object_defaults)

        # --- map digitizing (lines draped on a DEM, dips) ---
        self.grp_map = QGroupBox("On Map")
        vbox_map = QVBoxLayout()
        form_map = QFormLayout()
        self.combo_map_mode = QComboBox()
        self.combo_map_mode.addItem("Lines (horizon / fault)", "lines")
        self.combo_map_mode.addItem("Dip", "dip")
        form_map.addRow("Mode:", self.combo_map_mode)
        self.combo_map_dem = QComboBox()
        self.combo_map_dem.setToolTip("Raster layer of the QGIS project that gives the Z of each vertex or dip.")
        self.btn_refresh_map_dem = QPushButton("Refresh DEM List")
        self.btn_refresh_map_dem.clicked.connect(lambda _checked=False: self.refresh_map_dem_combo())
        self.spin_map_default_z = QDoubleSpinBox()
        self.spin_map_default_z.setSuffix(" m")
        self.spin_map_default_z.setDecimals(2)
        self.spin_map_default_z.setRange(-1000000.0, 1000000.0)
        self.spin_map_default_z.setValue(0.0)
        self.spin_map_default_z.setToolTip("Z used without a DEM, and where the DEM has no value.")
        form_map.addRow("DEM:", self.combo_map_dem)
        form_map.addRow("", self.btn_refresh_map_dem)
        form_map.addRow("Default Z:", self.spin_map_default_z)
        vbox_map.addLayout(form_map)
        self.grp_dip_target = QGroupBox("Dip Target")
        form_dip = QFormLayout()
        self.combo_dip_target_type = QComboBox()
        self.combo_dip_target_type.addItem("Stratigraphic Unit", "unit")
        self.combo_dip_target_type.addItem("Fault", "fault")
        self.combo_dip_object = QComboBox()
        form_dip.addRow("Target Type:", self.combo_dip_target_type)
        form_dip.addRow("Object:", self.combo_dip_object)
        hint = QLabel("Click on the map; strike and dip are asked in a window.")
        hint.setWordWrap(True)
        form_dip.addRow(hint)
        self.grp_dip_target.setLayout(form_dip)
        vbox_map.addWidget(self.grp_dip_target)
        self.btn_map_action = QPushButton("Start Map Editing")
        self.btn_map_action.setStyleSheet("font-weight: bold; color: darkgreen;")
        self.btn_map_action.clicked.connect(lambda _checked=False: self.toggle_map_action())
        vbox_map.addWidget(self.btn_map_action)
        self.grp_map.setLayout(vbox_map)
        layout.addWidget(self.grp_map)

        self.btn_dig = QPushButton("Start Digitizing")
        self.btn_dig.setStyleSheet("font-weight: bold; color: darkgreen;")
        self.btn_dig.setEnabled(False)
        self.btn_dig.clicked.connect(self.toggle_digitizer)
        layout.addWidget(self.btn_dig)

        self.combo_dip_target_type.currentIndexChanged.connect(self.refresh_dip_object_combo)
        self.combo_digitize_target.currentIndexChanged.connect(self.on_digitize_mode_changed)
        self.combo_map_mode.currentIndexChanged.connect(self.on_digitize_mode_changed)
        for radio in (self.radio_fault, self.radio_horizon):
            radio.toggled.connect(self._on_map_feature_type_changed)
        self.combo_horizon.currentIndexChanged.connect(self._on_map_feature_type_changed)
        self.combo_fault.currentIndexChanged.connect(self._on_map_feature_type_changed)
        self.on_digitize_mode_changed()

        layout.addStretch()
        self.tab_digitize.setLayout(layout)
