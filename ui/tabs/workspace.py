# -*- coding: utf-8 -*-
from PyQt5.QtWidgets import (
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QComboBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..widgets import ElidedLabel


class UiWorkspaceTabMixin:
    """Workspace tab: workspace folder, geological database, sections."""

    def setup_tab_workspace(self):
        layout = QVBoxLayout()

        hbox_ws = QHBoxLayout()
        self.btn_set_ws = QPushButton("Set / Open Workspace")
        self.btn_set_ws.clicked.connect(self.set_workspace)
        self.lbl_ws_path = ElidedLabel("No workspace selected")
        hbox_ws.addWidget(self.btn_set_ws)
        hbox_ws.addWidget(self.lbl_ws_path)
        layout.addLayout(hbox_ws)

        self.btn_save_ws = QPushButton("Save Workspace")
        self.btn_save_ws.setStyleSheet("font-weight: bold; padding: 5px;")
        self.btn_save_ws.clicked.connect(self.save_workspace_config)
        layout.addWidget(self.btn_save_ws)

        # --- geological database (shared with TectoniQ-3D) ---
        grp_database = QGroupBox("Geological Database")
        vbox_db = QVBoxLayout()
        self.lbl_database_summary = QLabel("No workspace open.")
        self.lbl_database_summary.setWordWrap(True)
        self.lbl_database_summary.setToolTip(
            "Horizons, stratigraphic units and fault systems of the workspace, stored in the gm_* tables of "
            "geosection_data.gpkg and shared with TectoniQ-3D.")
        self.btn_define_database = QPushButton("Define Database...")
        self.btn_define_database.setEnabled(False)
        self.btn_define_database.clicked.connect(self.open_define_database_dialog)
        vbox_db.addWidget(self.lbl_database_summary)
        vbox_db.addWidget(self.btn_define_database)
        grp_database.setLayout(vbox_db)
        layout.addWidget(grp_database)

        # --- fault lines (shown in the Utilities tab) ---
        self.grp_faults = QGroupBox("Fault lines")
        form_faults = QFormLayout()
        self.spin_fault_width = QDoubleSpinBox()
        self.spin_fault_width.setRange(0.5, 10.0)
        self.spin_fault_width.setValue(2.0)
        self.spin_fault_width.setSingleStep(0.5)
        self.spin_fault_width.valueChanged.connect(lambda _value: self.render_existing_features())
        self.spin_fault_width.valueChanged.connect(lambda _value: self.update_3d_map_style())
        form_faults.addRow("Fault line width:", self.spin_fault_width)
        note = QLabel("Each fault has its own colour, set in Define Database.")
        note.setWordWrap(True)
        form_faults.addRow(note)
        self.grp_faults.setLayout(form_faults)

        # --- sections ---
        grp_def_sec = QGroupBox("Define Sections")
        vbox_def_sec = QVBoxLayout()
        self.btn_trace = QPushButton("Select Trace on Canvas")
        self.btn_trace.clicked.connect(self.activate_trace_tool)
        form_trace = QFormLayout()
        self.lbl_layer_name = QLabel("None")
        self.combo_trace_id = QComboBox()
        form_trace.addRow("Layer:", self.lbl_layer_name)
        form_trace.addRow("ID Field:", self.combo_trace_id)
        self.btn_add_section = QPushButton("Add Section to Workspace")
        self.btn_add_section.setEnabled(False)
        self.btn_add_section.clicked.connect(self.add_section_to_workspace)
        vbox_def_sec.addWidget(self.btn_trace)
        vbox_def_sec.addLayout(form_trace)
        vbox_def_sec.addWidget(self.btn_add_section)
        self.list_sections = QListWidget()
        vbox_def_sec.addWidget(QLabel("Workspace Sections:"))
        vbox_def_sec.addWidget(self.list_sections)
        self.btn_remove_section = QPushButton("- Remove Selected Section")
        self.btn_remove_section.setStyleSheet("color: darkred;")
        self.btn_remove_section.clicked.connect(self.remove_selected_section)
        vbox_def_sec.addWidget(self.btn_remove_section)
        grp_def_sec.setLayout(vbox_def_sec)
        layout.addWidget(grp_def_sec)
        layout.addStretch()

        workspace_content = QWidget()
        workspace_content.setLayout(layout)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setWidget(workspace_content)
        scroll_layout = QVBoxLayout()
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.addWidget(scroll_area)
        self.tab_workspace.setLayout(scroll_layout)
