"""Backtests the health-forecast methods on synthetic segment histories.

    python -m backend.scripts.backtest_forecast --out data/eval/forecast_backtest.json

Real longitudinal data does not exist yet, so this checks the *method*, not
the road: each scenario has a known true health curve, measured with noise at
irregular intervals. At every forecast origin that passes the minimum-data
gate, the current method (OLS below `forecast_holt_min_points`, damped Holt
from there) is compared with forced-linear, forced-Holt and a naive
"health stays where it is" baseline, against a later noisy measurement, just
as `ForecastEvaluation` does in production. It also checks whether the stated
failure probability and confidence mean anything.

Synthetic curves can only expose method problems (bias after a repair,
over-confidence, a bad OLS/Holt switch point). They cannot say how real
roads deteriorate, so a good score here is necessary, not sufficient.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import zlib
from collections import defaultdict

import numpy as np
from scipy.stats import spearmanr

from backend.core.config import settings
from backend.services.intelligence.deterioration import check_history
from backend.services.intelligence.forecast import HORIZONS_DAYS, forecast_health

EPOCH = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
NOISE_SD = 2.0  # health points of measurement noise


def _clip(x: float) -> float:
    return float(min(100.0, max(0.0, x)))


# True health as a function of day. Each one stresses a different assumption.
SCENARIOS = {
    "stable": lambda t: 82.0,
    "slow_linear": lambda t: _clip(88 - 0.05 * t),
    "fast_linear": lambda t: _clip(92 - 0.20 * t),
    "plateau": lambda t: _clip(90 - 28 * (1 - math.exp(-t / 60))),
    "accelerating": lambda t: _clip(90 - 0.0007 * t * t),
    "repair_at_200": lambda t: _clip((88 - 0.15 * t) + (35 if t >= 200 else 0)),
}


# Day the repair happens; forecasts after it only see post-repair points.
RESET_DAY = {"repair_at_200": 200.0}


def observation_days(rng: np.random.Generator, horizon: float = 300.0) -> list[float]:
    days, t = [0.0], 0.0
    while True:
        t += float(np.clip(rng.exponential(7.0), 1.0, 21.0))
        if t > horizon:
            return days
        days.append(t)


def run(seeds: int, cfg=settings, samples: list | None = None) -> dict:
    holt_cfg = cfg.model_copy(update={"forecast_holt_min_points": 2})
    linear_cfg = cfg.model_copy(update={"forecast_holt_min_points": 10**9})
    thr = cfg.forecast_failure_health_threshold

    # rows: (scenario, n_points, horizon, method) -> list of (pred, actual)
    errors: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    fail_pairs: list[tuple[float, int]] = []          # (stated prob, did it fail)
    conf_pairs: list[tuple[float, float]] = []        # (stated confidence, abs error)
    gated_out = used = 0

    for name, curve in SCENARIOS.items():
        for seed in range(seeds):
            rng = np.random.default_rng(zlib.crc32(f"{name}:{seed}".encode()))
            days = observation_days(rng)
            obs = [curve(d) + rng.normal(0, NOISE_SD) for d in days]
            points_all = [(EPOCH + dt.timedelta(days=d), _clip(h)) for d, h in zip(days, obs)]
            reset = RESET_DAY.get(name)
            for k in range(1, len(days) + 1):
                points = points_all[:k]
                if reset is not None and days[k - 1] >= reset:
                    # production restarts the history at a repair
                    points = [p for p, d in zip(points, days) if d >= reset]
                if not check_history(points, observation_reports=len(points), cfg=cfg).sufficient:
                    gated_out += 1
                    continue
                used += 1
                origin = days[k - 1]
                kk = len(points)
                current = forecast_health(points, cfg)
                lin = forecast_health(points, linear_cfg)
                holt = forecast_health(points, holt_cfg)
                for i, h in enumerate(HORIZONS_DAYS):
                    actual = _clip(curve(origin + h) + rng.normal(0, NOISE_SD))
                    last = points[-1][1]
                    for method, pred in (
                        ("current", current[i].predicted_health_score),
                        ("linear", lin[i].predicted_health_score),
                        ("holt", holt[i].predicted_health_score),
                        ("naive_last", last),
                    ):
                        errors[(name, kk, h, method)].append((pred, actual))
                    if samples is not None:
                        samples.append((name, h, current[i].predicted_health_score, current[i].sigma, actual))
                    fail_pairs.append((current[i].failure_probability, int(actual < thr)))
                    conf_pairs.append(
                        (current[i].confidence, abs(current[i].predicted_health_score - actual))
                    )

    def mae(pairs):
        return float(np.mean([abs(p - a) for p, a in pairs])) if pairs else float("nan")

    def agg(pred_filter):
        out = defaultdict(list)
        for (name, k, h, method), pairs in errors.items():
            key = pred_filter(name, k, h, method)
            if key is not None:
                out[key].extend(pairs)
        return out

    by_scenario = agg(lambda n, k, h, m: (n, m))
    by_horizon = agg(lambda n, k, h, m: (h, m))
    by_points = agg(lambda n, k, h, m: ((4 if k < 5 else 5 if k < 6 else 6 if k < 8 else 8 if k < 12 else 12), m) if m in ("linear", "holt") else None)

    report = {
        "seeds": seeds,
        "noise_sd": NOISE_SD,
        "origins_used": used,
        "origins_gated_out": gated_out,
        "mae_by_scenario": {
            f"{n}/{m}": round(mae(p), 2) for (n, m), p in sorted(by_scenario.items())
        },
        "mae_by_horizon": {f"{h}d/{m}": round(mae(p), 2) for (h, m), p in sorted(by_horizon.items())},
        "bias_by_scenario_current": {
            n: round(float(np.mean([p - a for p, a in by_scenario[(n, 'current')]])), 2)
            for n in SCENARIOS
        },
        "mae_linear_vs_holt_by_history_length": {
            f"{k}+pts/{m}": round(mae(p), 2) for (k, m), p in sorted(by_points.items())
        },
    }

    # Failure probability: reliability by bin + Brier score vs "always base rate".
    bins = [(0, 0.05), (0.05, 0.2), (0.2, 0.5), (0.5, 0.8), (0.8, 1.0001)]
    rel = []
    for lo, hi in bins:
        sel = [(p, y) for p, y in fail_pairs if lo <= p < hi]
        if sel:
            rel.append(
                {
                    "stated": f"{lo:.2f}-{min(hi, 1):.2f}",
                    "n": len(sel),
                    "mean_stated": round(float(np.mean([p for p, _ in sel])), 3),
                    "observed_rate": round(float(np.mean([y for _, y in sel])), 3),
                }
            )
    base = float(np.mean([y for _, y in fail_pairs]))
    report["failure_probability"] = {
        "reliability": rel,
        "brier": round(float(np.mean([(p - y) ** 2 for p, y in fail_pairs])), 4),
        "brier_base_rate_only": round(base * (1 - base), 4),
    }

    conf, err = zip(*conf_pairs)
    rho = spearmanr(conf, err).statistic
    report["confidence_vs_abs_error_spearman"] = round(float(rho), 3)  # want clearly negative
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--out", type=str)
    args = ap.parse_args()
    report = run(args.seeds)
    print(json.dumps(report, indent=2))
    if args.out:
        import pathlib

        path = pathlib.Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
