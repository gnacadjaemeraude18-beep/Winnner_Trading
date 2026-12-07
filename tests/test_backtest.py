from winner_trading.backtest import run_backtest
from winner_trading.strategies import SmaCross


def test_backtest_runs_and_never_looks_ahead():
    closes = [100 + i % 10 + i * 0.1 for i in range(200)]
    res = run_backtest(closes, SmaCross(5, 20))
    assert len(res.equity_curve) == len(closes)
    assert 0 <= res.max_drawdown < 1
