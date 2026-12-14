"""Local recording: MP4 via OpenCV VideoWriter, snapshots via cv2.imwrite."""
import threading
import time
from pathlib import Path

import numpy as np


class VideoRecorder:
    def __init__(self) -> None:
        self._writer = None
        self._path: Path | None = None
        self._lock = threading.Lock()
        self.frames_written = 0

    @property
    def is_recording(self) -> bool:
        return self._writer is not None

    @property
    def path(self) -> Path | None:
        return self._path

    def start(self, path: str | Path, width: int, height: int, fps: float = 25.0) -> bool:
        import cv2

        if width <= 0 or height <= 0:
            return False
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(path), fourcc, float(fps), (int(width), int(height)))
        if not writer.isOpened():
            return False
        with self._lock:
            self.stop_locked()
            self._writer = writer
            self._path = path
            self.frames_written = 0
        return True

    def write(self, frame_bgr: np.ndarray) -> None:
        with self._lock:
            if self._writer is not None:
                self._writer.write(frame_bgr)
                self.frames_written += 1

    def stop_locked(self) -> None:
        if self._writer is not None:
            self._writer.release()
            self._writer = None

    def stop(self) -> Path | None:
        with self._lock:
            self.stop_locked()
            result = self._path
            self._path = None
            return result

    @staticmethod
    def snapshot(frame_bgr: np.ndarray, directory: str | Path, prefix: str = "snap") -> Path | None:
        import cv2

        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = directory / f"{prefix}_{stamp}.jpg"
        if cv2.imwrite(str(path), frame_bgr):
            return path
        return None
