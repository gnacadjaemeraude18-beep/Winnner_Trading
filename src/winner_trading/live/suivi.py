"""Carnet des trades : une ligne à l'ouverture, une ligne à la fermeture, même quand c'est le courtier qui ferme.

Le stop et l'objectif sont exécutés par le courtier, pas par le moteur : sans ce suivi, ces sorties ne
laissent aucune trace dans le journal et les pertes ne peuvent pas être étudiées (`winner_trading bilan`).
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime
from typing import TYPE_CHECKING

from ..data import Candle
from .protocol import Broker, Closure, OrderRequest, OrderResult, Position

if TYPE_CHECKING:
    from .engine import Journal

log = logging.getLogger("winner_trading.live")
BOUGIES_MAX = 5000
ABANDON = 5  # bougies sans nouvelle d'un ordre qui n'a jamais reçu de numéro de position


def lire_evenements(path, noms: tuple[str, ...]) -> list[dict]:
    """Lignes du journal portant ces noms. Une ligne abîmée (coupure de courant) est ignorée."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("evenement") in noms:
                out.append(rec)
    return out


class SuiviTrades:
    def __init__(self, broker: Broker, journal: Journal, symbol: str):
        self.broker, self.journal, self.symbol = broker, journal, symbol
        self.ouverts: dict[str, dict] = {}
        self._motifs: dict[int, str] = {}

    def reprendre(self) -> int:
        """Après un redémarrage : retrouve dans le journal les trades ouverts dont la fermeture n'est pas notée."""
        if not self.journal.path or not self.journal.path.exists():
            return 0
        for rec in lire_evenements(self.journal.path, ("trade_ouvert", "trade_ferme")):
            if rec.get("symbole") != self.symbol:
                continue
            if rec["evenement"] == "trade_ferme":
                self.ouverts.pop(rec["id"], None)
            else:
                self.ouverts[rec["id"]] = {k: v for k, v in rec.items() if k not in ("t", "evenement")}
        return len(self.ouverts)

    def ouvrir(self, req: OrderRequest, res: OrderResult, strategie: str, bar: Candle, contexte: dict) -> None:
        rec = {
            "id": req.client_id, "strategie": strategie, "symbole": req.symbol, "ticket": res.ticket,
            "bougie": bar.time.isoformat(), "lots": req.lots, "prix_signal": bar.close, "entree": res.price or None,
            "stop": req.stop, "objectif": req.take_profit, "contexte": contexte,
        }  # fmt: skip
        self.ouverts[req.client_id] = rec
        self.journal.write("trade_ouvert", **rec)

    def motif(self, ticket: int, raison: str) -> None:
        """Pourquoi le moteur a demandé cette fermeture."""
        self._motifs[ticket] = raison

    def actualiser(self, positions: list[Position], bar: Candle) -> None:
        """À chaque bougie : met à jour les trades ouverts et note ceux qui ont disparu. N'arrête jamais le moteur."""
        for cid, rec in list(self.ouverts.items()):
            try:
                pos = next((p for p in positions if p.ticket == rec["ticket"] or p.client_id == cid[:31]), None)
                if pos is not None:
                    rec["ticket"], rec["entree"] = pos.ticket, pos.entry
                    continue
                fin = self.broker.closure(rec["ticket"], cid)
                if fin is not None:
                    self._fermer(rec, fin, bar)
                elif rec["ticket"] is None:
                    rec["_attente"] = rec.get("_attente", 0) + 1
                    if rec["_attente"] >= ABANDON:
                        self.ouverts.pop(cid)
                # sinon : lecture en échec ou historique en retard, nouvel essai à la prochaine bougie
            except Exception as exc:  # noqa: BLE001 - le carnet ne doit jamais empêcher de gérer une position
                log.warning("suivi du trade %s impossible : %s: %s", cid, type(exc).__name__, exc)

    def _fermer(self, rec: dict, fin: Closure, bar: Candle) -> None:
        debut = datetime.fromisoformat(rec["bougie"])
        risque = fin.entry - rec["stop"]
        if risque <= 0:  # exécuté sous le stop prévu : pas de résultat en R qui ait un sens
            risque = math.nan
        heures = int((bar.time - debut).total_seconds() // 3600) + 2
        # bougies entièrement comprises dans le trade : dans la dernière, on ignore ce qui a suivi la sortie
        vecues = [c for c in self.broker.candles(self.symbol, min(max(heures, 2), BOUGIES_MAX))
                  if c.time > debut and c.close_time <= fin.time]  # fmt: skip
        haut = max([c.high for c in vecues] + [fin.entry, fin.price])
        bas = min([c.low for c in vecues] + [fin.entry, fin.price])

        def en_r(prix: float) -> float | None:
            r = (prix - fin.entry) / risque
            return round(r, 3) if math.isfinite(r) else None

        self.journal.write(
            "trade_ferme",
            **{k: v for k, v in rec.items() if not k.startswith("_")} | {
                "entree": round(fin.entry, 2), "sortie": round(fin.price, 2), "ferme": fin.time.isoformat(),
                "cause": fin.cause, "motif": self._motifs.pop(rec["ticket"], ""), "pnl": round(fin.pnl, 2),
                "resultat_r": en_r(fin.price), "gain_max_r": en_r(haut), "perte_max_r": en_r(bas),
                "ecart_entree": round(fin.entry - rec["prix_signal"], 2), "bougies": len(vecues),
            },
        )  # fmt: skip
        del self.ouverts[rec["id"]]
