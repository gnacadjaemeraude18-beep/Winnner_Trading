"""Validation walk-forward (US-7.2) : on règle sur le passé, on teste sur la période suivante.

Pour chaque fenêtre : choisir les meilleurs paramètres sur la période d'**entraînement**, puis
les appliquer, sans les retoucher, sur la période de **test** qui suit. Le résultat qui compte
est l'enchaînement des périodes de test (hors échantillon).

Un **jeu de test final** (`split_holdout`) est mis de côté avant tout réglage : il ne sert qu'une
fois, à la toute fin, pour confirmer. Le regarder pour ajuster les paramètres l'invalide.
"""
import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .backtester import BacktestResult, run_backtest_realistic
from .data import CandleSeries
from .metrics import Metrics, compute_metrics
from .strategies import Strategy


@dataclass(frozen=True)
class Fold:
    train_range: tuple[int, int]  # [début, fin) dans la série de développement
    test_range: tuple[int, int]
    params: Mapping[str, Any]
    train_score: float
    test_metrics: Metrics


@dataclass(frozen=True)
class WalkForwardResult:
    folds: list[Fold]
    oos_return: float  # rendement composé des périodes de test, hors échantillon
    oos_trades: int


def split_holdout(series: CandleSeries, fraction: float = 0.2) -> tuple[CandleSeries, CandleSeries]:
    """(développement, jeu de test final). Le second ne doit servir qu'une fois, à la fin."""
    if not 0 < fraction < 1:
        raise ValueError("fraction doit être entre 0 et 1")
    cut = int(len(series) * (1 - fraction))
    return CandleSeries(series.candles[:cut]), CandleSeries(series.candles[cut:])


def default_score(m: Metrics) -> float:
    return m.total_return


def walk_forward(
    series: CandleSeries,
    factory: Callable[..., Strategy],
    grid: Mapping[str, Sequence[Any]],
    *,
    train_len: int,
    test_len: int,
    warmup: int = 100,
    score: Callable[[Metrics], float] = default_score,
    **backtest_kwargs,
) -> WalkForwardResult:
    """`factory(**params)` construit la stratégie ; `grid` liste les valeurs à essayer.

    Les paramètres sont choisis uniquement sur [début, début + train_len). La période de test
    est exécutée avec `warmup` bougies d'historique avant elle, sans trader pendant l'échauffement.
    """
    if train_len < 1 or test_len < 1:
        raise ValueError("train_len et test_len doivent être >= 1")
    names = list(grid)
    combos = [dict(zip(names, vals, strict=True)) for vals in itertools.product(*grid.values())]
    candles = series.candles
    folds: list[Fold] = []
    start = 0
    while start + train_len + test_len <= len(candles):
        train_end = start + train_len
        test_end = train_end + test_len
        train = CandleSeries(candles[start:train_end])

        best_params, best_score = None, float("-inf")
        for params in combos:
            res = run_backtest_realistic(train, factory(**params), **backtest_kwargs)
            s = score(compute_metrics(res, n_boot=50))
            if s > best_score:
                best_params, best_score = params, s

        seg_start = max(0, train_end - warmup)
        segment = CandleSeries(candles[seg_start:test_end])
        res: BacktestResult = run_backtest_realistic(
            segment, factory(**best_params), trade_from=train_end - seg_start, **backtest_kwargs
        )
        folds.append(Fold((start, train_end), (train_end, test_end), best_params, best_score, compute_metrics(res)))
        start += test_len

    compounded = 1.0
    for f in folds:
        compounded *= 1 + f.test_metrics.total_return
    return WalkForwardResult(folds, compounded - 1, sum(f.test_metrics.n_trades for f in folds))
