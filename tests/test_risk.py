import pytest

from winner_trading.risk import position_size


def test_risks_one_percent():
    # 10 000 de capital, 1 % risqué, stop à 2 : on risque 100 → 50 unités... limitées par le capital
    qty = position_size(10_000, 0.01, 100, 98)
    assert qty == pytest.approx(50)


def test_never_exceeds_capital():
    qty = position_size(1_000, 0.5, 100, 99.9)
    assert qty * 100 <= 1_000


def test_invalid_stop():
    with pytest.raises(ValueError):
        position_size(1_000, 0.01, 100, 100)
