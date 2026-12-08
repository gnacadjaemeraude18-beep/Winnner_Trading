"""Croisement de moyennes mobiles simples."""
from collections.abc import Sequence

from .base import Signal


def _sma(values: Sequence[float], n: int) -> float:
    return sum(values[-n:]) / n


class SmaCross:
    """BUY quand la moyenne rapide passe au-dessus de la lente, SELL dans le sens inverse."""

    def __init__(self, fast: int = 20, slow: int = 50):
        if fast >= slow:
            raise ValueError("fast doit être inférieur à slow")
        self.fast, self.slow = fast, slow

    def signal(self, closes: Sequence[float]) -> Signal:
        if len(closes) < self.slow + 1:
            return Signal.HOLD
        prev, cur = closes[:-1], closes
        was_above = _sma(prev, self.fast) > _sma(prev, self.slow)
        is_above = _sma(cur, self.fast) > _sma(cur, self.slow)
        if is_above and not was_above:
            return Signal.BUY
        if was_above and not is_above:
            return Signal.SELL
        return Signal.HOLD
