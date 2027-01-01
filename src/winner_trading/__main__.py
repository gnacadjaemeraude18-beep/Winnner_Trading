"""Point d'entrée : `python -m winner_trading`.

Démarre en vérifiant l'environnement et la configuration, puis le dit dans les logs.
Aucun ordre n'est envoyé ici (le moteur de trading viendra plus tard).
"""
import logging
import sys

from . import __version__
from .config import ConfigError, load_config, resolve_env
from .logs import decision_context, log_event, setup_logging


def main(argv: list[str] | None = None) -> int:
    if argv and argv[0] == "live":
        from .live.cli_live import run as run_live

        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run_live(argv[1:])
    if argv and argv[0] == "train":
        from .ml.cli_train import run as run_train

        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run_train(argv[1:])
    if argv and argv[0] == "bilan":
        from .bilan import run as run_bilan

        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run_bilan(argv[1:])
    if argv and argv[0] == "entrainer":
        from .entrainement import run as run_entrainer

        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run_entrainer(argv[1:])
    if argv and argv[0] == "evolution":
        from .evolution import run as run_evolution

        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run_evolution(argv[1:])
    setup_logging()
    logger = logging.getLogger("winner_trading")
    try:
        env = resolve_env()
        log_event(logger, "demarrage", version=__version__, environnement=env)
        with decision_context():
            cfg = load_config(env)
            log_event(logger, "configuration_chargee", mode=cfg["mode"], symbole=cfg.get("symbol"))
    except ConfigError as exc:
        log_event(logger, "configuration_invalide", level=logging.ERROR, erreur=str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
