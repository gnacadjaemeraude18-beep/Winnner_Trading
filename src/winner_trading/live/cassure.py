"""Signal « cassure de résistance » (tiré des vidéos étudiées, testé sur 23 ans d'or, non prouvé).

Une résistance est un niveau où le prix a buté au moins deux fois : des sommets proches les uns des
autres, sans aucune clôture au-dessus depuis le premier. Quand une bougie clôture au-dessus et que le prix
est au-dessus de ses moyennes de 50 et 75 bougies, on achète. Stop fixe sur la moyenne de 50 bougies.

Fonction pure : elle ne regarde que les bougies reçues, toutes terminées.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..data import Candle

COTES = 3  # un sommet dépasse (ou égale) les 3 bougies de chaque côté : il n'est connu que 3 bougies après
RECUL = 150  # ancienneté maximale d'un sommet, en bougies
TOLERANCE_ATR = 0.25  # écart maximal entre deux sommets d'un même niveau
IMPACTS_MIN = 2
MM_STOP = 50  # le filtre de tendance est la moyenne 1,5 fois plus longue : 75 bougies
OBJECTIF_R = 3.0
STOP_MIN = 0.0003  # stop à moins de 0,03 % du prix : trop serré, les frais dominent
HISTORIQUE = RECUL + COTES + 1


@dataclass(frozen=True)
class Reglages:
    """Ce que `winner_trading entrainer` a le droit de changer. Par défaut : la règle d'origine."""

    tolerance: float = TOLERANCE_ATR
    impacts: int = IMPACTS_MIN
    mm_stop: int = MM_STOP
    objectif_r: float = OBJECTIF_R
    au_dessus_mm200: bool = False

    @property
    def mm_filtre(self) -> int:
        return self.mm_stop * 3 // 2


ORIGINE = Reglages()


@dataclass(frozen=True)
class Cassure:
    stop: float
    niveau: float  # haut de la résistance franchie
    impacts: int


def detecter(candles: Sequence[Candle], atr: float, reglages: Reglages = ORIGINE) -> Cassure | None:
    """Cassure à la clôture de la dernière bougie, ou None. `atr` : ATR(14) de cette bougie."""
    r = reglages
    if len(candles) < max(HISTORIQUE, 200 if r.au_dessus_mm200 else 0):
        return None
    close, prev = candles[-1].close, candles[-2].close
    stop = sum(c.close for c in candles[-r.mm_stop:]) / r.mm_stop
    if close <= sum(c.close for c in candles[-r.mm_filtre:]) / r.mm_filtre or close - stop <= STOP_MIN * close:
        return None
    if r.au_dessus_mm200 and close <= sum(c.close for c in candles[-200:]) / 200:
        return None
    w = candles[-HISTORIQUE:]
    last = len(w) - 1
    highs = [c.high for c in w]
    sommets = [j for j in range(COTES, last - COTES + 1) if highs[j] == max(highs[j - COTES : j + COTES + 1])]
    for j in reversed(sommets):
        if not prev <= highs[j] < close:
            continue
        groupe = [k for k in sommets if abs(highs[k] - highs[j]) <= r.tolerance * atr]
        haut = max(highs[k] for k in groupe)
        jamais_franchi = all(c.close <= haut for c in w[groupe[0] : last])
        if len(groupe) >= r.impacts and close > haut and jamais_franchi:
            return Cassure(stop, haut, len(groupe))
    return None
