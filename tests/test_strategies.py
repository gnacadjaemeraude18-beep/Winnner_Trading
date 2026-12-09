import pytest

from winner_trading.strategies import DonchianBreakout, MeanReversionRsi, Signal, SmaCross


def test_all_strategies_hold_without_enough_history():
    for s in (SmaCross(2, 3), MeanReversionRsi(14), DonchianBreakout(20)):
        assert s.signal([1.0, 2.0]) is Signal.HOLD


def test_rsi_buys_oversold_and_sells_overbought():
    falling = [100 - i for i in range(30)]
    rising = [100 + i for i in range(30)]
    s = MeanReversionRsi(14, 30, 70)
    assert s.signal(falling) is Signal.BUY
    assert s.signal(rising) is Signal.SELL
    assert s.signal([100 + (i % 2) for i in range(30)]) is Signal.HOLD


def test_rsi_rejects_bad_thresholds():
    with pytest.raises(ValueError):
        MeanReversionRsi(14, 70, 30)


def test_breakout_up_and_down():
    s = DonchianBreakout(5)
    base = [10, 11, 10, 11, 10]
    assert s.signal([*base, 12]) is Signal.BUY
    assert s.signal([*base, 9]) is Signal.SELL
    assert s.signal([*base, 10.5]) is Signal.HOLD


def test_breakout_ignores_current_bar_in_window():
    s = DonchianBreakout(3)
    assert s.signal([5, 5, 5, 5]) is Signal.HOLD  # égal au plus haut : pas de cassure
