from PyQt5.QtWidgets import QLabel, QTabBar, QSizePolicy
from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QFontMetrics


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


class CompactTabBar(QTabBar):
    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        return QSize(max(size.width(), 110), size.height())
