"""`python -m winner_trading live --broker replay|mt5 ...`"""

from __future__ import annotations

import argparse
import logging


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading live", description=__doc__)
    p.add_argument("--broker", choices=("replay", "mt5"), required=True)
    p.add_argument("--data", help="fichier d'historique (replay)")
    p.add_argument("--symbol", default="XAUUSD")
    p.add_argument("--risk", type=float, default=0.01, help="risque par trade en fraction du capital (0.01 = 1 %)")
    p.add_argument("--risk-cap", type=float, default=0.03, help="plafond serveur du risque par trade")
    p.add_argument("--equity", type=float, default=10_000.0, help="capital de départ (replay)")
    p.add_argument("--journal", default="journal/live.jsonl")
    p.add_argument("--poll", type=int, default=30, help="secondes entre deux vérifications (mt5)")
    p.add_argument("--test-unique", action="store_true",
                   help="ouvrir 0,01 lot avec stop, resserrer le stop, fermer, puis quitter")  # fmt: skip
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    from ..data import dedupe_sorted, load_csv
    from .engine import EngineConfig, Journal, LiveEngine
    from .run import run_loop, run_replay

    try:
        cfg = EngineConfig(symbol=a.symbol, risk_per_trade=a.risk, risk_cap=a.risk_cap)
    except ValueError as exc:
        print(f"Configuration refusée : {exc}")
        return 2
    if a.test_unique and a.broker != "mt5":
        print("--test-unique ne fonctionne qu'avec --broker mt5")
        return 2
    if a.broker == "replay":
        if not a.data:
            print("--data est obligatoire en replay")
            return 2
        logging.getLogger().setLevel(logging.WARNING)
        candles, _ = dedupe_sorted(load_csv(a.data))
        r = run_replay(candles, cfg, a.equity)
        print(f"Capital final {r['final_equity']:.0f} (départ {a.equity:.0f}) | trades {r['trades']} | "
              f"réussite {r['win_rate']:.0%} | pire repli {r['max_drawdown']:.1%}")  # fmt: skip
        print("Rendement par année : " + ", ".join(f"{y} {v:+.1%}" for y, v in r["yearly_return"].items()))
        return 0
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
    print(f"Compte {compte} connecté. Surveillance de {a.symbol}. Créer un fichier nommé KILL pour tout arrêter.")
    try:
        run_loop(engine, a.poll)
    except KeyboardInterrupt:
        print("Arrêt demandé : les stops restent en place chez le courtier.")
    return 0
