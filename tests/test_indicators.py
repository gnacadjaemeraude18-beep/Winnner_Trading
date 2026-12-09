import math
import random

import pytest

from winner_trading.indicators import atr, bollinger, ema, rsi, sma
from winner_trading.validation import assert_causal

random.seed(7)
PRICES = [100.0]
for _ in range(199):
    PRICES.append(max(1.0, PRICES[-1] + random.uniform(-2, 2)))
HIGHS = [p + random.uniform(0, 1.5) for p in PRICES]
LOWS = [p - random.uniform(0, 1.5) for p in PRICES]


def test_sma_known_values():
    assert sma([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]


def test_ema_known_values():
    assert ema([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]


def test_rsi_extremes_and_flat():
    assert rsi(list(range(1, 30)), 14)[-1] == 100.0
    assert rsi(list(range(30, 1, -1)), 14)[-1] == pytest.approx(0.0)
    assert rsi([5.0] * 30, 14)[-1] == 50.0


def test_rsi_hand_example():
    assert rsi([1, 2, 1], 2)[2] == pytest.approx(50.0)


def test_rsi_is_bounded():
    values = [v for v in rsi(PRICES, 14) if v is not None]
    assert values and all(0 <= v <= 100 for v in values)


def test_atr_known_values():
    out = atr([10, 11, 12], [9, 10, 11], [9.5, 10.5, 11.5], 2)
    assert out[0] is None
    assert out[1] == pytest.approx(1.25)
    assert out[2] == pytest.approx(1.375)


def test_bollinger_constant_series():
    assert bollinger([5.0] * 4, 3)[-1] == (5.0, 5.0, 5.0)


def test_bollinger_bands_are_symmetric():
    mid, up, low = bollinger(PRICES, 20)[-1]
    assert math.isclose(up - mid, mid - low)


def test_leading_values_are_none():
    assert sma(PRICES, 20)[:19] == [None] * 19
    assert rsi(PRICES, 14)[:14] == [None] * 14


def test_invalid_period():
    with pytest.raises(ValueError):
        sma([1, 2], 0)


@pytest.mark.parametrize(
    "fn",
    [
        lambda v: sma(v, 10),
        lambda v: ema(v, 10),
        lambda v: rsi(v, 14),
        lambda v: bollinger(v, 20),
    ],
)
def test_single_series_indicators_never_read_the_future(fn):
    assert_causal(fn, PRICES)


def test_atr_never_reads_the_future():
    assert_causal(lambda h, low, c: atr(h, low, c, 14), HIGHS, LOWS, PRICES)


def test_assert_causal_catches_a_cheating_indicator():
    def cheating(values):  # regarde la valeur suivante : triche
        return [values[min(i + 1, len(values) - 1)] for i in range(len(values))]

    with pytest.raises(AssertionError, match="Fuite du futur"):
        assert_causal(cheating, PRICES)
