"""Interface commune des stratégies."""
from collections.abc import Sequence
from enum import Enum
from typing import Protocol


class Signal(Enum):
    BUY = 1
    HOLD = 0
    SELL = -1


class Strategy(Protocol):
    def signal(self, closes: Sequence[float]) -> Signal:
        """Renvoie le signal à partir des prix de clôture connus jusqu'ici."""
        ...
