"""Chargement de la configuration YAML."""
from pathlib import Path

import yaml


def load_config(path: str | Path = "config/config.yaml") -> dict:
    """Charge le fichier de configuration et refuse tout mode autre que « paper »."""
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if cfg.get("mode", "paper") != "paper":
        raise ValueError("Seul le mode 'paper' est supporté.")
    return cfg
