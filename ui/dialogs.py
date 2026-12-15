from PyQt5.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit


class FeatureAttributesDialog(QDialog):
    """Description of a new line. The name is the database object's (no free name, as TectoniQ-3D)."""

    def __init__(self, parent=None, object_label="", kinematics=None):
        super().__init__(parent)
        self.setWindowTitle("Feature Attributes")
        self.layout = QFormLayout(self)
        if object_label:
            self.layout.addRow("Object:", QLabel(object_label, self))
        if kinematics is not None:
            label = QLabel(kinematics or "undefined", self)
            label.setToolTip("Default kinematics of the fault, set in Define Database.")
            self.layout.addRow("Kinematics (database):", label)
        self.desc_edit = QLineEdit(self)
        self.layout.addRow("Description:", self.desc_edit)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addRow(self.buttons)

    def get_description(self):
        return self.desc_edit.text().strip()


class ManualSectionDialog(QDialog):
    def __init__(self, parent=None, default_name="Section"):
        super().__init__(parent)
        self.setWindowTitle("New Workspace Section")
        self.layout = QFormLayout(self)
        self.name_edit = QLineEdit(self)
        self.name_edit.setText(default_name)
        self.domain_combo = QComboBox(self)
        self.domain_combo.addItems(["elevation", "time"])
        self.layout.addRow("Section name:", self.name_edit)
        self.layout.addRow("Vertical domain:", self.domain_combo)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addRow(self.buttons)

    def get_values(self):
        return self.name_edit.text().strip(), self.domain_combo.currentText().strip()


# Copy of TectoniQ-3D ui/dialogs.py DipAttributesDialog.
class DipAttributesDialog(QDialog):
    def __init__(self, parent=None, unit_name="", source_label="", point_label="", default_z=0.0, allow_z=False):
        super().__init__(parent)
        self.setWindowTitle("Dip Attributes")
        self.layout = QFormLayout(self)

        self.lbl_unit = QLabel(unit_name or "-", self)
        self.lbl_source = QLabel(source_label or "-", self)
        self.lbl_point = QLabel(point_label or "-", self)

        self.spin_strike = QDoubleSpinBox(self)
        self.spin_strike.setDecimals(2)
        self.spin_strike.setRange(0.0, 360.0)
        self.spin_strike.setSingleStep(1.0)
        self.spin_strike.setSuffix(" deg")

        self.spin_dip = QDoubleSpinBox(self)
        self.spin_dip.setDecimals(2)
        self.spin_dip.setRange(0.0, 90.0)
        self.spin_dip.setSingleStep(1.0)
        self.spin_dip.setSuffix(" deg")

        self.spin_z = QDoubleSpinBox(self)
        self.spin_z.setDecimals(3)
        self.spin_z.setRange(-1.0e6, 1.0e6)
        self.spin_z.setValue(float(default_z))
        self.spin_z.setSuffix(" m")
        self.spin_z.setVisible(bool(allow_z))

        self.name_edit = QLineEdit(self)
        self.desc_edit = QLineEdit(self)

        self.layout.addRow("Unit / Formation:", self.lbl_unit)
        self.layout.addRow("Source:", self.lbl_source)
        self.layout.addRow("Point:", self.lbl_point)
        self.layout.addRow("Strike (RHR):", self.spin_strike)
        self.layout.addRow("Dip:", self.spin_dip)
        if allow_z:
            self.layout.addRow("Z:", self.spin_z)
        self.layout.addRow("Name:", self.name_edit)
        self.layout.addRow("Description:", self.desc_edit)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.layout.addRow(self.buttons)

    def get_values(self):
        return {
            "strike": float(self.spin_strike.value()),
            "dip": float(self.spin_dip.value()),
            "z": float(self.spin_z.value()),
            "name": self.name_edit.text().strip(),
            "desc": self.desc_edit.text().strip(),
        }
