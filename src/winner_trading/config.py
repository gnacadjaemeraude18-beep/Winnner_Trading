"""Chargement de la configuration par environnement (backtest, paper, live)."""
import os
from pathlib import Path

import yaml

ENVIRONMENTS = ("backtest", "paper", "live")
DEFAULT_ENV = "paper"
ENV_VAR = "WT_ENV"
LIVE_ENV_VAR = "WT_ALLOW_LIVE"
LIVE_CONFIRMATION = "JE_COMPRENDS_LE_RISQUE_REEL"


class ConfigError(ValueError):
    """Configuration invalide ou dangereuse."""


def resolve_env(env: str | None = None) -> str:
    """Environnement demandé, sinon variable WT_ENV, sinon « paper »."""
    env = env or os.environ.get(ENV_VAR) or DEFAULT_ENV
    if env not in ENVIRONMENTS:
        raise ConfigError(f"Environnement inconnu : {env!r} (attendu : {', '.join(ENVIRONMENTS)})")
    return env


def load_config(env: str | None = None, config_dir: str | Path = "config") -> dict:
    """Charge `config/config.<env>.yaml` et vérifie ses garde-fous.

    - le champ `mode` doit correspondre à l'environnement ;
    - `risk_per_trade` ne peut pas dépasser `max_risk_per_trade` ;
    - le mode live exige `live_confirmation` ET la variable d'environnement WT_ALLOW_LIVE=1.
    """
    env = resolve_env(env)
    path = Path(config_dir) / f"config.{env}.yaml"
    if not path.exists():
        raise ConfigError(f"Fichier de configuration introuvable : {path}")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    mode = cfg.get("mode", env)
    if mode != env:
        raise ConfigError(f"{path} déclare mode={mode!r} mais l'environnement demandé est {env!r}")
    cfg["mode"] = env

    risk = cfg.get("risk", {})
    if "max_risk_per_trade" in risk and risk.get("risk_per_trade", 0) > risk["max_risk_per_trade"]:
        raise ConfigError("risk_per_trade dépasse max_risk_per_trade")

    if env == "live":
        if cfg.get("live_confirmation") != LIVE_CONFIRMATION:
            raise ConfigError("Mode live : live_confirmation absente ou incorrecte dans le fichier")
        if os.environ.get(LIVE_ENV_VAR) != "1":
            raise ConfigError(f"Mode live : définir {LIVE_ENV_VAR}=1 pour confirmer")
    return cfg
