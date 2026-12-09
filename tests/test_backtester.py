from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.backtester import compare_costs, run_backtest_realistic
from winner_trading.costs import ZERO_COSTS, CostModel, Instrument
from winner_trading.data import Candle, CandleSeries
from winner_trading.risk import RiskLimits
from winner_trading.strategies import Signal, SmaCross

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)  # lundi


class AlwaysBuy:
    def signal(self, closes):
        return Signal.BUY


class BuyOnce:
    """Achète à la première bougie, ne vend jamais."""

    def signal(self, closes):
        return Signal.BUY if len(closes) == 1 else Signal.HOLD


def bar(i, o, h=None, low=None, c=None):
    c = o if c is None else c
    return Candle(
        time=T0 + timedelta(hours=i), open=o,
        high=max(o, c) if h is None else h, low=min(o, c) if low is None else low, close=c,
    )


def flat_then(*bars, price=2000.0):
    """Une bougie plate (signal d'achat), puis les bougies données."""
    return CandleSeries([bar(0, price), *bars])


def test_costs_reduce_the_result():
    candles = []
    for i in range(300):
        p = 2000 + 40 * __import__("math").sin(i / 9) + i * 0.3
        candles.append(bar(i, p, p + 2, p - 2, p + 0.5))
    series = CandleSeries(candles)
    gross, net = compare_costs(series, SmaCross(5, 20), costs=CostModel(spread=0.5, commission_per_lot=7, slippage=0.1))
    assert net.trades and len(gross.trades) == len(net.trades)
    assert net.equity_curve[-1] < gross.equity_curve[-1]
    assert all(t.costs > 0 for t in net.trades)


def test_lot_size_is_floored_to_step_and_risk_respected():
    # capital 10 000, risque 1 % = 100 $, stop 2 % de 2000 = 40 $/once = 4 000 $/lot -> 0,025 lot -> 0,02
    series = flat_then(bar(1, 2000, 2000, 1900, 1950))  # chute : le stop est touché
    res = run_backtest_realistic(series, BuyOnce(), costs=ZERO_COSTS)
    [t] = res.trades
    assert t.lots == pytest.approx(0.02)
    assert t.reason == "stop"
    assert t.pnl == pytest.approx(-40 * 0.02 * 100)  # perte = 80 $ <= 100 $ de risque


def test_gap_through_stop_loses_more_than_planned():
    # entrée à 2000 (stop à 1960), puis la bougie suivante ouvre à 1900 : 60 $ sous le stop
    series = flat_then(bar(1, 2000), bar(2, 1900, 1905, 1895, 1900))
    res = run_backtest_realistic(series, BuyOnce(), costs=ZERO_COSTS)
    [t] = res.trades
    assert t.reason == "stop" and t.exit_price == pytest.approx(1900)
    assert t.pnl == pytest.approx(-100 * 0.02 * 100)  # 200 $ : plus que les 80 $ prévus


def test_take_profit_and_stop_priority():
    up = flat_then(bar(1, 2000, 2100, 1999, 2090))
    res = run_backtest_realistic(up, BuyOnce(), costs=ZERO_COSTS, take_profit_r=1.0)
    assert res.trades[0].reason == "take_profit" and res.trades[0].pnl > 0
    both = flat_then(bar(1, 2000, 2100, 1900, 2000))  # stop ET take-profit dans la même bougie
    res = run_backtest_realistic(both, BuyOnce(), costs=ZERO_COSTS, take_profit_r=1.0)
    assert res.trades[0].reason == "stop"  # hypothèse prudente


def test_position_closed_at_end_of_test():
    series = flat_then(bar(1, 2000), bar(2, 2000), bar(3, 2010))
    res = run_backtest_realistic(series, BuyOnce(), costs=ZERO_COSTS)
    assert res.trades[-1].reason == "fin_de_test"
    assert res.equity_curve[-1] == pytest.approx(res.initial_cash + res.trades[-1].pnl)


def test_entry_refused_when_minimum_lot_exceeds_risk():
    series = flat_then(bar(1, 2000), bar(2, 2000))
    res = run_backtest_realistic(series, BuyOnce(), cash=500.0, costs=ZERO_COSTS)
    assert res.trades == [] and res.skipped["lot_minimum"] == 1


def test_risk_engine_can_veto_entries():
    series = flat_then(bar(1, 2000), bar(2, 2000))
    res = run_backtest_realistic(series, BuyOnce(), costs=ZERO_COSTS, limits=RiskLimits(max_exposure=0.01))
    assert res.trades == [] and res.skipped["veto_risque"] == 1
    assert "exposition" in res.veto_reasons[0][1][0]


def test_spread_and_slippage_make_entry_worse_than_open():
    series = flat_then(bar(1, 2000), bar(2, 2000))
    res = run_backtest_realistic(series, BuyOnce(), costs=CostModel(spread=0.3, slippage=0.1))
    assert res.trades[0].entry_price == pytest.approx(2000.4)


def test_warmup_period_does_not_trade():
    candles = [bar(i, 2000 + i) for i in range(50)]
    res = run_backtest_realistic(CandleSeries(candles), AlwaysBuy(), trade_from=30, costs=ZERO_COSTS)
    assert len(res.times) == 20
    assert all(t.entry_time >= candles[30].time for t in res.trades)


def test_never_reads_the_future():
    def make(bump_after=None):
        out = []
        for i in range(200):
            p = 2000 + (i % 23) * 3 + i * 0.5 + (60 if bump_after is not None and i > bump_after else 0)
            out.append(bar(i, p, p + 3, p - 3, p + 1))
        return CandleSeries(out)

    k = 120
    base = run_backtest_realistic(make(), SmaCross(5, 20))
    altered = run_backtest_realistic(make(bump_after=k), SmaCross(5, 20))
    assert base.equity_curve[: k + 1] == altered.equity_curve[: k + 1]


def test_instrument_rounding():
    inst = Instrument(lot_step=0.01)
    assert inst.round_lots(0.0299) == pytest.approx(0.02)
    assert inst.round_lots(0.03) == pytest.approx(0.03)
    assert inst.round_lots(0.0099) == 0


def test_instrument_and_costs_from_config_dicts():
    from winner_trading.costs import costs_from_dict, instrument_from_dict

    inst = instrument_from_dict({"name": "XAUUSD", "contract_size": 100, "min_lot": 0.01, "lot_step": 0.01})
    assert inst.contract_size == 100
    assert costs_from_dict({"spread": 0.4}).spread == 0.4
    assert costs_from_dict(None).slippage == CostModel().slippage
