"""`python -m winner_trading evolution` : des candidates jouent en parallèle de la règle en place, sans ordre.

Le but est d'apprendre sur des trades réellement nouveaux. Chaque candidate est figée à une date ; seuls les
trades signalés après cette date comptent. Comme les règles ne dépendent que des bougies, la commande les
rejoue à la demande depuis cette date : rien ne tourne en plus dans le moteur, et un PC éteint ne perd rien.
Elle ne passe aucun ordre et ne change aucun réglage : elle propose, le propriétaire décide.

Pour ajouter ou modifier une candidate : nouvelle entrée, avec `depuis` = le jour où elle est écrite. Ne jamais
modifier une candidate en gardant sa date, sinon elle serait notée sur des trades qu'elle a déjà vus.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .data import Candle, dedupe_sorted, load_csv
from .entrainement import Historique, Trade, ecart_par_blocs
from .live.cassure import Reglages
from .winrate import winrate

ECHAUFFEMENT = timedelta(days=60)  # bougies d'avant le départ, pour les moyennes : aucun trade compté
BOUGIES_MIN = 250
TRADES_MIN = 100  # pour proposer une candidate
REFERENCE_MIN = 30  # trades de la règle en place, pour que la comparaison ait un sens
RISQUE_ERREUR = 0.10  # partagé entre les candidates : plus on en essaie, plus la preuve demandée est forte


@dataclass(frozen=True)
class Candidate:
    nom: str
    description: str
    depuis: date
    jouer: Callable[[Historique], list[Trade]]


def _cassure(**kw) -> Callable[[Historique], list[Trade]]:
    return lambda hist: hist.jouer(Reglages(**kw))


DEPART = date(2027, 1, 2)
EN_PLACE = Candidate("cassure", "la règle actuelle", DEPART, _cassure())
CANDIDATES = (
    Candidate("cassure-entrainee", "réglages appris sur 2003-2026 : 3 impacts, objectif 6 R, stop moyenne 100", DEPART,
              _cassure(tolerance=0.5, impacts=3, mm_stop=100, objectif_r=6.0)),
    Candidate("cassure-prudente", "seulement au-dessus de la moyenne 200", DEPART, _cassure(au_dessus_mm200=True)),
    Candidate("cassure-large", "résistances moins précises : tolérance 0,5 ATR", DEPART, _cassure(tolerance=0.5)),
    Candidate("tendance", "l'autre règle du moteur, environ 3 fois plus de trades", DEPART, Historique.jouer_tendance),
)  # fmt: skip


@dataclass(frozen=True)
class Bilan:
    candidate: Candidate
    resultats: list[float]
    ecart: tuple[float, float, float] | None  # contre la règle en place ; None : trop peu de trades
    proposee: bool


def _trades(c: Candidate, hist: Historique, depuis: date) -> list[Trade]:
    return [t for t in c.jouer(hist) if hist.candles[t.signal].time.date() >= depuis]


def _par_mois(trades: Sequence[Trade], hist: Historique) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for t in trades:
        out[f"{hist.candles[t.signal].time:%Y-%m}"].append(t.r)
    return out


def comparer(hist: Historique, depuis: date | None = None) -> list[Bilan]:
    """La règle en place d'abord, puis les candidates de la meilleure note prudente à la moins bonne."""
    bilans = []
    for c in CANDIDATES:
        debut = depuis or max(c.depuis, EN_PLACE.depuis)
        siens, reference = _trades(c, hist, debut), _trades(EN_PLACE, hist, debut)
        rs, ref = [t.r for t in siens], [t.r for t in reference]
        ecart, proposee = None, False
        if len(rs) >= TRADES_MIN and len(ref) >= REFERENCE_MIN:
            a, b = _par_mois(siens, hist), _par_mois(reference, hist)
            mois = set(a) | set(b)
            ecart = ecart_par_blocs({m: a.get(m, []) for m in mois}, {m: b.get(m, []) for m in mois},
                                    1 - RISQUE_ERREUR / len(CANDIDATES))  # fmt: skip
            proposee = ecart[1] > 0 and winrate(rs).prudent > 0.5 and sum(rs) >= sum(ref)
        bilans.append(Bilan(c, rs, ecart, proposee))
    bilans.sort(key=lambda b: -winrate(b.resultats).prudent)
    return [Bilan(EN_PLACE, [t.r for t in _trades(EN_PLACE, hist, depuis or EN_PLACE.depuis)], None, False), *bilans]


def texte(hist: Historique, depuis: date | None = None) -> str:
    bilans = comparer(hist, depuis)
    lignes = [f"=== Évolution, trades signalés depuis le {depuis or DEPART:%d/%m/%Y} (sans ordre) ===", ""]
    if depuis:
        lignes += ["Attention : date choisie à la main. Des trades déjà vus ne prouvent rien.", ""]
    lignes.append(f"{'':<20}{'trades':>7}{'winrate pondéré':>17}{'note prudente':>15}{'total (R)':>11}")
    for b in bilans:
        w = winrate(b.resultats)
        nom = b.candidate.nom + (" *" if b.candidate is EN_PLACE else "")
        notes = f"{w.pondere:>17.1%}{w.prudent:>15.1%}" if w.trades else f"{'-':>17}{'-':>15}"
        lignes.append(f"{nom:<20}{w.trades:>7}{notes}{sum(b.resultats):>+11.1f}")
    lignes += ["* règle en place", ""]
    lignes += [f"  {c.nom} : {c.description}" for c in CANDIDATES]
    lignes.append("")
    proposees = [b for b in bilans if b.proposee]
    if proposees:
        b = proposees[0]
        lignes += [(f"PROPOSITION : {b.candidate.nom} fait nettement mieux que la règle en place "
                    f"({100 * b.ecart[0]:+.1f} points, au moins {100 * b.ecart[1]:+.1f})."),
                   "À toi de décider : rien n'a été changé."]  # fmt: skip
    elif all(b.ecart is None for b in bilans):
        lignes.append(f"Trop tôt : il faut {TRADES_MIN} trades pour une candidate et {REFERENCE_MIN} pour la règle en place.")
    else:
        lignes.append("Aucune candidate ne fait nettement mieux : garder la règle en place.")
    return "\n".join(lignes)


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading evolution", description="Classe les candidates sur les trades nouveaux.")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--broker", choices=("mt5",), help="lire les bougies dans MT5 (aucun ordre)")
    source.add_argument("--data", help="ou les lire dans un fichier H1")
    p.add_argument("--symbol", default="XAUUSD")
    p.add_argument("--depuis", type=date.fromisoformat, help="autre date de départ, AAAA-MM-JJ (pour essayer)")
    a = p.parse_args(argv)
    debut = datetime.combine(a.depuis or DEPART, datetime.min.time(), timezone.utc)
    if a.data:
        if not Path(a.data).is_file():
            print(f"Historique introuvable : {a.data}")
            return 2
        candles, _ = dedupe_sorted(load_csv(a.data))
    else:
        from .live.mt5 import Mt5Broker, Mt5Error

        heures = (datetime.now(timezone.utc) - debut + ECHAUFFEMENT).total_seconds() / 3600
        try:
            candles = Mt5Broker(a.symbol).candles(a.symbol, max(int(heures) + 24, BOUGIES_MIN))
        except Mt5Error as exc:
            print(f"Impossible de lire MT5 : {exc}")
            return 1
    candles = [c for c in candles if c.time >= debut - ECHAUFFEMENT]
    if sum(c.time < debut for c in candles) < BOUGIES_MIN:
        print(f"Il manque des bougies avant le {debut:%d/%m/%Y} : il en faut au moins {BOUGIES_MIN} pour calculer les moyennes.")
        return 2
    derniere: Candle = candles[-1]
    print(texte(Historique(candles), a.depuis))
    print(f"\nDernière bougie lue : {derniere.time:%d/%m/%Y %H:%M}")
    return 0
