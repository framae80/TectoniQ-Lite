from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QGraphicsView, QLabel, QPushButton, QVBoxLayout


class CustomSectionView(QGraphicsView):
    def __init__(self, scene, dock_widget=None):
        super().__init__(scene)
        self.dock = dock_widget


class SectionCanvasWindow(QDialog):
    def __init__(self, dock_widget, parent=None):
        super().__init__(parent)
        self.dock_widget = dock_widget
        self.setWindowTitle("TectoniQ-Lite Canvas")
        self.setWindowFlags(
            Qt.Window | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint | Qt.WindowCloseButtonHint
        )

        layout = QVBoxLayout(self)
        self.lbl_current_sec = QLabel("No active section")
        self.btn_placeholder = QPushButton("Section canvas controls will move here during the refactor")
        self.btn_placeholder.setEnabled(False)
        layout.addWidget(self.lbl_current_sec)
        layout.addWidget(self.btn_placeholder)

    def set_section_title(self, title):
        self.lbl_current_sec.setText(f"Active Section: {title}")

    def closeEvent(self, event):
        self.hide()
        event.ignore()
