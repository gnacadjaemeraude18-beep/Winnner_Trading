"""Avis de l'IA maison à l'ouverture d'une position : réduire la taille ou bloquer l'entrée, rien d'autre.

L'avis ne contient ni prix, ni stop, ni sens : l'IA ne peut donc pas toucher au stop-loss. Le moteur
borne le facteur à ]0 ; 1] et ignore tout avis invalide (`LiveEngine._ask_ai`) : sans avis exploitable,
c'est la règle seule qui décide.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..data import Candle


@dataclass(frozen=True)
class Advice:
    factor: float = 1.0  # part de la taille prévue par la règle, dans ]0 ; 1]
    block: bool = False
    reason: str = ""


class EntryAdvisor(Protocol):
    """`candles` : bougies terminées, la dernière est celle de la décision."""

    def advise(self, candles: Sequence[Candle]) -> Advice: ...


@dataclass(frozen=True)
class Policy:
    """Traduit un score d'amplitude en avis. Seuils à None = aucun effet."""

    reduce_above: float | None = None
    block_above: float | None = None
    factor: float = 0.5

    def __post_init__(self):
        if not 0 < self.factor <= 1:
            raise ValueError("factor doit être dans ]0, 1]")

    @property
    def neutral(self) -> bool:
        return self.reduce_above is None and self.block_above is None

    def advice(self, score: float) -> Advice:
        if math.isnan(score):
            raise ValueError("score d'amplitude indéfini")
        if self.block_above is not None and score > self.block_above:
            return Advice(block=True, reason=f"amplitude attendue très élevée (score {score:.2f})")
        if self.reduce_above is not None and score > self.reduce_above:
            return Advice(self.factor, reason=f"amplitude attendue élevée (score {score:.2f})")
        return Advice(reason=f"amplitude attendue normale (score {score:.2f})")
