"""Builds the severity rating set: blind images for humans, a key for scoring.

    python -m backend.scripts.build_rating_set            # -> data/rating

Samples 50 images each from three sources that show different camera
set-ups (phone photos, RDD India road-survey frames, dashcam frames),
shuffles them, and renames them so a rater cannot tell the source.

  data/rating/index.html      the rating page (open it, or serve the folder)
  data/rating/manifest.js     image list the page loads
  data/rating/images/         resized, anonymised images
  data/rating/key.json        source, ground-truth boxes and the pipeline's
                              own severity per image. Keep it away from raters.

Then `analyze_ratings.py` compares raters with each other and with the pipeline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import random
import shutil

from PIL import Image

from backend.core.config import settings
from backend.services.perception.detector import YoloDetector
from backend.services.perception.postprocess import merge_overlapping
from backend.services.perception.severity import bbox_area_ratio, canonical_damage_type, derive_severity

HELDOUT = pathlib.Path("data/finetune/heldout")
SOURCES = {"phone": "cluster", "survey": "rdd", "dashcam": "bharat"}
SEVERITY_ORDER = ["low", "moderate", "high", "critical"]
PAGE = pathlib.Path(__file__).with_name("rating_page.html")
MAX_SIDE = 1024


def pick(source_dir: str, n: int, seed: int) -> list[pathlib.Path]:
    base = HELDOUT / source_dir / "test"
    images = sorted((base / "images").glob("*.jpg"))
    with_damage = [i for i in images if (base / "labels" / f"{i.stem}.txt").read_text().strip()]
    return random.Random(seed).sample(with_damage, min(n, len(with_damage)))


def pipeline_severity(detector: YoloDetector, path: pathlib.Path) -> dict:
    result = detector.detect(path.read_bytes())
    kept = merge_overlapping(
        result.detections, settings.detection_merge_iou, settings.detection_merge_containment
    )
    found = []
    for d in kept:
        kind = canonical_damage_type(d.damage_type)
        ratio = bbox_area_ratio(d.x1, d.y1, d.x2, d.y2, result.width, result.height)
        found.append({"type": kind, "confidence": round(d.confidence, 3), "area_ratio": round(ratio, 5),
                      "severity": derive_severity(kind, ratio)})
    worst = max((f["severity"] for f in found), key=SEVERITY_ORDER.index, default=None)
    return {"detections": found, "severity": worst}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("data/rating"))
    ap.add_argument("--per-source", type=int, default=50)
    ap.add_argument("--weights", default=settings.yolo_weights_path or "models/oracl4_yolov8s.pt")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    if args.out.exists():
        shutil.rmtree(args.out)
    (args.out / "images").mkdir(parents=True)
    detector = YoloDetector(args.weights)

    chosen = [(src, p) for src, d in SOURCES.items() for p in pick(d, args.per_source, args.seed)]
    random.Random(args.seed).shuffle(chosen)

    manifest, key = [], {}
    for n, (src, path) in enumerate(chosen, 1):
        image_id = hashlib.sha1(f"{args.seed}-{path.name}".encode()).hexdigest()[:10]
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            im.save(args.out / "images" / f"{image_id}.jpg", quality=88)
        manifest.append({"id": image_id, "src": f"images/{image_id}.jpg"})
        key[image_id] = {
            "source": src,
            "file": path.name,
            "truth_boxes": (path.parent.parent / "labels" / f"{path.stem}.txt").read_text().strip().splitlines(),
            "pipeline": pipeline_severity(detector, path),
        }
        print(f"\r{n}/{len(chosen)}", end="")
    print()

    (args.out / "manifest.js").write_text("window.MANIFEST = " + json.dumps(manifest) + ";\n")
    (args.out / "key.json").write_text(json.dumps({"weights": detector.model_version, "images": key}, indent=2))
    shutil.copy(PAGE, args.out / "index.html")
    print(f"{len(manifest)} images -> {args.out}  (open {args.out}/index.html, or: python -m http.server -d {args.out})")


if __name__ == "__main__":
    main()
