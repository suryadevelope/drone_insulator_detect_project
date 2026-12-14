"""YOLOv11 object / insulator detection for live T12 video frames.

Loads custom weights at `models/insulator_best.pt` when present, or falls back
to `models/yolo11n.pt` (YOLOv11 nano, downloaded by ultralytics on first run)
so live object detection works immediately over the video feed.
"""
from dataclasses import dataclass
from pathlib import Path
import threading
import time

import cv2
import numpy as np

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"
DEFAULT_MODEL_PATH = MODELS_DIR / "insulator_best.pt"
FALLBACK_YOLO11_PATH = MODELS_DIR / "yolo11n.pt"


@dataclass(frozen=True)
class Detection:
    class_name: str
    confidence: float
    x1: int
    y1: int
    x2: int
    y2: int
    track_id: int | None = None


class InsulatorDetector:
    """YOLOv11 detector with custom-weight priority and yolo11n fallback."""

    def __init__(self, model_path: str | Path | None = None, allow_fallback: bool = True):
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
        self.allow_fallback = allow_fallback
        self._model = None
        self.loaded = False
        self.active_model_name = ""

    def load(self) -> bool:
        target: Path | None = None
        if self.model_path.is_file():
            target = self.model_path
        elif self.allow_fallback:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            target = FALLBACK_YOLO11_PATH
        if target is None:
            return False

        from ultralytics import YOLO

        self._model = YOLO(str(target))
        self.loaded = True
        self.active_model_name = target.name
        return True

    def predict(self, frame_bgr: np.ndarray, confidence: float = 0.35) -> list[Detection]:
        if not self.loaded or self._model is None or frame_bgr is None:
            return []
        results = self._model.predict(frame_bgr, conf=confidence, verbose=False)[0]
        out: list[Detection] = []
        for box in results.boxes:
            xyxy = box.xyxy[0].tolist()
            out.append(Detection(
                class_name=str(results.names[int(box.cls[0])]),
                confidence=float(box.conf[0]),
                x1=int(xyxy[0]), y1=int(xyxy[1]), x2=int(xyxy[2]), y2=int(xyxy[3]),
            ))
        return out


def draw_detections(frame_bgr: np.ndarray, detections: list[Detection]) -> np.ndarray:
    """Return a copy of `frame_bgr` with bounding boxes and labels drawn."""
    if not detections:
        return frame_bgr
    annotated = frame_bgr.copy()
    for det in detections:
        color = (0, 220, 100)
        cv2.rectangle(annotated, (det.x1, det.y1), (det.x2, det.y2), color, 2)
        label = f"{det.class_name} {det.confidence:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        top = max(0, det.y1 - th - 6)
        cv2.rectangle(annotated, (det.x1, top), (det.x1 + tw + 6, top + th + 6), color, -1)
        cv2.putText(
            annotated,
            label,
            (det.x1 + 3, top + th + 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )
    return annotated


class DetectionWorker:
    """Single-slot background inference thread so the GUI never blocks."""

    def __init__(self, detector: InsulatorDetector, confidence: float = 0.35):
        self.detector = detector
        self.confidence = confidence
        self._lock = threading.Lock()
        self._pending: np.ndarray | None = None
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._detections: list[Detection] = []
        self._last_ms: float = 0.0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="t12-yolo11", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with self._lock:
            self._pending = None
            self._detections = []

    def submit(self, frame_bgr: np.ndarray) -> None:
        if not self.detector.loaded or frame_bgr is None:
            return
        with self._lock:
            self._pending = frame_bgr
        self._event.set()

    def latest(self) -> tuple[list[Detection], float]:
        with self._lock:
            return list(self._detections), self._last_ms

    def _run(self) -> None:
        while not self._stop.is_set():
            self._event.wait(timeout=0.2)
            self._event.clear()
            if self._stop.is_set():
                break
            with self._lock:
                frame = self._pending
                self._pending = None
            if frame is None:
                continue
            t0 = time.monotonic()
            try:
                dets = self.detector.predict(frame, confidence=self.confidence)
            except Exception:
                dets = []
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            with self._lock:
                self._detections = dets
                self._last_ms = elapsed_ms
