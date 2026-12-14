"""Thin QLabel-based video surface: BGR ndarray -> scaled QImage."""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget


class VideoWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._label = QLabel("No video — connect the T12 (USB1) or load a replay file")
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._label.setMinimumSize(640, 360)
        self._label.setStyleSheet("background:#111; color:#bbb; font-size:14px;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)
        self._last_ts = 0.0

    def show_frame(self, frame_bgr: np.ndarray, timestamp: float) -> bool:
        """Render if this frame is newer than the last one shown. Returns True if drawn."""
        if frame_bgr is None or timestamp <= self._last_ts:
            return False
        self._last_ts = timestamp
        h, w = frame_bgr.shape[:2]
        if h == 0 or w == 0:
            return False
        rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])  # BGR -> RGB
        qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(qimg)
        scaled = pixmap.scaled(
            self._label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self._label.setPixmap(scaled)
        return True

    def show_placeholder(self, text: str) -> None:
        self._label.setPixmap(QPixmap())
        self._label.setText(text)
        self._last_ts = 0.0

    def clear(self) -> None:
        self.show_placeholder("No video — connect the T12 (USB1) or load a replay file")
