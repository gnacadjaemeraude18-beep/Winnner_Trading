"""`python -m winner_trading train --data FICHIER [--horizon 4] [--cost 0.40] [--target direction|vol]`."""

from __future__ import annotations

import argparse
import warnings

import numpy as np


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading train", description=__doc__)
    p.add_argument("--data", required=True, help="export MT5 (TAB) ou CSV time,open,high,low,close,volume")
    p.add_argument("--horizon", type=int, default=4, help="durée du trade en bougies")
    p.add_argument("--cost", type=float, default=0.40, help="coût aller-retour en USD/once")
    p.add_argument("--target", choices=("direction", "vol"), default="direction")
    p.add_argument("--first-test-year", type=int, default=2022)
    p.add_argument("--last-test-year", type=int, default=9999)
    a = p.parse_args(argv)
    try:
        from .features import load_frame
        from .volatility import run_vol_walkforward
        from .walkforward import baseline_sma, block_bootstrap_ci, run_walkforward
    except ImportError as exc:
        print(f"Dépendances ML manquantes ({exc}). Installer : pip install -r requirements-ml.txt")
        return 1
    warnings.filterwarnings("ignore")
    df = load_frame(a.data)
    print(f"{len(df)} bougies, {df['time'].min()} -> {df['time'].max()}")
    if a.target == "vol":
        print(f"Prévision de l'amplitude des {a.horizon} prochaines bougies (walk-forward)")
        for r in run_vol_walkforward(df, a.horizon, a.first_test_year):
            print(f" {r.year}: R2 modèle {r.r2_model:.3f} | référence ATR+heure {r.r2_reference:.3f} | Spearman {r.spearman_model:.3f}")
        return 0
    res = run_walkforward(df, a.horizon, a.cost, a.first_test_year, a.last_test_year)
    print(f"Direction, trade de {a.horizon} bougies, coût {a.cost} (walk-forward, entrée à l'ouverture suivante)")
    for r in res:
        print(
            f" {r.year}: trades {r.trades}/{r.n_test}  net/trade {r.net_mean:+.3f}  total {r.net_total:+.0f}  "
            f"réussite {r.hit_rate:.3f}  AUC {r.auc:.3f}  (acheter toujours : {r.long_only_mean:+.3f})"
        )
    pnl = np.concatenate([r.pnl for r in res]) if res else np.zeros(0)
    if len(pnl):
        lo, hi = block_bootstrap_ci(pnl)
        print(f" ensemble : gain moyen par bougie {pnl.mean():+.4f}, intervalle à 95 % [{lo:+.4f} ; {hi:+.4f}]")
    print(f" bot de référence (tendance SMA 20/50) : {baseline_sma(df, a.horizon, a.cost, a.first_test_year)}")
    return 0
