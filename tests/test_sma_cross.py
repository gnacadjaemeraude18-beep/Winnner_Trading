import pytest

from winner_trading.strategies import Signal, SmaCross


def test_hold_when_not_enough_data():
    assert SmaCross(2, 3).signal([1, 2, 3]) is Signal.HOLD


def test_buy_on_upward_cross():
    closes = [10, 9, 8, 7, 8, 12]
    assert SmaCross(2, 4).signal(closes) is Signal.BUY


def test_sell_on_downward_cross():
    closes = [7, 8, 9, 10, 9, 5]
    assert SmaCross(2, 4).signal(closes) is Signal.SELL


def test_invalid_periods():
    with pytest.raises(ValueError):
        SmaCross(10, 5)
