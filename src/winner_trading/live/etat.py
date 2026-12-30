"""Lien entre le moteur et le tableau de bord local, par fichiers (dossier `journal/`).

- `etat.json` : écrit par le moteur (compte, positions, trades, réglages en cours). Le tableau de bord le lit.
- `reglages.json` : écrit par le tableau de bord (risque par trade, nouvelles positions autorisées).
  Le moteur le relit et le revérifie : le plafond de risque reste de son côté.

Aucune erreur ici ne doit arrêter le moteur.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from .engine import LiveEngine

log = logging.getLogger("winner_trading.live")
RISQUE_MIN = 0.0025
HISTORIQUE_S = 30  # relecture de l'historique des trades au plus toutes les 30 s


def ecrire_json(path: Path, data: dict) -> None:
    """Écriture atomique. Sous Windows, le remplacement échoue si le fichier est lu au même instant : on insiste."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def lire_json(path: Path) -> dict | None:
    """Contenu du fichier, ou None s'il est absent, illisible ou abîmé."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def risque_valide(value, cap: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and RISQUE_MIN - 1e-9 <= value <= cap + 1e-9)  # fmt: skip


class Liaison:
    """Appelée souvent par la boucle du moteur : applique les réglages puis publie l'état."""

    def __init__(self, engine: LiveEngine, dossier: str | Path, clock: Callable[[], float] = time.monotonic):
        self.engine, self.clock = engine, clock
        self.etat_path = Path(dossier) / "etat.json"
        self.reglages_path = Path(dossier) / "reglages.json"
        self.debut = datetime.now(timezone.utc)
        self._lu: dict | None = None
        self._trades: list[dict] = []
        self._trades_at: float | None = None
        self._tickets: set[int] = set()

    # --- réglages venant du tableau de bord -------------------------------------------------------
    def appliquer(self) -> None:
        r = lire_json(self.reglages_path)
        if r is None or r == self._lu:
            return
        self._lu = r
        e = self.engine
        if "risque" in r:
            if not risque_valide(r["risque"], e.cfg.risk_cap):
                e.journal.write("reglage_refuse", reglage="risque", valeur=r["risque"], plafond=e.cfg.risk_cap)
            elif r["risque"] != e.cfg.risk_per_trade:
                nouveau = min(float(r["risque"]), e.cfg.risk_cap)
                e.journal.write("reglage_risque", ancien=e.cfg.risk_per_trade, nouveau=nouveau)
                e.cfg = replace(e.cfg, risk_per_trade=nouveau)
        actif = r.get("nouvelles_positions")
        if isinstance(actif, bool) and actif != e.running:
            e.running = actif
            e.journal.write("reprise" if actif else "pause")

    # --- état publié ------------------------------------------------------------------------------
    def tick(self) -> None:
        try:
            self.appliquer()
            self.publier()
        except Exception as exc:  # noqa: BLE001 - l'affichage ne doit jamais arrêter le moteur
            log.warning("tableau de bord non mis à jour : %s: %s", type(exc).__name__, exc)

    def arret(self, raison: str) -> None:
        """Dernier état, avec la raison de l'arrêt."""
        try:
            self.publier(arret=raison)
        except Exception as exc:  # noqa: BLE001
            log.warning("arrêt non publié : %s: %s", type(exc).__name__, exc)

    def publier(self, arret: str | None = None) -> None:
        e = self.engine
        etat = {
            "maj": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "debut": self.debut.isoformat(timespec="seconds"),
            "arret": arret,
            "symbole": e.cfg.symbol,
            "nouvelles_positions": e.running,
            "limite_atteinte": e.risk.halted,
            "risque": e.cfg.risk_per_trade,
            "risque_plafond": e.cfg.risk_cap,
            "fichier_kill": str(e.kill_file.absolute()) if e.kill_file else None,
            "journal": str(e.journal.path.absolute()) if e.journal.path else None,
            "ia": getattr(e, "advisor", None) is not None,
            "compte": None, "positions": [], "erreur": None,
        }  # fmt: skip
        try:
            etat.update(e.broker.etat())
            tickets = {p["ticket"] for p in etat["positions"]}
            now = self.clock()
            if self._trades_at is None or tickets != self._tickets or now - self._trades_at >= HISTORIQUE_S:
                self._trades = e.broker.trades_fermes()
                self._trades_at, self._tickets = now, tickets
        except Exception as exc:  # noqa: BLE001 - MT5 fermé ou déconnecté : on le montre au lieu de se taire
            etat["erreur"] = str(exc) or type(exc).__name__
        etat["trades"] = self._trades
        ecrire_json(self.etat_path, etat)
