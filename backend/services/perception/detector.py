"""Detector abstraction over YOLOv8 so the pipeline is testable without weights.

`YoloDetector` imports ultralytics lazily: the API process never loads
torch, and tests run with `StubDetector` on machines without the weights.
"""

from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from backend.core.config import settings
from backend.services.perception.severity import DAMAGE_TYPE_MULTIPLIER, canonical_damage_type

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RawDetection:
    damage_type: str
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class DetectionResult:
    width: int
    height: int
    detections: list[RawDetection]
    # Identifies the weights that produced these detections, so rows made
    # by different checkpoints stay distinguishable in the history.
    model_version: str = "unknown"


class Detector(Protocol):
    def detect(self, image_bytes: bytes) -> DetectionResult: ...


class StubDetector:
    """Returns canned detections; used by tests and weight-less dev runs."""

    def __init__(self, detections: list[RawDetection] | None = None):
        self._detections = detections or []

    def detect(self, image_bytes: bytes) -> DetectionResult:
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
        return DetectionResult(
            width=width, height=height, detections=list(self._detections), model_version="stub"
        )


class YoloDetector:
    def __init__(self, weights_path: str, conf: float | None = None):
        from ultralytics import YOLO  # lazy: heavy import, worker-only

        # `conf` lets the evaluation script run below the production
        # threshold so it can sweep it.
        self._conf = settings.yolo_conf_threshold if conf is None else conf
        self._model = YOLO(weights_path)
        self.model_version = weights_version(weights_path)
        unknown = [
            str(n)
            for n in self._model.names.values()
            if canonical_damage_type(str(n)) not in DAMAGE_TYPE_MULTIPLIER
        ]
        if unknown:
            logger.warning(
                "weights %s have classes with no RDD2022 mapping %s; they will be "
                "stored un-canonicalised and get the default severity multiplier",
                self.model_version,
                unknown,
            )

    def detect(self, image_bytes: bytes) -> DetectionResult:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img = img.convert("RGB")
            width, height = img.size
            result = self._model.predict(
                img,
                conf=self._conf,
                imgsz=settings.yolo_image_size,
                verbose=False,
            )[0]
        names = result.names
        detections = [
            RawDetection(
                damage_type=str(names[int(box.cls)]),
                confidence=float(box.conf),
                x1=float(box.xyxy[0][0]),
                y1=float(box.xyxy[0][1]),
                x2=float(box.xyxy[0][2]),
                y2=float(box.xyxy[0][3]),
            )
            for box in result.boxes
        ]
        return DetectionResult(
            width=width, height=height, detections=detections, model_version=self.model_version
        )


def weights_version(weights_path: str) -> str:
    """`<file name>@<first 12 hex of the file's SHA-256>`."""
    digest = hashlib.sha256()
    with open(weights_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return f"{weights_path.rsplit('/', 1)[-1]}@{digest.hexdigest()[:12]}"


def load_detector() -> Detector:
    if not settings.yolo_weights_path:
        raise RuntimeError(
            "YOLO_WEIGHTS_PATH is not set -- point it at YOLOv8 weights trained on RDD2022"
        )
    return YoloDetector(settings.yolo_weights_path)
