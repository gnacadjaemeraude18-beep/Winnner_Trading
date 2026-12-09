"""Moteur de backtest : rejoue l'historique sans regarder le futur."""
from collections.abc import Sequence
from dataclasses import dataclass

from .broker import PaperBroker
from .data import CandleSeries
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


def run_backtest_series(
    series: CandleSeries,
    strategy: Strategy,
    cash: float = 10_000.0,
    fee_rate: float = 0.001,
    risk_per_trade: float = 0.01,
    stop_loss_pct: float = 0.02,
) -> Result:
    """Backtest sur bougies datées, sans fuite du futur et sans exécution optimiste.

    - la stratégie ne reçoit que les clôtures connues à l'instant de clôture de la bougie ;
    - un signal calculé à la clôture est exécuté à l'**ouverture de la bougie suivante**
      (on ne peut pas acheter au prix de clôture qui vient de servir à décider).
    Le stop-loss et les frais réalistes (spread, commission) viendront avec l'US-7.1.
    """
    broker = PaperBroker(cash, fee_rate)
    curve: list[float] = []
    pending: Signal | None = None
    for candle in series.candles:
        price = candle.open
        if pending is Signal.BUY and broker.qty == 0:
            qty = position_size(broker.equity(price), risk_per_trade, price, price * (1 - stop_loss_pct))
            broker.buy(price, qty)
        elif pending is Signal.SELL:
            broker.sell_all(price)
        pending = strategy.signal(series.closes_visible_at(candle.close_time))
        curve.append(broker.equity(candle.close))

    peak, max_dd = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        max_dd = max(max_dd, (peak - v) / peak)
    return Result(curve, curve[-1] / cash - 1, max_dd)
