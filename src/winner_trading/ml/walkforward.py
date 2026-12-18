"""Entraînement en walk-forward : on apprend sur le passé, on teste sur une année jamais vue.

Rien de ce qui sert à choisir (arrêt précoce, seuil de confiance) ne touche la période de test :
tout est décidé sur la fin de la période d'entraînement (validation).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .features import make_features, make_labels

MARGINS = (0.0, 0.02, 0.04, 0.06, 0.08, 0.10, 0.12)
NO_TRADE = 1.0  # marge impossible : aucun trade


@dataclass
class FoldResult:
    year: int
    n_test: int
    trades: int
    net_mean: float  # USD/once par trade, après coûts
    net_total: float
    hit_rate: float
    long_only_mean: float  # toujours acheter, sur les mêmes bougies
    margin: float
    auc: float
    pnl: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(0))


def _auc(y: np.ndarray, p: np.ndarray) -> float:
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, p)) if len(set(y)) > 1 else float("nan")


def decide(p: np.ndarray, margin: float) -> np.ndarray:
    """+1 acheter, -1 vendre, 0 rien."""
    side = np.zeros(len(p), dtype=int)
    side[p > 0.5 + margin] = 1
    side[p < 0.5 - margin] = -1
    return side


def net_pnl(side: np.ndarray, ret: np.ndarray, cost: float) -> np.ndarray:
    """Gain net par bougie (0 si pas de trade) : le coût est payé à chaque trade."""
    return np.where(side != 0, side * ret - cost, 0.0)


def pick_margin(p_val: np.ndarray, ret_val: np.ndarray, cost: float, min_trades: int = 150) -> float:
    """Choisit la marge sur la validation (jamais sur le test)."""
    best, best_m = 0.0, NO_TRADE  # on ne trade que si la validation montre un gain net > 0
    for m in MARGINS:
        side = decide(p_val, m)
        n = int((side != 0).sum())
        if n < min_trades:
            continue
        score = net_pnl(side, ret_val, cost).sum() / n
        if score > best:
            best, best_m = score, m
    return best_m


def default_params(seed: int = 7) -> dict:
    return {
        "objective": "binary",
        "learning_rate": 0.03,
        "num_leaves": 15,
        "min_child_samples": 300,
        "feature_fraction": 0.7,
        "bagging_fraction": 0.7,
        "bagging_freq": 1,
        "lambda_l2": 10.0,
        "n_estimators": 600,
        "random_state": seed,
        "verbose": -1,
        "n_jobs": 8,
    }


def run_walkforward(
    df: pd.DataFrame,
    horizon: int = 4,
    cost: float = 0.40,
    first_test_year: int = 2022,
    last_test_year: int = 9999,
    min_train_years: int = 2,
    params: dict | None = None,
    use_calendar: pd.DataFrame | None = None,
) -> list[FoldResult]:
    import lightgbm as lgb

    feats = make_features(df)
    if use_calendar is not None:
        feats = feats.join(use_calendar)
    lab = make_labels(df, horizon)
    year = df["time"].dt.year
    ok = lab["valid"] & feats.notna().all(axis=1)
    results: list[FoldResult] = []
    for ty in sorted(year.unique()):
        if ty < first_test_year or ty > last_test_year:
            continue
        # période d'entraînement : tout ce qui précède l'année de test, avec un embargo
        # de `horizon` bougies pour que les étiquettes ne débordent pas sur le test.
        test_idx = np.where(ok & (year == ty))[0]
        if len(test_idx) < 500:
            continue
        start_test = test_idx[0]
        train_all = np.where(ok & (np.arange(len(df)) < start_test - horizon))[0]
        if year.iloc[train_all[0]] > ty - min_train_years:
            continue
        # validation = les 20 % les plus récents de l'entraînement (avec embargo)
        cut = int(len(train_all) * 0.8)
        tr, va = train_all[:cut], train_all[cut + horizon :]
        model = lgb.LGBMClassifier(**(params or default_params()))
        model.fit(
            feats.iloc[tr],
            lab["up"].iloc[tr],
            eval_set=[(feats.iloc[va], lab["up"].iloc[va])],
            callbacks=[lgb.early_stopping(50, verbose=False)],
        )
        p_val = model.predict_proba(feats.iloc[va])[:, 1]
        margin = pick_margin(p_val, lab["ret"].iloc[va].to_numpy(), cost)
        p_te = model.predict_proba(feats.iloc[test_idx])[:, 1]
        ret_te = lab["ret"].iloc[test_idx].to_numpy()
        side = decide(p_te, margin)
        pnl = net_pnl(side, ret_te, cost)
        n = int((side != 0).sum())
        results.append(
            FoldResult(
                year=int(ty),
                n_test=len(test_idx),
                trades=n,
                net_mean=float(pnl.sum() / n) if n else 0.0,
                net_total=float(pnl.sum()),
                hit_rate=float(((side * ret_te) > 0)[side != 0].mean()) if n else 0.0,
                long_only_mean=float((ret_te - cost).mean()),
                margin=margin,
                auc=_auc(lab["up"].iloc[test_idx].to_numpy(), p_te),
                pnl=pnl,
            )
        )
    return results


def baseline_sma(df: pd.DataFrame, horizon: int, cost: float, first_test_year: int = 2022) -> dict:
    """Le bot de référence : tendance SMA 20/50 (long si rapide > lente, short sinon), à chaque bougie."""
    c = df["close"]
    side = np.where(c.rolling(20).mean() > c.rolling(50).mean(), 1, -1)
    lab = make_labels(df, horizon)
    year = df["time"].dt.year
    m = (year >= first_test_year) & lab["valid"] & c.rolling(50).mean().notna()
    pnl = net_pnl(side[m.to_numpy()], lab["ret"][m].to_numpy(), cost)
    return {"trades": int(m.sum()), "net_mean": float(pnl.mean()), "net_total": float(pnl.sum())}


def block_bootstrap_ci(pnl: np.ndarray, block: int = 48, n: int = 2000, seed: int = 1) -> tuple[float, float]:
    """Intervalle à 95 % du gain moyen par bougie, en tenant compte de l'autocorrélation."""
    rng = np.random.default_rng(seed)
    L = len(pnl)
    if L < 2 * block:
        return (float("nan"), float("nan"))
    k = L // block + 1
    means = np.empty(n)
    for i in range(n):
        starts = rng.integers(0, L - block, size=k)
        means[i] = np.concatenate([pnl[s : s + block] for s in starts])[:L].mean()
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))
