"""Prévision de la volatilité : amplitude (haut - bas) des `horizon` prochaines bougies.

Contrairement à la direction (qui ressemble au hasard sur nos données), l'amplitude est en partie
prévisible. Elle sert au moteur de risque (taille de position, stop) et à la pause avant un
mouvement attendu. Référence honnête : ATR calibré + moyenne par heure, que le modèle doit battre.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .features import HOUR, make_features


@dataclass
class VolFold:
    year: int
    r2_model: float
    r2_reference: float
    spearman_model: float


def vol_target(df: pd.DataFrame, horizon: int) -> pd.Series:
    hi = df["high"][::-1].rolling(horizon).max()[::-1].shift(-1)
    lo = df["low"][::-1].rolling(horizon).min()[::-1].shift(-1)
    return np.log((hi - lo) / df["close"])


def _r2(y: np.ndarray, q: np.ndarray) -> float:
    return float(1 - ((y - q) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def fit_lgbm(f: pd.DataFrame, y: pd.Series, tr: np.ndarray, va: np.ndarray):
    """Entraîne sur `tr`, arrêt précoce sur `va` (rangs de lignes)."""
    import lightgbm as lgb

    model = lgb.LGBMRegressor(
        learning_rate=0.03, num_leaves=15, min_child_samples=300, feature_fraction=0.7,
        bagging_fraction=0.7, bagging_freq=1, lambda_l2=10.0, n_estimators=800,
        random_state=7, verbose=-1, n_jobs=8,
    )  # fmt: skip
    model.fit(f.iloc[tr], y.iloc[tr], eval_set=[(f.iloc[va], y.iloc[va])],
              callbacks=[lgb.early_stopping(50, verbose=False)])  # fmt: skip
    return model


def run_vol_walkforward(df: pd.DataFrame, horizon: int = 4, first_test_year: int = 2022) -> list[VolFold]:
    from scipy.stats import spearmanr

    f = make_features(df)
    y = vol_target(df, horizon)
    span = (df["time"].shift(-horizon) - df["time"]).dt.total_seconds()
    ok = (span <= (horizon + 2) * HOUR) & y.notna() & f.notna().all(axis=1)
    year = df["time"].dt.year
    hour = df["time"].dt.hour.to_numpy()
    out: list[VolFold] = []
    for ty in sorted(year.unique()):
        if ty < first_test_year:
            continue
        te = np.where(ok & (year == ty))[0]
        if len(te) < 500:
            continue
        tr_all = np.where(ok & (np.arange(len(df)) < te[0] - horizon))[0]
        cut = int(len(tr_all) * 0.8)
        tr, va = tr_all[:cut], tr_all[cut + horizon :]
        model = fit_lgbm(f, y, tr, va)
        p, yt = model.predict(f.iloc[te]), y.iloc[te].to_numpy()
        log_atr = np.log(f["atr_pct"])
        coef = np.polyfit(log_atr.iloc[tr_all], y.iloc[tr_all], 1)
        resid = y.iloc[tr_all].to_numpy() - np.polyval(coef, log_atr.iloc[tr_all])
        by_hour = pd.Series(resid).groupby(hour[tr_all]).mean()
        ref = np.polyval(coef, log_atr.iloc[te]) + pd.Series(hour[te]).map(by_hour).fillna(0).to_numpy()
        out.append(VolFold(int(ty), _r2(yt, p), _r2(yt, ref), float(spearmanr(p, yt)[0])))
    return out
