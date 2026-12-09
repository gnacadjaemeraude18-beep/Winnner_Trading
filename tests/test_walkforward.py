import itertools
import math
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.data import Candle, CandleSeries
from winner_trading.strategies import SmaCross
from winner_trading.walkforward import split_holdout, walk_forward

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def make_series(n=400):
    out = []
    for i in range(n):
        p = 2000 + 50 * math.sin(i / 11) + i * 0.4
        out.append(Candle(T0 + timedelta(hours=i), p, p + 2, p - 2, p + 0.3))
    return CandleSeries(out)


def factory(fast, slow):
    return SmaCross(fast, slow)


GRID = {"fast": [3, 5], "slow": [10, 20]}


def test_holdout_split_is_disjoint_and_ordered():
    s = make_series(400)
    dev, hold = split_holdout(s, 0.2)
    assert len(dev) == 320 and len(hold) == 80
    assert dev.candles[-1].time < hold.candles[0].time


def test_holdout_fraction_validation():
    with pytest.raises(ValueError):
        split_holdout(make_series(50), 1.5)


def test_folds_are_contiguous_and_test_follows_train():
    dev, _ = split_holdout(make_series(400), 0.2)  # 320 bougies
    res = walk_forward(dev, factory, GRID, train_len=100, test_len=50, warmup=30)
    assert len(res.folds) == 4  # tests : [100,150) [150,200) [200,250) [250,300)
    for f in res.folds:
        assert f.train_range[1] == f.test_range[0]  # le test commence là où l'entraînement s'arrête
        assert f.test_range[1] <= len(dev)  # ne dépasse jamais la série de développement
    ends = [f.test_range for f in res.folds]
    assert all(a[1] == b[0] for a, b in itertools.pairwise(ends))  # fenêtres de test sans trou ni chevauchement


def test_chosen_params_come_from_the_grid():
    dev, _ = split_holdout(make_series(400), 0.2)
    res = walk_forward(dev, factory, GRID, train_len=100, test_len=50, warmup=30)
    for f in res.folds:
        assert f.params["fast"] in GRID["fast"] and f.params["slow"] in GRID["slow"]


def test_oos_return_compounds_test_periods():
    dev, _ = split_holdout(make_series(400), 0.2)
    res = walk_forward(dev, factory, GRID, train_len=100, test_len=50, warmup=30)
    expected = 1.0
    for f in res.folds:
        expected *= 1 + f.test_metrics.total_return
    assert res.oos_return == pytest.approx(expected - 1)


def test_test_period_does_not_depend_on_data_after_it():
    """Modifier des bougies après la dernière période de test ne change pas les résultats."""
    base = make_series(400)
    altered = CandleSeries(
        base.candles[:300]
        + [Candle(c.time, c.open + 80, c.high + 80, c.low + 80, c.close + 80) for c in base.candles[300:]]
    )
    a = walk_forward(CandleSeries(base.candles[:300]), factory, GRID, train_len=100, test_len=50, warmup=30)
    b = walk_forward(CandleSeries(altered.candles[:300]), factory, GRID, train_len=100, test_len=50, warmup=30)
    assert [f.params for f in a.folds] == [f.params for f in b.folds]
    assert a.oos_return == b.oos_return


def test_training_never_sees_the_test_period():
    """Changer le prix pendant la période de test ne peut pas changer les paramètres choisis."""
    base = make_series(400)
    first_test = (100, 150)
    altered = CandleSeries(
        [
            Candle(c.time, c.open + 200, c.high + 200, c.low + 200, c.close + 200)
            if first_test[0] <= i < first_test[1]
            else c
            for i, c in enumerate(base.candles)
        ]
    )
    a = walk_forward(base, factory, GRID, train_len=100, test_len=50, warmup=30)
    b = walk_forward(altered, factory, GRID, train_len=100, test_len=50, warmup=30)
    assert a.folds[0].params == b.folds[0].params  # 1er pli : réglé uniquement sur [0, 100)


def test_invalid_lengths():
    with pytest.raises(ValueError):
        walk_forward(make_series(100), factory, GRID, train_len=0, test_len=10)
