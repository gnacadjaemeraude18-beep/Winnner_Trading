"""Winrate pondéré : la part de l'argent qui a été gagnée, et la confiance qu'on peut lui accorder.

P = gains / (gains + pertes), chaque trade comptant pour ce qu'il a rapporté ou coûté. 50 % = équilibre :
au-dessus on gagne de l'argent, en dessous on en perd, quel que soit le winrate classique.
La note prudente retire une marge d'erreur qui fond avec le nombre de trades : 3 trades gagnants sur 3 ne
battent pas 300 trades un peu gagnants.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

Z = 1.28  # marge retirée, en erreurs types : environ 9 chances sur 10 que le vrai chiffre soit au-dessus


@dataclass(frozen=True)
class Winrate:
    trades: int
    gagnants: int
    gains: float
    pertes: float  # positif
    pondere: float
    prudent: float


def winrate(resultats: Sequence[float]) -> Winrate:
    """`resultats` : un nombre par trade, en R ou en argent."""
    n = len(resultats)
    gains = sum(r for r in resultats if r > 0)
    pertes = -sum(r for r in resultats if r < 0)
    total = gains + pertes
    if total <= 0:
        return Winrate(n, 0, 0.0, 0.0, 0.0, 0.0)
    p = gains / total
    # deux pseudo-trades de taille moyenne, un gagnant et un perdant : sans eux, 3 gains sur 3 auraient une marge nulle
    taille = total / n
    q = (gains + taille) / (total + 2 * taille)
    carres = sum((max(r, 0.0) - q * abs(r)) ** 2 for r in resultats) + taille**2 * ((1 - q) ** 2 + q**2)
    erreur = carres**0.5 / (total + 2 * taille)
    return Winrate(n, sum(r > 0 for r in resultats), gains, pertes, p, max(0.0, q - Z * erreur))
