"""Real-weights smoke test for YoloDetector (skipped when weights are absent).

Everything else in the perception suite uses StubDetector, so nothing else
proves a checkpoint loads, that its class names map onto RDD2022 codes, or
that boxes come back in pixel coordinates. Set YOLO_WEIGHTS_PATH to test a
different checkpoint than the default `models/oracl4_yolov8s.pt`.
"""

import io
import os
import pathlib

import numpy as np
import pytest
from PIL import Image

from backend.services.perception.detector import weights_version
from backend.services.perception.severity import DAMAGE_TYPE_MULTIPLIER, canonical_damage_type

DEFAULT_WEIGHTS = pathlib.Path(__file__).resolve().parents[2] / "models" / "oracl4_yolov8s.pt"


def _weights_path() -> str:
    return os.environ.get("YOLO_WEIGHTS_PATH") or str(DEFAULT_WEIGHTS)


@pytest.fixture(scope="module")
def detector():
    path = _weights_path()
    if not os.path.exists(path):
        pytest.skip(f"no YOLO weights at {path}")
    pytest.importorskip("ultralytics")
    from backend.services.perception.detector import YoloDetector

    return YoloDetector(path)


def _asphalt_jpeg(width: int = 800, height: int = 600) -> bytes:
    rng = np.random.default_rng(0)
    pixels = rng.normal(95, 12, (height, width, 3)).clip(0, 255).astype("uint8")
    pixels[height // 2 : height // 2 + 4, :, :] = 30  # a dark seam
    buf = io.BytesIO()
    Image.fromarray(pixels).save(buf, format="JPEG")
    return buf.getvalue()


def test_every_class_maps_to_an_rdd2022_code(detector):
    names = [str(n) for n in detector._model.names.values()]
    unmapped = [n for n in names if canonical_damage_type(n) not in DAMAGE_TYPE_MULTIPLIER]
    assert not unmapped, f"classes with no RDD2022 mapping: {unmapped}"


def test_detect_returns_well_formed_pixel_boxes(detector):
    result = detector.detect(_asphalt_jpeg())
    assert (result.width, result.height) == (800, 600)
    assert result.model_version == detector.model_version
    for d in result.detections:
        assert 0.0 <= d.confidence <= 1.0
        assert 0 <= d.x1 < d.x2 <= result.width + 1
        assert 0 <= d.y1 < d.y2 <= result.height + 1
        assert canonical_damage_type(d.damage_type) in DAMAGE_TYPE_MULTIPLIER


def test_weights_version_is_name_and_content_hash(tmp_path):
    a, b = tmp_path / "w.pt", tmp_path / "v.pt"
    a.write_bytes(b"one")
    b.write_bytes(b"one")
    assert weights_version(str(a)).startswith("w.pt@")
    assert weights_version(str(a)).split("@")[1] == weights_version(str(b)).split("@")[1]
    b.write_bytes(b"two")
    assert weights_version(str(a)).split("@")[1] != weights_version(str(b)).split("@")[1]
