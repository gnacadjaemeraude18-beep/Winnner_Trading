from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.backtest import run_backtest_series
from winner_trading.data import Candle, CandleSeries, DataError, dedupe_sorted, load_csv
from winner_trading.strategies import SmaCross

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)  # lundi


def candle(i, close=100.0, **kw):
    return Candle(time=T0 + timedelta(hours=i), open=close, high=close + 1, low=close - 1, close=close, **kw)


def make_series(n=120, bump_after=None):
    candles = []
    for i in range(n):
        price = 100 + (i % 17) * 0.8 + i * 0.1
        if bump_after is not None and i > bump_after:
            price += 50  # le futur est modifié
        candles.append(candle(i, price))
    return CandleSeries(candles)


def test_close_time_is_open_plus_timeframe():
    assert candle(0).close_time == T0 + timedelta(hours=1)


def test_visible_at_hides_unfinished_and_future_candles():
    s = CandleSeries([candle(i) for i in range(5)])
    now = T0 + timedelta(hours=2)  # bougie 1 (01:00-02:00) connue, bougie 2 (02:00-03:00) pas encore
    assert [c.time for c in s.visible_at(now)] == [T0, T0 + timedelta(hours=1)]
    assert s.visible_at(T0) == []


def test_series_must_be_strictly_increasing():
    with pytest.raises(DataError):
        CandleSeries([candle(1), candle(0)])
    with pytest.raises(DataError):
        CandleSeries([candle(0), candle(0)])


def test_dedupe_sorted_reports_removed():
    clean, removed = dedupe_sorted([candle(2), candle(0), candle(0, 105.0), candle(1)])
    assert [c.time for c in clean] == [T0, T0 + timedelta(hours=1), T0 + timedelta(hours=2)]
    assert removed == 1
    assert clean[0].close == 105.0  # dernière occurrence conservée


def test_backtest_never_reads_the_future():
    """Modifier les prix *après* la bougie k ne doit changer en rien la courbe jusqu'à k."""
    k = 70
    base = run_backtest_series(make_series(), SmaCross(5, 20))
    altered = run_backtest_series(make_series(bump_after=k), SmaCross(5, 20))
    assert base.equity_curve[: k + 1] == altered.equity_curve[: k + 1]
    assert base.equity_curve[k + 1 :] != altered.equity_curve[k + 1 :]


def test_signal_executes_at_next_open_not_at_decision_close():
    """Un achat décidé à la clôture de la bougie i est exécuté à l'ouverture de la bougie i+1."""
    prices = [10, 10, 10, 10, 20]  # croisement haussier à la dernière bougie
    candles = [
        Candle(time=T0 + timedelta(hours=i), open=p, high=p + 1, low=p - 1, close=p)
        for i, p in enumerate(prices)
    ]
    # une bougie de plus dont l'ouverture est très différente de la clôture précédente
    candles.append(Candle(time=T0 + timedelta(hours=5), open=30, high=31, low=29, close=30))
    res = run_backtest_series(CandleSeries(candles), SmaCross(2, 4), cash=10_000, fee_rate=0.0)
    # acheté à 30 (ouverture suivante) : à la clôture 30, aucun gain ni perte
    assert res.equity_curve[-1] == pytest.approx(10_000)


def test_load_generic_csv(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("time,open,high,low,close,volume\n2024-01-01 00:00:00,1,2,0.5,1.5,10\n", encoding="utf-8")
    [c] = load_csv(f)
    assert (c.open, c.high, c.low, c.close, c.volume) == (1, 2, 0.5, 1.5, 10)
    assert c.time == T0


def test_load_mt5_export_with_server_offset(tmp_path):
    f = tmp_path / "XAUUSD.csv"
    f.write_text(
        "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n"
        "2024.01.01\t02:00:00\t2060.1\t2062\t2059\t2061\t120\t0\t25\n",
        encoding="utf-8",
    )
    [c] = load_csv(f, utc_offset_hours=2)  # serveur du broker = UTC+2
    assert c.time == T0  # 02:00 serveur = 00:00 UTC
    assert c.volume == 120


def test_load_rejects_bad_files(tmp_path):
    f = tmp_path / "bad.csv"
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(DataError):
        load_csv(f)
