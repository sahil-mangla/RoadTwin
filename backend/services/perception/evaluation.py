"""Detection metrics for scoring the perception layer against labelled images.

Pure functions, no I/O. Matching is the usual object-detection protocol:
within one image and one class, detections are taken most-confident first
and each claims the unclaimed ground-truth box it overlaps best, provided
IoU >= `iou_threshold`; anything else is a false positive. AP is the
all-point interpolated area under the precision/recall curve.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from backend.services.perception.detector import DetectionResult, RawDetection
from backend.services.perception.postprocess import merge_overlapping
from backend.services.perception.severity import canonical_damage_type

# The four RDD2022 classes the whole challenge is scored on.
EVAL_CLASSES = ("D00", "D10", "D20", "D40")


@dataclass(frozen=True)
class GroundTruth:
    damage_type: str
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class ClassScores:
    n_gt: int
    tp: int
    fp: int
    precision: float
    recall: float
    f1: float


def iou(a, b) -> float:
    w = min(a.x2, b.x2) - max(a.x1, b.x1)
    h = min(a.y2, b.y2) - max(a.y1, b.y1)
    inter = max(0.0, w) * max(0.0, h)
    union = (
        max(0.0, a.x2 - a.x1) * max(0.0, a.y2 - a.y1)
        + max(0.0, b.x2 - b.x1) * max(0.0, b.y2 - b.y1)
        - inter
    )
    return inter / union if union > 0 else 0.0


def match_image(
    detections: list[RawDetection], truths: list[GroundTruth], iou_threshold: float = 0.5
) -> list[tuple[str, float, bool]]:
    """Returns (class, confidence, is_true_positive) for every detection."""
    out: list[tuple[str, float, bool]] = []
    for cls in EVAL_CLASSES:
        dets = sorted(
            (d for d in detections if canonical_damage_type(d.damage_type) == cls),
            key=lambda d: d.confidence,
            reverse=True,
        )
        gts = [g for g in truths if g.damage_type == cls]
        claimed: set[int] = set()
        for d in dets:
            best, best_iou = None, iou_threshold
            for i, g in enumerate(gts):
                if i in claimed:
                    continue
                overlap = iou(d, g)
                if overlap >= best_iou:
                    best, best_iou = i, overlap
            if best is not None:
                claimed.add(best)
            out.append((cls, d.confidence, best is not None))
    return out


def count_truths(truths: list[GroundTruth]) -> dict[str, int]:
    counts = {c: 0 for c in EVAL_CLASSES}
    for g in truths:
        if g.damage_type in counts:
            counts[g.damage_type] += 1
    return counts


def average_precision(scored: list[tuple[float, bool]], n_gt: int) -> float:
    """All-point interpolated AP. `scored` is (confidence, is_tp) pairs."""
    if n_gt == 0:
        return float("nan")
    tp = fp = 0
    recalls, precisions = [0.0], [1.0]
    for _, hit in sorted(scored, key=lambda s: s[0], reverse=True):
        tp += hit
        fp += not hit
        recalls.append(tp / n_gt)
        precisions.append(tp / (tp + fp))
    for i in range(len(precisions) - 2, -1, -1):  # monotone envelope
        precisions[i] = max(precisions[i], precisions[i + 1])
    return sum((recalls[i] - recalls[i - 1]) * precisions[i] for i in range(1, len(recalls)))


@dataclass(frozen=True)
class EvalImage:
    result: DetectionResult
    truths: list[GroundTruth]


def collect(
    images: list[EvalImage],
    conf: float,
    merge: tuple[float, float] | None,
    iou_threshold: float = 0.5,
) -> tuple[dict[str, list[tuple[float, bool]]], dict[str, int]]:
    """Matches every image at confidence >= `conf`, optionally after merging
    overlapping boxes with (iou, containment) as the pipeline does."""
    scored: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    n_gt = {c: 0 for c in EVAL_CLASSES}
    for img in images:
        dets = [d for d in img.result.detections if d.confidence >= conf]
        if merge is not None:
            dets = merge_overlapping(dets, iou_threshold=merge[0], containment_threshold=merge[1])
        for cls, c, hit in match_image(dets, img.truths, iou_threshold):
            scored[cls].append((c, hit))
        for cls, n in count_truths(img.truths).items():
            n_gt[cls] += n
    return scored, n_gt


def class_scores(
    scored: dict[str, list[tuple[float, bool]]], n_gt: dict[str, int]
) -> dict[str, ClassScores]:
    out = {}
    for cls in EVAL_CLASSES:
        tp = sum(hit for _, hit in scored.get(cls, []))
        fp = len(scored.get(cls, [])) - tp
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / n_gt[cls] if n_gt[cls] else 0.0
        out[cls] = ClassScores(n_gt[cls], tp, fp, p, r, 2 * p * r / (p + r) if p + r else 0.0)
    return out


def micro_scores(per_class: dict[str, ClassScores]) -> ClassScores:
    n_gt = sum(s.n_gt for s in per_class.values())
    tp = sum(s.tp for s in per_class.values())
    fp = sum(s.fp for s in per_class.values())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / n_gt if n_gt else 0.0
    return ClassScores(n_gt, tp, fp, p, r, 2 * p * r / (p + r) if p + r else 0.0)
