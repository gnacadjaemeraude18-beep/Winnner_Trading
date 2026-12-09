"""Retour à la moyenne : achète le survendu, vend le suracheté (RSI)."""
from collections.abc import Sequence

from ..indicators import rsi
from .base import Signal


class MeanReversionRsi:
    def __init__(self, period: int = 14, low: float = 30.0, high: float = 70.0):
        if not 0 < low < high < 100:
            raise ValueError("Il faut 0 < low < high < 100")
        self.period, self.low, self.high = period, low, high

    def signal(self, closes: Sequence[float]) -> Signal:
        value = rsi(closes, self.period)[-1] if len(closes) > self.period else None
        if value is None:
            return Signal.HOLD
        if value < self.low:
            return Signal.BUY
        if value > self.high:
            return Signal.SELL
        return Signal.HOLD
