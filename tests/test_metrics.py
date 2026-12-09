import json
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.backtester import BacktestResult, Trade
from winner_trading.metrics import bootstrap_ci, compute_metrics

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def trade(pnl, costs=1.0):
    return Trade(T0, T0, 100.0, 100.0, 0.01, pnl=pnl, costs=costs, reason="signal")


def result(curve, pnls=(), hours=24):
    times = [T0 + timedelta(hours=hours * i) for i in range(len(curve))]
    return BacktestResult(10_000.0, times, list(curve), [trade(p) for p in pnls], [i % 2 == 0 for i in range(len(curve))])


def test_trade_statistics():
    m = compute_metrics(result([10_000, 10_100, 10_050, 10_150, 10_100], pnls=[100, -50, 100, -50]))
    assert m.n_trades == 4
    assert m.win_rate == 0.5
    assert m.profit_factor == pytest.approx(2.0)
    assert m.expectancy == pytest.approx(25.0)
    assert m.avg_win == pytest.approx(100) and m.avg_loss == pytest.approx(-50)
    assert m.total_costs == pytest.approx(4.0)


def test_return_and_drawdown():
    m = compute_metrics(result([10_000, 10_100, 10_050, 10_150, 10_100]))
    assert m.total_return == pytest.approx(0.01)
    assert m.max_drawdown == pytest.approx(50 / 10_100)


def test_sharpe_sign_and_undefined_cases():
    up = compute_metrics(result([10_000, 10_100, 10_150, 10_300, 10_400]))
    assert up.sharpe is not None and up.sharpe > 0
    down = compute_metrics(result([10_000, 9_900, 9_800, 9_850, 9_700]))
    assert down.sharpe < 0 and down.sortino < 0
    flat = compute_metrics(result([10_000, 10_000, 10_000, 10_000]))
    assert flat.sharpe is None  # volatilité nulle : ratio non défini
    assert compute_metrics(result([10_000, 10_000])).sharpe is None  # trop peu de points


def test_no_trades_gives_undefined_trade_metrics():
    m = compute_metrics(result([10_000, 10_000, 10_000]))
    assert m.n_trades == 0 and m.win_rate is None and m.profit_factor is None
    assert m.expectancy is None and m.expectancy_ci is None


def test_profit_factor_undefined_without_losses():
    assert compute_metrics(result([10_000, 10_100, 10_200], pnls=[100, 100])).profit_factor is None


def test_bootstrap_is_deterministic_and_brackets_the_mean():
    values = [100, -50, 80, -20, 60, -10, 90, -40]
    a, b = bootstrap_ci(values, seed=3), bootstrap_ci(values, seed=3)
    assert a == b
    mean = sum(values) / len(values)
    assert a[0] <= mean <= a[1]
    assert bootstrap_ci([5.0]) is None


def test_time_in_market():
    m = compute_metrics(result([10_000] * 4))  # in_market = T, F, T, F
    assert m.time_in_market == 0.5


def test_export_json_and_report():
    m = compute_metrics(result([10_000, 10_100, 10_050, 10_150, 10_100], pnls=[100, -50, 100, -50]))
    data = json.loads(m.to_json())
    assert data["n_trades"] == 4 and "total_return" in data
    text = m.report()
    assert "Rendement net" in text and "IC 95" in text
    assert "n/a" in compute_metrics(result([10_000, 10_000, 10_000])).report()
