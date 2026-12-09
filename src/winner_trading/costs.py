"""Instrument et coûts de trading (US-7.1, US-13.12).

Les prix des bougies sont des prix **bid** (comme les exports MT5). On achète à l'ask
(bid + spread) et on vend au bid. Valeurs par défaut = ordres de grandeur pour XAUUSD,
à remplacer par les conditions réelles du broker.
"""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    name: str = "XAUUSD"
    contract_size: float = 100.0  # onces par lot
    min_lot: float = 0.01
    lot_step: float = 0.01

    def round_lots(self, lots: float) -> float:
        """Arrondi vers le bas au pas de lot : on ne dépasse jamais le risque voulu."""
        steps = math.floor(lots / self.lot_step + 1e-9)
        return round(steps * self.lot_step, 8)


@dataclass(frozen=True)
class CostModel:
    spread: float = 0.30  # en prix (USD par once)
    commission_per_lot: float = 0.0  # USD par lot et par côté
    slippage: float = 0.05  # en prix, toujours défavorable (ordres au marché et stops)


ZERO_COSTS = CostModel(spread=0.0, commission_per_lot=0.0, slippage=0.0)


def instrument_from_dict(d: dict | None) -> Instrument:
    return Instrument(**(d or {}))


def costs_from_dict(d: dict | None) -> CostModel:
    return CostModel(**(d or {}))
