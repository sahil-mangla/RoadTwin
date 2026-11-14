"""The rating analysis: consensus, agreement, and per-source scoring."""

from backend.scripts.analyze_ratings import agreement, analyse, consensus, to_level


def test_levels_map_pipeline_labels_and_rater_keys():
    assert to_level(None) == 0 and to_level("critical") == 4 and to_level("3") == 3
    assert to_level("?") is None


def test_consensus_is_the_median_and_ties_round_up():
    assert consensus([1, 2, 2]) == 2
    assert consensus([1, 3]) == 3


def test_agreement_of_identical_ratings_is_perfect():
    result = agreement([0, 1, 2, 3, 4], [0, 1, 2, 3, 4])
    assert result["exact"] == 1.0 and result["weighted_kappa"] == 1.0


def test_a_pipeline_that_always_says_low_shows_negative_bias_by_source():
    key = {"images": {
        "a": {"source": "phone", "pipeline": {"severity": "low"}},
        "b": {"source": "phone", "pipeline": {"severity": "low"}},
        "c": {"source": "dashcam", "pipeline": {"severity": None}},
    }}
    raters = {"x": {"a": "3", "b": "4", "c": "2"}, "y": {"a": "3", "b": "3", "c": "?"}}
    report = analyse(key, raters)

    phone = report["pipeline_vs_consensus"]["phone"]
    assert phone["n"] == 2 and phone["mean_signed_error"] < 0  # pipeline reads lower than people
    assert report["pipeline_vs_consensus"]["dashcam"]["n"] == 1  # "?" ignored, x alone counts
    assert report["rater_pairs"]["x vs y"]["n"] == 2
