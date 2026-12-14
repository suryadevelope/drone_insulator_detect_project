"""Insulator detection interface (ML phase - intentionally not faked).

The live-video pipeline runs without this package. When a custom-trained
model is available at models/insulator_best.pt (YOLO26 initial target,
RF-DETR alternative), implement `InsulatorDetector.predict()` behind this
interface; until then the GUI reports "model not loaded" and draws nothing.

Classes the custom model must distinguish (training-time concern, not
attempted with generic pretrained weights):
    healthy_insulator, broken_disc, missing_disc, cracked_insulator,
    flashover_burn, pollution_contamination
"""
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "insulator_best.pt"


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
    """Placeholder implementing the detection contract. No fake results."""

    def __init__(self, model_path: str | Path | None = None):
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
        self._model = None  # loaded lazily once weights exist (ultralytics)
        self.loaded = False

    def load(self) -> bool:
        if not self.model_path.is_file():
            return False
        # Deferred import: ultralytics is not a core dependency of the
        # video-receiver milestone.
        from ultralytics import YOLO

        self._model = YOLO(str(self.model_path))
        self.loaded = True
        return True

    def predict(self, frame_bgr: np.ndarray, confidence: float = 0.35) -> list[Detection]:
        if not self.loaded or self._model is None:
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
