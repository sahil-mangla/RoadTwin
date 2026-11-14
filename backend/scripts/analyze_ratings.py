"""Scores human severity ratings against each other and against the pipeline.

    python -m backend.scripts.analyze_ratings            # reads data/rating

Raters download `ratings_<name>.json` from the rating page; drop those files
in data/rating/ratings/. Ratings are 0 (no damage) to 4 (critical); "?" is
left out. Reports, per source (phone / survey / dashcam):

  * inter-rater agreement (quadratic-weighted kappa, exact and within-one)
  * the pipeline's severity against the raters' consensus (median)
  * a confusion matrix, so a systematic bias (e.g. always "low") is visible

Inter-rater agreement is the ceiling: the pipeline cannot be expected to
agree with people better than people agree with each other.
"""

from __future__ import annotations

import argparse
import itertools
import json
import pathlib
import statistics

from sklearn.metrics import cohen_kappa_score

LEVELS = {"none": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4}
LABELS = [0, 1, 2, 3, 4]


def to_level(value) -> int | None:
    if value is None:
        return 0  # pipeline found nothing
    if isinstance(value, str) and value in LEVELS:
        return LEVELS[value]
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None  # "?" or unknown


def consensus(votes: list[int]) -> int:
    """Median rating; a tie between two levels rounds up (the safer reading)."""
    return int(statistics.median_high(votes))


def agreement(a: list[int], b: list[int]) -> dict:
    n = len(a)
    if n == 0:
        return {"n": 0}
    out = {
        "n": n,
        "exact": round(sum(x == y for x, y in zip(a, b)) / n, 3),
        "within_one": round(sum(abs(x - y) <= 1 for x, y in zip(a, b)) / n, 3),
        "mean_signed_error": round(sum(y - x for x, y in zip(a, b)) / n, 3),  # b minus a
    }
    out["weighted_kappa"] = (
        round(float(cohen_kappa_score(a, b, weights="quadratic", labels=LABELS)), 3)
        if len(set(a)) > 1 or len(set(b)) > 1 else None
    )
    return out


def confusion(truth: list[int], predicted: list[int]) -> list[list[int]]:
    grid = [[0] * 5 for _ in LABELS]
    for t, p in zip(truth, predicted):
        grid[t][p] += 1
    return grid  # rows = consensus rating, columns = pipeline


def analyse(key: dict, raters: dict[str, dict[str, str]]) -> dict:
    images = key["images"]
    per_rater = {r: {i: to_level(v) for i, v in rs.items()} for r, rs in raters.items()}

    pairs = {}
    for a, b in itertools.combinations(sorted(per_rater), 2):
        shared = [i for i in images if per_rater[a].get(i) is not None and per_rater[b].get(i) is not None]
        pairs[f"{a} vs {b}"] = agreement([per_rater[a][i] for i in shared], [per_rater[b][i] for i in shared])

    rows = []
    for image_id, info in images.items():
        votes = [r[image_id] for r in per_rater.values() if r.get(image_id) is not None]
        if votes:
            rows.append((image_id, info["source"], consensus(votes), to_level(info["pipeline"]["severity"])))

    report = {"raters": sorted(per_rater), "rater_pairs": pairs, "images_rated": len(rows), "pipeline_vs_consensus": {}}
    for source in [None] + sorted({r[1] for r in rows}):
        subset = [r for r in rows if source is None or r[1] == source]
        truth, pred = [r[2] for r in subset], [r[3] for r in subset]
        entry = agreement(truth, pred)
        entry["confusion_rows_consensus_cols_pipeline"] = confusion(truth, pred)
        report["pipeline_vs_consensus"][source or "all"] = entry
    return report


def load_ratings(folder: pathlib.Path) -> dict[str, dict[str, str]]:
    out = {}
    for f in sorted(folder.glob("*.json")):
        data = json.loads(f.read_text())
        out[data["rater"]] = data["ratings"]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=pathlib.Path, default=pathlib.Path("data/rating"))
    ap.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()

    raters = load_ratings(args.dir / "ratings")
    if not raters:
        raise SystemExit(f"no rating files in {args.dir}/ratings (download them from the rating page)")
    report = analyse(json.loads((args.dir / "key.json").read_text()), raters)
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.write_text(text)


if __name__ == "__main__":
    main()
