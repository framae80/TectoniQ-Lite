# -*- coding: utf-8 -*-
from PyQt5.QtWidgets import QGroupBox, QLabel, QPushButton, QVBoxLayout


class UiAuxTabsMixin:
    """Utilities tab: fault line width and the FaultStudio export."""

    def setup_tab_utilities(self):
        layout = QVBoxLayout()
        layout.addWidget(self.grp_faults)

        grp_faultstudio = QGroupBox("FaultStudio")
        grp_layout = QVBoxLayout()
        grp_layout.addWidget(QLabel("Export selected digitized objects as WGS84 point vertices."))
        self.btn_export_faultstudio = QPushButton("Export for FaultStudio")
        self.btn_export_faultstudio.clicked.connect(self.export_for_faultstudio)
        grp_layout.addWidget(self.btn_export_faultstudio)
        grp_faultstudio.setLayout(grp_layout)
        layout.addWidget(grp_faultstudio)
        layout.addStretch()
        self.tab_utilities.setLayout(layout)
