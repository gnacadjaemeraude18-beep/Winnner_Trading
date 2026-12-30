"""`python -m winner_trading compare-ai --data FICHIER` : moteur en direct avec et sans IA, frais inclus.

Pour chaque année de test A, trois périodes qui ne se recouvrent jamais :
  1. apprentissage du modèle : tout ce qui précède A-1 ;
  2. réglage (choix de la politique) : année A-1 ;
  3. test : année A, rejouée une seule fois avec le choix figé.
Chaque année repart du capital de départ, moteur de risque réarmé.
"""

from __future__ import annotations

import argparse
import itertools
import math
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context

import numpy as np

from ..costs import CostModel
from ..data import Candle, dedupe_sorted, load_csv
from .ai import Advice, Policy
from .engine import EngineConfig
from .run import run_replay

WARMUP = 255  # la même fenêtre d'historique que le moteur en direct
MIN_TRAIN = 9_000  # environ 18 mois de H1
MIN_TEST = 500
# (quantile de réduction, quantile de blocage), sur des scores hors apprentissage.
GRID: tuple[tuple[float | None, float | None], ...] = (
    (0.6, None), (0.8, None), (None, 0.8), (None, 0.9), (0.6, 0.9), (0.8, 0.95),
)  # fmt: skip
FIXED = (0.6, 0.9)  # politique décidée d'avance, montrée même si le réglage préfère ne rien faire
MIN_GAIN = 0.10  # gain de Sharpe exigé en réglage, sinon politique neutre


def make_policy(ref_scores: np.ndarray, reduce_q: float | None, block_q: float | None) -> Policy:
    ref = ref_scores[np.isfinite(ref_scores)]
    reduce_above, block_above = (None if q is None else float(np.quantile(ref, q)) for q in (reduce_q, block_q))
    return Policy(reduce_above, block_above)


class ScoredAdvisor:
    """Même décision que `AmplitudeModel.advise`, avec les scores calculés d'avance (rejeu rapide)."""

    def __init__(self, scores: dict, policy: Policy):
        self.scores, self.policy = scores, policy

    def advise(self, candles: Sequence[Candle]) -> Advice:
        return self.policy.advice(self.scores[candles[-1].time])


def returns(equity: Sequence[float], start: float) -> np.ndarray:
    return np.array([b / a - 1 for a, b in itertools.pairwise([start, *equity])])


def sharpe(r: np.ndarray, per_year: float = 5_900) -> float:
    """Annualisé (environ 5 900 bougies H1 d'or par an) ; 0 si aucune variation."""
    sd = r.std() if len(r) else 0.0
    return float(r.mean() / sd * math.sqrt(per_year)) if sd > 0 else 0.0


def sharpe_diff_ci(a: np.ndarray, b: np.ndarray, block: int = 120, n: int = 1000, seed: int = 1) -> tuple[float, float]:
    """Intervalle à 95 % de Sharpe(a) - Sharpe(b), blocs d'une semaine tirés aux mêmes endroits."""
    if len(a) < 2 * block:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    offs = np.arange(block)
    out = []
    for _ in range(n):
        i = (rng.integers(0, len(a) - block + 1, len(a) // block + 1)[:, None] + offs).ravel()[: len(a)]
        out.append(sharpe(a[i]) - sharpe(b[i]))
    return (float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5)))


@dataclass
class Fold:
    year: int
    chosen: tuple[float | None, float | None] | None  # None = politique neutre
    results: dict[str, dict]  # "règle", "IA réglée", "IA fixe"


def tune(play, ref_scores: np.ndarray) -> tuple[tuple | None, Policy]:
    """Choisit la politique sur la période de réglage. `play(policy)` rejoue cette période."""
    best_q, best, best_s = None, Policy(), play(None) + MIN_GAIN
    for q in GRID:
        pol = make_policy(ref_scores, *q)
        s = play(pol)
        if s > best_s:
            best_q, best, best_s = q, pol, s
    return best_q, best


def _player(candles, scores, cfg, equity, costs):
    def play(lo: int, hi: int, policy: Policy | None) -> dict:
        lo0 = max(0, lo - WARMUP)
        adv = None if policy is None else ScoredAdvisor(scores, policy)
        r = run_replay(candles[lo0:hi], cfg, equity, costs, advisor=adv, warmup=lo - lo0, ai_applies=True)
        r["returns"] = returns(r["equity"], equity)
        return r

    return play


def fit_and_tune(candles, df, feats, train_end: int, tune_end: int, cfg, equity, costs, horizon: int = 4):
    """Modèle appris avant `train_end`, politique choisie sur [train_end, tune_end[."""
    from ..ml.amplitude import train_amplitude

    model, ref = train_amplitude(df, feats, train_end, horizon)
    scores = dict(zip((c.time for c in candles), model.scores(feats), strict=True))
    play = _player(candles, scores, cfg, equity, costs)
    q, model.policy = tune(lambda p: sharpe(play(train_end, tune_end, p)["returns"]), ref)
    return model, ref, q, play


def _fold(candles, cfg, equity, costs, y: int, cal0: int, lo: int, hi: int) -> Fold:
    from ..ml.amplitude import candles_to_frame
    from ..ml.features import make_features

    candles = candles[:hi]  # rien de ce qui suit l'année de test n'est transmis
    df = candles_to_frame(candles)
    model, ref, q, play = fit_and_tune(candles, df, make_features(df), cal0, lo, cfg, equity, costs)
    policies = {"règle": None, "IA réglée": model.policy, "IA fixe": make_policy(ref, *FIXED)}
    return Fold(y, q, {name: play(lo, hi, pol) for name, pol in policies.items()})


def compare(candles: list[Candle], cfg: EngineConfig, equity: float = 10_000.0, costs: CostModel | None = None,
            first_test_year: int = 0, jobs: int = 1) -> list[Fold]:  # fmt: skip
    years = np.array([c.time.year for c in candles])
    tasks = []
    for y in sorted(set(years.tolist())):
        test, cal = np.where(years == y)[0], np.where(years == y - 1)[0]
        if y < first_test_year or len(test) < MIN_TEST or len(cal) < MIN_TEST or cal[0] < MIN_TRAIN:
            continue
        tasks.append((candles, cfg, equity, costs, y, int(cal[0]), int(test[0]), int(test[-1]) + 1))
    if jobs <= 1:
        return [_fold(*t) for t in tasks]
    with ProcessPoolExecutor(jobs, mp_context=get_context("spawn")) as pool:
        return list(pool.map(_fold, *zip(*tasks, strict=True))) if tasks else []


def summarize(folds: list[Fold]) -> dict[str, dict]:
    out = {}
    base = np.concatenate([f.results["règle"]["returns"] for f in folds])
    for name in folds[0].results:
        r = np.concatenate([f.results[name]["returns"] for f in folds])
        curve = np.concatenate([[1.0], np.cumprod(1 + r)])
        out[name] = {
            "return": float(curve[-1] - 1),
            "max_drawdown": float((1 - curve / np.maximum.accumulate(curve)).max()),
            "sharpe": sharpe(r), "trades": sum(f.results[name]["trades"] for f in folds),
            "ci": None if name == "règle" else sharpe_diff_ci(r, base),
        }  # fmt: skip
    return out


def useful(summary: dict[str, dict]) -> bool:
    """Critère fixé avant de voir les résultats : meilleur Sharpe (intervalle au-dessus de 0) et repli pas pire."""
    ai, rule = summary["IA réglée"], summary["règle"]
    return ai["ci"][0] > 0 and ai["max_drawdown"] <= rule["max_drawdown"]


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading compare-ai", description=__doc__)
    p.add_argument("--data", required=True, help="historique H1 (export MT5 ou CSV)")
    p.add_argument("--risk", type=float, default=0.01)
    p.add_argument("--equity", type=float, default=10_000.0)
    p.add_argument("--spread", type=float, default=CostModel.spread, help="USD par once")
    p.add_argument("--slippage", type=float, default=CostModel.slippage, help="USD par once")
    p.add_argument("--commission", type=float, default=CostModel.commission_per_lot, help="USD par lot et par côté")
    p.add_argument("--first-test-year", type=int, default=0)
    p.add_argument("--jobs", type=int, default=1, help="années calculées en parallèle")
    p.add_argument("--save", help="entraîne aussi le modèle final (12 derniers mois = réglage) et l'écrit ici")
    a = p.parse_args(argv)
    try:
        import lightgbm  # noqa: F401
        import pandas  # noqa: F401
    except ImportError as exc:
        print(f"Dépendances ML manquantes ({exc}). Installer : pip install -r requirements-ml.txt")
        return 1
    candles, _ = dedupe_sorted(load_csv(a.data))
    cfg = EngineConfig(risk_per_trade=a.risk)
    costs = CostModel(a.spread, a.commission, a.slippage)
    folds = compare(candles, cfg, a.equity, costs, a.first_test_year, a.jobs)
    if not folds:
        print("Historique trop court : il faut environ 18 mois d'apprentissage, une année de réglage et une de test.")
        return 2
    print(f"{len(candles)} bougies, {candles[0].time:%Y-%m-%d} -> {candles[-1].time:%Y-%m-%d} | frais : {costs}")
    for f in folds:
        print(f"{f.year} | politique choisie sur {f.year - 1} : {f.chosen or 'neutre (aucun effet)'}")
        for name, r in f.results.items():
            halt = f" | ARRÊT {r['halted_at']:%Y-%m-%d} ({r['halt_reason']})" if r["halted_at"] else ""
            print(f"   {name:<10} rendement {r['final_equity'] / a.equity - 1:+7.1%} | repli {r['max_drawdown']:5.1%} | "
                  f"Sharpe {sharpe(r['returns']):+.2f} | trades {r['trades']}{halt}")  # fmt: skip
    s = summarize(folds)
    print("Ensemble des années de test")
    for name, r in s.items():
        ci = f" | écart de Sharpe, 95 % : [{r['ci'][0]:+.2f} ; {r['ci'][1]:+.2f}]" if r["ci"] else ""
        print(f"   {name:<10} rendement {r['return']:+7.1%} | repli {r['max_drawdown']:5.1%} | "
              f"Sharpe {r['sharpe']:+.2f} | trades {r['trades']}{ci}")  # fmt: skip
    print("Verdict : " + ("l'IA améliore le moteur." if useful(s) else "gain non démontré, laisser l'IA désactivée."))
    if a.save:
        from ..ml.amplitude import candles_to_frame
        from ..ml.features import make_features

        df = candles_to_frame(candles)
        cut = int((df["time"] < df["time"].iloc[-1] - np.timedelta64(365, "D")).sum())
        model, _, q, _ = fit_and_tune(candles, df, make_features(df), cut, len(df), cfg, a.equity, costs)
        model.save(a.save)
        print(f"Modèle écrit dans {a.save}, politique : {q or 'neutre (aucun effet)'}")
    return 0
