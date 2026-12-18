"""Indicateurs d'entrée et étiquettes du modèle maison (nécessite numpy et pandas).

Règle d'or : à la clôture de la bougie t, on ne connaît que les bougies <= t.
Le trade simulé entre à l'ouverture de t+1 et sort à la clôture de t+H (anti look-ahead).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

HOUR = 3600


def load_frame(path: str | Path, utc_offset_hours: float = 0.0) -> pd.DataFrame:
    """Charge un export MT5 (TAB, <DATE> <TIME> ...) ou un CSV time,open,high,low,close,volume."""
    with open(path, encoding="utf-8-sig") as f:
        head = f.readline()
    sep = "\t" if "\t" in head else ","
    df = pd.read_csv(path, sep=sep, encoding="utf-8-sig")
    df.columns = [c.strip().strip("<>").lower() for c in df.columns]
    if {"date", "time"} <= set(df.columns):
        stamp = pd.to_datetime(df["date"] + " " + df["time"], format="%Y.%m.%d %H:%M:%S")
    else:
        stamp = pd.to_datetime(df["time"])
    df["time"] = stamp - pd.Timedelta(hours=utc_offset_hours)
    if "tickvol" in df.columns:
        df["volume"] = df["tickvol"].astype(float)
    elif "volume" not in df.columns:
        df["volume"] = 0.0
    keep = ["time", "open", "high", "low", "close", "volume"]
    out = df[keep].drop_duplicates("time").sort_values("time").reset_index(drop=True)
    return out


def _rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def make_features(df: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par bougie, uniquement à partir du passé (fenêtres glissantes vers l'arrière)."""
    c, o, h, lo = df["close"], df["open"], df["high"], df["low"]
    f = pd.DataFrame(index=df.index)
    lr = np.log(c).diff()
    for n in (1, 2, 3, 6, 12, 24, 48, 120):
        f[f"ret_{n}"] = np.log(c).diff(n)
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
    atr14 = tr.ewm(alpha=1 / 14, adjust=False).mean()
    f["atr_pct"] = atr14 / c
    for n in (12, 24, 96):
        f[f"vol_{n}"] = lr.rolling(n).std()
    f["vol_ratio"] = f["vol_12"] / f["vol_96"]
    f["rsi_14"] = _rsi(c, 14)
    f["rsi_6"] = _rsi(c, 6)
    for n in (20, 50, 200):
        f[f"dist_sma_{n}"] = (c - c.rolling(n).mean()) / atr14
    f["sma_20_50"] = (c.rolling(20).mean() - c.rolling(50).mean()) / atr14
    for n in (24, 96):
        hi, lw = h.rolling(n).max(), lo.rolling(n).min()
        f[f"pos_range_{n}"] = (c - lw) / (hi - lw).replace(0, np.nan)
        f[f"range_{n}"] = (hi - lw) / atr14
    rng = (h - lo).replace(0, np.nan)
    f["body"] = (c - o) / rng
    f["upper_wick"] = (h - np.maximum(c, o)) / rng
    f["lower_wick"] = (np.minimum(c, o) - lo) / rng
    f["bar_range_atr"] = (h - lo) / atr14
    vol = df["volume"].replace(0, np.nan)
    f["vol_rel_24"] = vol / vol.rolling(24).mean()
    hour = df["time"].dt.hour
    dow = df["time"].dt.dayofweek
    f["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    f["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    f["dow"] = dow
    return f.replace([np.inf, -np.inf], np.nan)


def make_labels(df: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Résultat brut d'un trade : entrée à l'ouverture de t+1, sortie à la clôture de t+horizon.

    `ret` est en prix (USD/once), positif si le prix monte. `valid` exclut les trades qui
    traversent un week-end ou un long trou (durée > horizon + 2 heures).
    """
    entry = df["open"].shift(-1)
    exit_ = df["close"].shift(-horizon)
    span = (df["time"].shift(-horizon) - df["time"]).dt.total_seconds()
    out = pd.DataFrame(index=df.index)
    out["ret"] = exit_ - entry
    out["valid"] = (span <= (horizon + 2) * HOUR) & out["ret"].notna()
    out["up"] = (out["ret"] > 0).astype(int)
    return out
