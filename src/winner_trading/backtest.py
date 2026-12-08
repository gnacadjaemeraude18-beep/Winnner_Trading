"""Moteur de backtest : rejoue l'historique sans regarder le futur."""
from collections.abc import Sequence
from dataclasses import dataclass

from .broker import PaperBroker
from .risk import position_size
from .strategies import Signal, Strategy


@dataclass
class Result:
    equity_curve: list[float]
    total_return: float
    max_drawdown: float


def run_backtest(
    closes: Sequence[float],
    strategy: Strategy,
    cash: float = 10_000.0,
    fee_rate: float = 0.001,
    risk_per_trade: float = 0.01,
    stop_loss_pct: float = 0.02,
) -> Result:
    broker = PaperBroker(cash, fee_rate)
    curve: list[float] = []
    for i, price in enumerate(closes):
        sig = strategy.signal(closes[: i + 1])  # uniquement le passé et le présent
        if sig is Signal.BUY and broker.qty == 0:
            qty = position_size(broker.equity(price), risk_per_trade, price, price * (1 - stop_loss_pct))
            broker.buy(price, qty)
        elif sig is Signal.SELL:
            broker.sell_all(price)
        curve.append(broker.equity(price))

    peak, max_dd = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        max_dd = max(max_dd, (peak - v) / peak)
    return Result(curve, curve[-1] / cash - 1, max_dd)
