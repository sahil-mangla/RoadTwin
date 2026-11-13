"""Scores YOLO weights plus RoadTwin's post-processing on labelled RDD2022 images.

    python -m backend.scripts.eval_perception --weights models/oracl4_yolov8s.pt \\
        --dataset data/rdd2022/India --limit 500 --out data/eval/india.json

Inference runs once per image at the lowest swept confidence; every
(confidence, merge on/off) setting is then scored from those cached
detections. "merge" is `merge_overlapping`, i.e. what the worker does before
persisting, so the numbers describe the pipeline, not bare YOLO.

Two dataset layouts are supported:
  --format rdd   RDD2022 (<split>/images, <split>/annotations/xmls/*.xml)
  --format yolo  YOLO txt (<split>/images, <split>/labels/*.txt); the class
                 indices map in order onto --yolo-classes, e.g. a single
                 "pothole" class: --yolo-classes D40

Only `train/` has labels in the public RDD2022 release, and the weights were
trained on RDD2022 data, so those scores are in-domain and optimistic. An
unrelated dataset (e.g. BharatPotHole) is a genuinely unseen test; pass
--classes D40 to score only the classes the dataset labels, so unlabelled
cracks are not counted as false positives. The report records the dataset
path, so provenance stays visible.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import pathlib
import random
import sys
import xml.etree.ElementTree as ET

from backend.core.config import settings
from backend.services.perception.detector import YoloDetector
from backend.services.perception.severity import canonical_damage_type
from backend.services.perception.evaluation import (
    EVAL_CLASSES,
    EvalImage,
    GroundTruth,
    average_precision,
    class_scores,
    collect,
    micro_scores,
)


def load_truths(xml_path: pathlib.Path) -> list[GroundTruth]:
    out = []
    for obj in ET.parse(xml_path).getroot().iter("object"):
        name = (obj.findtext("name") or "").strip()
        box = obj.find("bndbox")
        if name not in EVAL_CLASSES or box is None:
            continue  # RDD2022 has extra, unscored classes (e.g. D43, D44)
        x1, y1, x2, y2 = (float(box.findtext(k)) for k in ("xmin", "ymin", "xmax", "ymax"))
        out.append(GroundTruth(name, x1, y1, x2, y2))
    return out


def load_yolo_truths(
    txt_path: pathlib.Path, width: int, height: int, class_names: list[str]
) -> list[GroundTruth]:
    """YOLO txt rows are `class cx cy w h`, normalised to the image size."""
    out = []
    for line in txt_path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 5 or int(parts[0]) >= len(class_names):
            continue
        vals = [float(v) for v in parts[1:]]
        if len(vals) == 4:  # box: cx cy w h
            cx, cy, w, h = vals
            x1, y1, x2, y2 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        else:  # polygon export (a few rows in some sets): x y x y ...; use its bounding box
            xs, ys = vals[0::2], vals[1::2]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
        out.append(GroundTruth(class_names[int(parts[0])], x1 * width, y1 * height, x2 * width, y2 * height))
    return out


def pick_images(dataset: pathlib.Path, split: str, limit: int | None, seed: int, fmt: str = "rdd"):
    images = sorted((dataset / split / "images").glob("*.jpg"))
    if fmt == "yolo":
        pairs = [(img, dataset / split / "labels" / f"{img.stem}.txt") for img in images]
    else:
        pairs = [
            (img, dataset / split / "annotations" / "xmls" / f"{img.stem}.xml")
            for img in images
        ]
    pairs = [(i, x) for i, x in pairs if x.exists()]
    if limit and limit < len(pairs):
        pairs = random.Random(seed).sample(pairs, limit)
    return pairs


def _num(x: float):
    return None if isinstance(x, float) and math.isnan(x) else round(x, 4)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--weights", required=True)
    ap.add_argument("--dataset", required=True, type=pathlib.Path, help="dataset folder, e.g. data/rdd2022/India")
    ap.add_argument("--format", choices=["rdd", "yolo"], default="rdd")
    ap.add_argument("--yolo-classes", nargs="+", default=["D40"], help="RDD codes for YOLO class indices 0,1,...")
    ap.add_argument("--classes", nargs="+", default=list(EVAL_CLASSES), help="score only these classes")
    ap.add_argument("--split", default="train")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--conf", type=float, nargs="+", default=[0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50])
    ap.add_argument("--merge-iou", type=float, nargs="+", default=[settings.detection_merge_iou])
    ap.add_argument("--merge-containment", type=float, default=settings.detection_merge_containment)
    ap.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()

    scored_classes = set(args.classes)
    pairs = pick_images(args.dataset, args.split, args.limit, args.seed, args.format)
    if not pairs:
        sys.exit(f"no labelled images under {args.dataset}/{args.split}")
    detector = YoloDetector(args.weights, conf=min(args.conf))

    images = []
    for n, (img_path, label_path) in enumerate(pairs, 1):
        result = detector.detect(img_path.read_bytes())
        if args.format == "yolo":
            truths = load_yolo_truths(label_path, result.width, result.height, args.yolo_classes)
        else:
            truths = load_truths(label_path)
        # Drop classes the dataset does not label, on both sides.
        result = dataclasses.replace(
            result,
            detections=[
                d for d in result.detections if canonical_damage_type(d.damage_type) in scored_classes
            ],
        )
        truths = [t for t in truths if t.damage_type in scored_classes]
        images.append(EvalImage(result, truths))
        if n % 50 == 0:
            print(f"\r{n}/{len(pairs)} images", end="", file=sys.stderr)
    print(file=sys.stderr)

    merges = [None] + [(m, args.merge_containment) for m in args.merge_iou]
    low = min(args.conf)
    ap_report = {}
    for merge in merges:
        scored, n_gt = collect(images, low, merge)
        key = "no_merge" if merge is None else f"merge_iou_{merge[0]}"
        per = {c: average_precision(scored.get(c, []), n_gt[c]) for c in EVAL_CLASSES}
        valid = [v for v in per.values() if not math.isnan(v)]
        ap_report[key] = {
            "ap50": {c: _num(v) for c, v in per.items()},
            "map50": _num(sum(valid) / len(valid)) if valid else None,
        }

    rows = []
    for merge in merges:
        for conf in sorted(args.conf):
            scored, n_gt = collect(images, conf, merge)
            per = class_scores(scored, n_gt)
            micro = micro_scores(per)
            rows.append(
                {
                    "merge": None if merge is None else {"iou": merge[0], "containment": merge[1]},
                    "conf": conf,
                    "micro": {k: _num(v) for k, v in micro.__dict__.items()},
                    "per_class": {
                        c: {k: _num(v) for k, v in s.__dict__.items()} for c, s in per.items()
                    },
                }
            )

    report = {
        "model_version": detector.model_version,
        "dataset": str(args.dataset),
        "split": args.split,
        "format": args.format,
        "classes_scored": sorted(scored_classes),
        "n_images": len(images),
        "seed": args.seed,
        "n_gt": {c: sum(1 for i in images for g in i.truths if g.damage_type == c) for c in EVAL_CLASSES},
        "ap": ap_report,
        "sweep": rows,
        "production": {
            "conf": settings.yolo_conf_threshold,
            "merge_iou": settings.detection_merge_iou,
            "merge_containment": settings.detection_merge_containment,
        },
    }

    print(f"{report['model_version']} on {args.dataset} ({len(images)} images)")
    print("GT per class:", report["n_gt"])
    for key, v in ap_report.items():
        print(f"AP50 [{key}]: mAP50={v['map50']}  {v['ap50']}")
    print(f"{'merge':>10} {'conf':>5} {'P':>6} {'R':>6} {'F1':>6}")
    for r in rows:
        m = r["micro"]
        tag = "off" if r["merge"] is None else f"iou {r['merge']['iou']}"
        print(f"{tag:>10} {r['conf']:>5} {m['precision']:>6} {m['recall']:>6} {m['f1']:>6}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2))
        print("wrote", args.out)


if __name__ == "__main__":
    main()
