"""Detection-metric maths used by the perception evaluation script."""

import math

import pytest

from backend.services.perception.detector import DetectionResult, RawDetection
from backend.services.perception.evaluation import (
    EvalImage,
    GroundTruth,
    average_precision,
    class_scores,
    collect,
    iou,
    match_image,
    micro_scores,
)

GT = GroundTruth("D40", 0, 0, 100, 100)


def test_iou_identical_disjoint_and_half():
    assert iou(GT, GT) == 1.0
    assert iou(GT, GroundTruth("D40", 200, 200, 300, 300)) == 0.0
    assert iou(GT, GroundTruth("D40", 50, 0, 150, 100)) == pytest.approx(1 / 3)


def test_match_requires_iou_and_class_and_claims_each_truth_once():
    hit = RawDetection("D40", 0.9, 0, 0, 100, 100)
    dup = RawDetection("D40", 0.8, 2, 2, 100, 100)  # same box again -> false positive
    wrong_class = RawDetection("D00", 0.7, 0, 0, 100, 100)
    miss = RawDetection("D40", 0.6, 300, 300, 400, 400)
    out = match_image([hit, dup, wrong_class, miss], [GT])
    assert out == [
        ("D00", 0.7, False),
        ("D40", 0.9, True),
        ("D40", 0.8, False),
        ("D40", 0.6, False),
    ]


def test_word_class_names_are_canonicalised_before_matching():
    det = RawDetection("Potholes", 0.9, 0, 0, 100, 100)
    assert match_image([det], [GT]) == [("D40", 0.9, True)]


def test_average_precision_perfect_and_empty():
    assert average_precision([(0.9, True), (0.8, True)], 2) == pytest.approx(1.0)
    assert average_precision([(0.9, False)], 2) == 0.0
    assert math.isnan(average_precision([(0.9, False)], 0))


def test_average_precision_known_curve():
    # ranked TP, FP, TP over 2 truths: precision 1, .5, .667 at recall .5, .5, 1
    # envelope -> 1.0 until recall .5, then .667 until recall 1.0
    scored = [(0.9, True), (0.8, False), (0.7, True)]
    assert average_precision(scored, 2) == pytest.approx(0.5 * 1.0 + 0.5 * (2 / 3))


def test_collect_applies_threshold_and_merge():
    big = RawDetection("D40", 0.9, 0, 0, 100, 100)
    inside = RawDetection("D40", 0.4, 10, 10, 90, 90)  # contained in `big`
    low = RawDetection("D40", 0.1, 500, 500, 600, 600)
    images = [EvalImage(DetectionResult(800, 800, [big, inside, low]), [GT])]

    scored, n_gt = collect(images, conf=0.0, merge=None)
    assert len(scored["D40"]) == 3 and n_gt["D40"] == 1

    scored, _ = collect(images, conf=0.0, merge=(0.5, 0.8))
    assert len(scored["D40"]) == 2  # `inside` merged into `big`

    scored, _ = collect(images, conf=0.5, merge=(0.5, 0.8))
    assert scored["D40"] == [(0.9, True)]


def test_class_and_micro_scores():
    images = [EvalImage(DetectionResult(100, 100, [RawDetection("D40", 0.9, 0, 0, 100, 100)]), [GT, GroundTruth("D00", 0, 0, 10, 10)])]
    scored, n_gt = collect(images, 0.0, None)
    per = class_scores(scored, n_gt)
    assert (per["D40"].precision, per["D40"].recall) == (1.0, 1.0)
    assert per["D00"].recall == 0.0 and per["D00"].n_gt == 1
    micro = micro_scores(per)
    assert (micro.n_gt, micro.tp, micro.fp) == (2, 1, 0)
    assert micro.recall == 0.5
