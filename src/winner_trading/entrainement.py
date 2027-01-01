"""Entraînement de la cassure : choisir ses réglages sur le passé, les juger sur des années jamais vues.

`python -m winner_trading entrainer --data XAUUSD_H1.csv` : affiche un verdict, ne change aucun réglage du moteur.

Pour chaque année jouée, on garde le réglage qui a le meilleur winrate pondéré prudent (`winrate.py`) sur les
années d'avant, puis on joue l'année avec. Seules ces années jouées à l'aveugle comptent dans le résultat.
"""

from __future__ import annotations

import argparse
import random
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from .data import Candle, dedupe_sorted, load_csv
from .indicators import atr, sma
from .live.cassure import COTES, HISTORIQUE, RECUL, STOP_MIN, Reglages
from .live.engine import EngineConfig
from .winrate import winrate

GRILLE = [Reglages(*x) for x in product((0.15, 0.25, 0.5), (2, 3), (50, 75, 100), (1.0, 1.5, 2.0, 3.0, 4.0, 6.0), (False, True))]
TRADES_MIN = 100  # en dessous, un réglage n'est pas éligible
# taux d'intérêt moyen du dollar par année : base des frais de nuit
TAUX = {2003: 1.1, 2004: 1.35, 2005: 3.2, 2006: 5.0, 2007: 5.0, 2008: 1.9, 2009: 0.2, 2010: 0.2, 2011: 0.1, 2012: 0.15,
        2013: 0.1, 2014: 0.1, 2015: 0.15, 2016: 0.4, 2017: 1.0, 2018: 1.8, 2019: 2.2, 2020: 0.4, 2021: 0.1, 2022: 1.7,
        2023: 5.0, 2024: 5.1, 2025: 4.2, 2026: 3.7}  # fmt: skip
TAUX_DEFAUT = 4.0
MARGE_COURTIER = 2.5  # ajoutée au taux, en % par an


@dataclass(frozen=True)
class Frais:
    """Spread et glissement : le plus grand entre un minimum en dollars et une part du prix."""

    spread: float = 0.30
    spread_part: float = 1.6e-4
    glissement: float = 0.05
    glissement_part: float = 0.5e-4
    nuit: bool = True


@dataclass(frozen=True)
class Trade:
    signal: int  # rang de la bougie du signal
    sortie: int
    annee: int  # année de l'entrée
    r: float


class Historique:
    """Bougies et indicateurs calculés une seule fois pour tous les réglages."""

    def __init__(self, candles: Sequence[Candle], frais: Frais | None = None):
        self.candles, self.frais = candles, frais or Frais()
        self.o, self.h = [c.open for c in candles], [c.high for c in candles]
        self.b, self.c = [c.low for c in candles], [c.close for c in candles]
        self.atr = atr(self.h, self.b, self.c, 14)
        self.mm = {n: sma(self.c, n) for n in {200} | {x for g in GRILLE for x in (g.mm_stop, g.mm_filtre)}}
        h = self.h
        self.sommets = [j for j in range(COTES, len(h) - COTES) if h[j] == max(h[j - COTES : j + COTES + 1])]
        self._candidats = self._franchissements()

    def _franchissements(self) -> list[tuple[int, int, int]]:
        """Bougies qui clôturent au-dessus d'au moins un sommet récent : (bougie, premier sommet, dernier + 1)."""
        out = []
        for i in range(HISTORIQUE - 1, len(self.c)):
            if self.c[i] > self.c[i - 1]:
                a, b = bisect_left(self.sommets, i - RECUL), bisect_left(self.sommets, i - COTES + 1)
                if any(self.c[i - 1] <= self.h[j] < self.c[i] for j in self.sommets[a:b]):
                    out.append((i, a, b))
        return out

    def signaux(self, g: Reglages) -> list[int]:
        """Mêmes signaux que `live.cassure.detecter`, appliqué à chaque bougie (vérifié par un test)."""
        h, c, out = self.h, self.c, []
        stop, filtre, mm200 = self.mm[g.mm_stop], self.mm[g.mm_filtre], self.mm[200]
        for i, a, b in self._candidats:
            if c[i] <= filtre[i] or c[i] - stop[i] <= STOP_MIN * c[i]:
                continue
            if g.au_dessus_mm200 and (mm200[i] is None or c[i] <= mm200[i]):
                continue
            ecart = g.tolerance * self.atr[i]
            sommets = self.sommets[a:b]
            for j in reversed(sommets):
                if not c[i - 1] <= h[j] < c[i]:
                    continue
                groupe = [k for k in sommets if abs(h[k] - h[j]) <= ecart]
                if len(groupe) < g.impacts:
                    continue
                haut = max(h[k] for k in groupe)
                if c[i] > haut and max(c[groupe[0] : i]) <= haut:
                    out.append(i)
                    break
        return out

    def jouer(self, g: Reglages, signaux: list[int] | None = None) -> list[Trade]:
        """Une position à la fois, entrée à l'ouverture suivante, stop compté avant l'objectif."""
        o, h, b, c, f = self.o, self.h, self.b, self.c, self.frais
        out, libre, n = [], 0, len(c)
        for i in self.signaux(g) if signaux is None else signaux:
            if i < libre or i + 1 >= n:
                continue
            stop = round(self.mm[g.mm_stop][i], 2)
            objectif = round(c[i] + g.objectif_r * (c[i] - stop), 2)
            gliss = max(f.glissement, f.glissement_part * o[i + 1])
            entree = o[i + 1] + max(f.spread, f.spread_part * o[i + 1]) + gliss
            if stop >= entree:
                continue
            j = i + 1
            while j < n and b[j] > stop and h[j] < objectif:
                j += 1
            if j == n:
                break  # encore ouvert à la fin de l'historique
            prix = min(stop, o[j]) - gliss if b[j] <= stop else objectif
            r = (prix - entree - self._nuit(entree, i + 1, j)) / (entree - stop)
            out.append(Trade(i, j, self.candles[i + 1].time.year, r))
            libre = j
        return out

    def jouer_tendance(self) -> list[Trade]:
        """Règle « tendance » du moteur avec ses réglages par défaut (vérifiée contre le replay par un test)."""
        cfg, f = EngineConfig(), self.frais
        o, h, b, c, a, mm, n = self.o, self.h, self.b, self.c, self.atr, self.mm[cfg.sma_period], len(self.c)
        out, i, libre = [], cfg.history_needed - 1, 0
        while i < n - 1:
            if i < libre or c[i] <= mm[i]:
                i += 1
                continue
            stop = depart = round(c[i] - cfg.stop_atr * a[i], 2)
            j = i + 1
            gliss = max(f.glissement, f.glissement_part * o[j])
            entree = plus_haut = o[j] + max(f.spread, f.spread_part * o[j]) + gliss
            if stop >= entree:
                i += 1
                continue
            prix = None
            while j < n:
                if b[j] <= stop:
                    prix, suite = min(stop, o[j]) - gliss, j
                    break
                plus_haut = max(plus_haut, h[j])
                if c[j] <= mm[j]:
                    if j + 1 < n:
                        prix, suite, libre = o[j + 1] - gliss, j + 1, j + cfg.reentry_bars
                    j += 1
                    break
                suiveur = round(plus_haut - cfg.trail_atr * a[j], 2)
                if stop < suiveur < c[j]:
                    stop = suiveur
                j += 1
            if prix is None:
                break  # encore ouvert à la fin de l'historique
            nuit = self._nuit(entree, i + 1, j)
            out.append(Trade(i, j, self.candles[i + 1].time.year, (prix - entree - nuit) / (entree - depart)))
            i = suite
        return out

    def _nuit(self, entree: float, debut: int, fin: int) -> float:
        """Frais de nuit par once entre deux bougies."""
        if not self.frais.nuit:
            return 0.0
        d, e = self.candles[debut].time, self.candles[fin].time
        return entree * (TAUX.get(d.year, TAUX_DEFAUT) + MARGE_COURTIER) / 100 * (e.date() - d.date()).days / 365


def entrainer(par_reglage: dict[Reglages, list[Trade]], avant: int, limite: int | None = None) -> Reglages | None:
    """Meilleur réglage sur les trades entrés avant l'année `avant` et déjà fermés à cette date."""
    meilleur, note = None, -1.0
    for g, trades in par_reglage.items():
        rs = [t.r for t in trades if t.annee < avant and (limite is None or t.sortie < limite)]
        if len(rs) >= TRADES_MIN and (x := winrate(rs).prudent) > note:
            meilleur, note = g, x
    return meilleur


def jouer_a_l_aveugle(hist: Historique, par_reglage: dict[Reglages, list[Trade]], premiere: int) -> dict[int, tuple[Reglages, list[Trade]]]:
    """Année -> (réglage choisi sur le passé, trades de l'année avec ce réglage)."""
    debuts: dict[int, int] = {}
    for i, c in enumerate(hist.candles):
        debuts.setdefault(c.time.year, i)
    out = {}
    for annee in sorted(a for a in debuts if a >= premiere):
        g = entrainer(par_reglage, annee, debuts[annee])
        if g is not None:
            out[annee] = (g, [t for t in par_reglage[g] if t.annee == annee])
    return out


def ecart_par_blocs(a: dict, b: dict, niveau: float = 0.90, tirages: int = 4000) -> tuple[float, float, float]:
    """Écart de winrate pondéré a - b et son intervalle. Blocs (années, mois) tirés au sort avec remise, mêmes clés."""
    blocs, rng = sorted(a), random.Random(1)
    sommes = [[sum(r for r in d[k] if r > 0) for d in (a, b)] + [sum(abs(r) for r in d[k]) for d in (a, b)] for k in blocs]

    def ecart(choix) -> float:
        ga, gb, ta, tb = map(sum, zip(*choix, strict=True))
        return (ga / ta if ta else 0.0) - (gb / tb if tb else 0.0)

    xs = sorted(ecart(rng.choices(sommes, k=len(sommes))) for _ in range(tirages))
    bord = (1 - niveau) / 2
    return ecart(sommes), xs[int(bord * tirages)], xs[min(int((1 - bord) * tirages), tirages - 1)]


def par_annee(trades: Sequence[Trade]) -> dict[int, list[float]]:
    out: dict[int, list[float]] = defaultdict(list)
    for t in trades:
        out[t.annee].append(t.r)
    return out


def texte_reglage(g: Reglages) -> str:
    return (f"objectif {g.objectif_r:g} R, {g.impacts} impacts, tolérance {g.tolerance:g} ATR, stop moyenne {g.mm_stop}"
            + (", au-dessus de la moyenne 200" if g.au_dessus_mm200 else "")).replace(".", ",")  # fmt: skip


def rapport(hist: Historique, premiere: int) -> str:
    par_reglage = {g: hist.jouer(g) for g in GRILLE}
    choix = jouer_a_l_aveugle(hist, par_reglage, premiere)
    if len(choix) < 5:
        return f"Historique trop court : {len(choix)} années jouées à l'aveugle, il en faut au moins 5."
    origine = par_annee(par_reglage[Reglages()])
    a = {y: [t.r for t in trades] for y, (_, trades) in choix.items()}
    b = {y: origine.get(y, []) for y in choix}
    lignes = [f"=== {len(GRILLE)} réglages, années jouées à l'aveugle : {min(a)} à {max(a)} ===", "",
              "Année   entraîné            d'origine           réglage choisi sur les années d'avant"]  # fmt: skip
    for y, (g, _) in choix.items():
        lignes.append(f"{y}  {len(a[y]):>3} trades {sum(a[y]):>+6.1f} R   {len(b[y]):>3} trades {sum(b[y]):>+6.1f} R   {texte_reglage(g)}")
    lignes.append("")
    totaux = {}
    for nom, d in (("Entraîné", a), ("D'origine", b)):
        rs = [r for v in d.values() for r in v]
        w, totaux[nom] = winrate(rs), sum(rs)
        lignes.append(f"{nom:<10} winrate pondéré {w.pondere:.1%} (note prudente {w.prudent:.1%}), "
                      f"winrate simple {w.gagnants / max(w.trades, 1):.1%}, {w.trades} trades, {totaux[nom]:+.1f} R")  # fmt: skip
    ecart, bas, haut = ecart_par_blocs(a, b)
    lignes.append(f"Écart de winrate pondéré : {100 * ecart:+.1f} points, entre {100 * bas:+.1f} et {100 * haut:+.1f} (9 chances sur 10)")
    if bas > 0 and totaux["Entraîné"] >= totaux["D'origine"]:
        g = entrainer(par_reglage, max(a) + 1)
        lignes += ["", f"RETENU : mieux à l'aveugle. À essayer en démo : {texte_reglage(g)}"]
    else:
        lignes += ["", "NON RETENU : l'entraînement ne fait pas nettement mieux que la règle d'origine. Garder la règle."]
    return "\n".join(lignes)


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading entrainer", description="Entraîne la cassure sur le winrate pondéré.")
    p.add_argument("--data", required=True, help="historique H1 (CSV ou export MT5)")
    p.add_argument("--premiere-annee", type=int, default=2009, help="première année jouée à l'aveugle")
    a = p.parse_args(argv)
    if not Path(a.data).is_file():
        print(f"Historique introuvable : {a.data}")
        return 2
    candles, _ = dedupe_sorted(load_csv(a.data))
    if len(candles) < HISTORIQUE:
        print("Historique trop court.")
        return 2
    print(rapport(Historique(candles), a.premiere_annee))
    return 0
