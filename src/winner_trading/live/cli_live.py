"""`python -m winner_trading live --broker replay|mt5 ...`"""

from __future__ import annotations

import argparse
import logging


def load_advisor(path: str | None):
    """Modèle d'amplitude, ou None (règle seule) s'il n'est pas demandé ou pas utilisable."""
    if not path:
        print("IA : désactivée, règle seule.")
        return None
    try:
        from ..ml.amplitude import AmplitudeModel

        model = AmplitudeModel.load(path)
    except Exception as exc:  # noqa: BLE001 - fichier absent ou abîmé, dépendances ML manquantes : le moteur tourne quand même
        print(f"IA : modèle inutilisable ({type(exc).__name__}: {exc}), règle seule.")
        return None
    effet = "politique neutre" if model.policy.neutral else "avis : laisser, réduire ou bloquer"
    print(f"IA : modèle appris jusqu'au {model.trained_until} ({effet}).")
    return model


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
    p.add_argument("--ai-model", help="modèle d'amplitude (JSON) ; absent = règle seule")
    p.add_argument("--ai-apply", action="store_true",
                   help="laisse l'IA réduire ou bloquer une entrée ; sinon son avis est seulement noté")  # fmt: skip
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
    advisor = load_advisor(a.ai_model)
    if advisor:
        print("IA : " + ("ses avis sont appliqués." if a.ai_apply else "observation, aucun ordre n'est bloqué ni réduit."))
    if a.broker == "replay":
        if not a.data:
            print("--data est obligatoire en replay")
            return 2
        logging.getLogger().setLevel(logging.WARNING)
        candles, _ = dedupe_sorted(load_csv(a.data))
        r = run_replay(candles, cfg, a.equity, advisor=advisor, ai_applies=a.ai_apply)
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
    engine = LiveEngine(broker, cfg, journal=Journal(a.journal), advisor=advisor, ai_applies=a.ai_apply)
    print(f"Compte DÉMO connecté. Surveillance de {a.symbol}. Créer un fichier nommé KILL pour tout arrêter.")
    try:
        run_loop(engine, a.poll)
    except KeyboardInterrupt:
        print("Arrêt demandé : les stops restent en place chez le courtier.")
    return 0
