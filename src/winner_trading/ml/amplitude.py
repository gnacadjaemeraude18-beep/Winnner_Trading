"""Modèle d'amplitude utilisable en direct : entraînement, score, sauvegarde et chargement.

Score = log(amplitude prévue) - log(ATR actuel) : l'agitation attendue que l'ATR, et donc le stop de la
règle, ne voit pas encore. Le modèle est sauvé en JSON (texte LightGBM), jamais en pickle : charger
un fichier ne peut pas exécuter de code.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..data import Candle
from ..live.ai import Advice, Policy
from .features import HOUR, make_features
from .volatility import fit_lgbm, vol_target

FORMAT = 1


def candles_to_frame(candles: Sequence[Candle]) -> pd.DataFrame:
    rows = [(c.time, c.open, c.high, c.low, c.close, c.volume) for c in candles]
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


@dataclass
class AmplitudeModel:
    booster: object
    columns: list[str]
    horizon: int
    trained_until: str
    policy: Policy = field(default_factory=Policy)

    def scores(self, features: pd.DataFrame) -> np.ndarray:
        """Un score par ligne ; NaN si une donnée d'entrée manque."""
        x = features[self.columns]
        s = self.booster.predict(x) - np.log(x["atr_pct"].to_numpy())
        return np.where(x.notna().all(axis=1), s, np.nan)

    def advise(self, candles: Sequence[Candle]) -> Advice:
        feats = make_features(candles_to_frame(candles)).iloc[[-1]]
        return self.policy.advice(float(self.scores(feats)[0]))

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": FORMAT, "columns": self.columns, "horizon": self.horizon,
            "trained_until": self.trained_until, "policy": asdict(self.policy),
            "lightgbm": self.booster.model_to_string(),
        }  # fmt: skip
        path.write_text(json.dumps(payload), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> AmplitudeModel:
        import lightgbm as lgb

        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if d.get("format") != FORMAT:
            raise ValueError(f"format de modèle inconnu : {d.get('format')}")
        booster = lgb.Booster(model_str=d["lightgbm"])
        if booster.feature_name() != d["columns"]:
            raise ValueError("les colonnes du modèle ne correspondent pas")
        return cls(booster, d["columns"], d["horizon"], d["trained_until"], Policy(**d["policy"]))


def train_amplitude(df: pd.DataFrame, feats: pd.DataFrame, end: int, horizon: int = 4) -> tuple[AmplitudeModel, np.ndarray]:
    """Apprend uniquement sur les bougies avant le rang `end` (étiquettes comprises).

    Renvoie le modèle (politique neutre) et ses scores sur la fin de l'apprentissage, non vue par
    les arbres : ils servent à placer les seuils.
    """
    y = vol_target(df, horizon)
    span = (df["time"].shift(-horizon) - df["time"]).dt.total_seconds()
    ok = (span <= (horizon + 2) * HOUR) & np.isfinite(y) & feats.notna().all(axis=1)
    idx = np.where(ok & (np.arange(len(df)) < end - horizon))[0]
    if len(idx) < 1000:
        raise ValueError(f"trop peu de bougies utilisables pour entraîner ({len(idx)}) ; le volume est-il présent ?")
    cut = int(len(idx) * 0.8)
    tr, va = idx[:cut], idx[cut + horizon :]
    booster = fit_lgbm(feats, y, tr, va).booster_
    model = AmplitudeModel(booster, list(feats.columns), horizon, str(df["time"].iloc[end - 1]))
    return model, model.scores(feats.iloc[va])
