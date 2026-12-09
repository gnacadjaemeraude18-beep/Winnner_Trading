"""Cassure (Donchian) : achète un nouveau plus haut, vend un nouveau plus bas."""
from collections.abc import Sequence

from .base import Signal


class DonchianBreakout:
    def __init__(self, period: int = 20):
        if period < 2:
            raise ValueError("period doit être >= 2")
        self.period = period

    def signal(self, closes: Sequence[float]) -> Signal:
        if len(closes) <= self.period:
            return Signal.HOLD
        window = closes[-self.period - 1 : -1]  # les `period` clôtures précédentes, sans la courante
        current = closes[-1]
        if current > max(window):
            return Signal.BUY
        if current < min(window):
            return Signal.SELL
        return Signal.HOLD
