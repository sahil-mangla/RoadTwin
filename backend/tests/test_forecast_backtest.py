"""The forecast backtest script keeps running as the forecaster evolves."""

from backend.scripts.backtest_forecast import SCENARIOS, run


def test_backtest_runs_and_reports_every_scenario():
    report = run(seeds=1)
    assert report["origins_used"] > 0
    for name in SCENARIOS:
        assert f"{name}/current" in report["mae_by_scenario"]
    assert 0.0 <= report["failure_probability"]["brier"] <= 1.0
    # Holding the last value is never better than a trend on a steady decline.
    m = report["mae_by_scenario"]
    assert m["fast_linear/current"] < m["fast_linear/naive_last"]
