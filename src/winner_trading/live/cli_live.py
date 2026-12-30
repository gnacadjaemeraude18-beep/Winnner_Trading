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
    p.add_argument("--risk", type=float, default=None,
                   help="risque par trade en fraction du capital (0.01 = 1 %%). Absent : valeur du tableau de bord, sinon 1 %%")  # fmt: skip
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
    from .etat import Liaison, ecrire_json, lire_json
    from .run import run_loop, run_replay

    try:
        cfg = EngineConfig(symbol=a.symbol, risk_per_trade=0.01 if a.risk is None else a.risk, risk_cap=a.risk_cap)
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
    liaison = Liaison(engine, Path(a.journal).parent)
    if a.risk is not None:  # un --risk explicite devient le réglage affiché par le tableau de bord
        ecrire_json(liaison.reglages_path, {**(lire_json(liaison.reglages_path) or {}), "risque": a.risk})
    print("Tableau de bord : lancer « python -m winner_trading dashboard » dans une autre fenêtre.")
    try:
        run_loop(engine, a.poll, on_tick=liaison.tick)
        liaison.arret("toutes ses positions sont fermées (arrêt d'urgence)")
    except KeyboardInterrupt:
        liaison.arret("arrêté à la main (Ctrl+C), les stops restent en place")
        print("Arrêt demandé : les stops restent en place chez le courtier.")
    except Exception as exc:
        liaison.arret(f"erreur : {type(exc).__name__}: {exc}")
        raise
    return 0
