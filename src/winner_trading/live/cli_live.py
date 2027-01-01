"""`python -m winner_trading live --broker replay|mt5 ...`"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading live", description=__doc__)
    p.add_argument("--broker", choices=("replay", "mt5"), required=True)
    p.add_argument("--data", help="fichier d'historique (replay)")
    p.add_argument("--symbol", default="XAUUSD")
    p.add_argument("--risk", type=float, default=0.01, help="risque par trade en fraction du capital (0.01 = 1 %)")
    p.add_argument("--risk-cap", type=float, default=0.03, help="plafond serveur du risque par trade")
    p.add_argument("--equity", type=float, default=10_000.0, help="capital de départ (replay)")
    p.add_argument("--strategie", choices=("tendance", "cassure"), default="tendance",
                   help="tendance : moyenne 200 (défaut) ; cassure : résistance franchie, objectif 3 fois le risque")  # fmt: skip
    p.add_argument("--sans-arret-pertes", action="store_true",
                   help="replay seulement : ignorer les arrêts sur perte pour mesurer la règle sur toute la période")  # fmt: skip
    p.add_argument("--journal", help="mt5 : journal/live.jsonl par défaut ; replay : aucun par défaut")
    p.add_argument("--poll", type=int, default=30, help="secondes entre deux vérifications (mt5)")
    p.add_argument("--test-unique", action="store_true",
                   help="ouvrir 0,01 lot avec stop, resserrer le stop, fermer, puis quitter")  # fmt: skip
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    from ..data import dedupe_sorted, load_csv
    from ..risk import RiskLimits
    from .engine import EngineConfig, Journal, LiveEngine
    from .run import run_loop, run_replay

    try:
        cfg = EngineConfig(symbol=a.symbol, risk_per_trade=a.risk, risk_cap=a.risk_cap, strategy=a.strategie)
    except ValueError as exc:
        print(f"Configuration refusée : {exc}")
        return 2
    if a.test_unique and a.broker != "mt5":
        print("--test-unique ne fonctionne qu'avec --broker mt5")
        return 2
    if a.sans_arret_pertes and a.broker != "replay":
        print("--sans-arret-pertes ne fonctionne qu'avec --broker replay")
        return 2
    if a.broker == "replay":
        if not a.data:
            print("--data est obligatoire en replay")
            return 2
        if a.journal and Path(a.journal).exists():  # ne jamais mélanger un replay et de vrais trades
            print(f"{a.journal} existe déjà : choisir un autre nom pour le journal du replay")
            return 2
        logging.getLogger().setLevel(logging.WARNING)
        limits = None
        if a.sans_arret_pertes:
            limits = RiskLimits(cfg.risk_cap, max_daily_loss=9, max_weekly_loss=9, max_drawdown=9, max_exposure=cfg.max_exposure)
        candles, _ = dedupe_sorted(load_csv(a.data))
        r = run_replay(candles, cfg, a.equity, journal_path=a.journal, limits=limits)
        print(f"Capital final {r['final_equity']:.0f} (départ {a.equity:.0f}) | trades {r['trades']} | "
              f"réussite {r['win_rate']:.0%} | pire repli {r['max_drawdown']:.1%}")  # fmt: skip
        print("Rendement par année : " + ", ".join(f"{y} {v:+.1%}" for y, v in r["yearly_return"].items()))
        return 0
    a.journal = a.journal or "journal/live.jsonl"
    from .mt5 import Mt5Broker, Mt5Error

    try:
        broker = Mt5Broker(a.symbol)
    except Mt5Error as exc:
        print(f"Impossible de démarrer : {exc}")
        return 1
    compte = "DÉMO" if broker.account().demo else "RÉEL"
    if a.test_unique:
        from .ordre_unique import run_test_unique

        logging.getLogger().setLevel(logging.WARNING)  # les étapes sont déjà affichées une par une
        print(f"Compte {compte} connecté. Test unique sur {a.symbol}.")
        return run_test_unique(broker, a.symbol, journal=Journal(a.journal))
    engine = LiveEngine(broker, cfg, journal=Journal(a.journal))
    engine.suivi.reprendre()
    print(f"Compte {compte} connecté. Surveillance de {a.symbol}, stratégie {a.strategie}. Créer un fichier nommé KILL pour tout arrêter.")
    try:
        run_loop(engine, a.poll)
    except KeyboardInterrupt:
        print("Arrêt demandé : les stops restent en place chez le courtier.")
    return 0
