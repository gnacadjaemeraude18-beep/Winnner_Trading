"""Backtest réaliste : frais, spread, slippage, stop-loss, lots, moteur de risque.

Principes :
- aucune lecture du futur : la stratégie ne voit que les clôtures connues (US-1.4) ;
- un signal décidé à la clôture est exécuté à l'**ouverture de la bougie suivante** ;
- on achète à l'ask (bid + spread + slippage), on vend au bid (- slippage) ;
- le stop-loss est surveillé dans la bougie ; un gap au-delà du stop est exécuté à l'ouverture
  (la perte dépasse alors le risque prévu) ; si stop et take-profit sont touchés dans la même
  bougie, on suppose le stop (hypothèse prudente) ;
- la taille de lot vient du % de risque, arrondie vers le bas au pas du broker ; si même le lot
  minimum dépasse le risque autorisé, le trade est refusé ;
- chaque entrée passe par le moteur de risque, qui peut la refuser ;
- long seulement pour l'instant (un signal SELL ferme la position) ; position fermée en fin de test.
"""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from .costs import ZERO_COSTS, CostModel, Instrument
from .data import CandleSeries
from .risk import AccountState, Order, RiskEngine, RiskLimits
from .strategies import Signal, Strategy


@dataclass(frozen=True)
class Trade:
    entry_time: datetime
    exit_time: datetime
    entry_price: float  # ask payé
    exit_price: float  # bid reçu
    lots: float
    pnl: float  # net de tous les frais
    costs: float  # spread + slippage + commissions, en devise du compte
    reason: str  # "signal", "stop", "take_profit", "fin_de_test"


@dataclass
class BacktestResult:
    initial_cash: float
    times: list[datetime]
    equity_curve: list[float]
    trades: list[Trade]
    in_market: list[bool]
    skipped: Counter = field(default_factory=Counter)  # entrées non prises : lot_minimum, veto_risque
    veto_reasons: list[tuple[datetime, tuple[str, ...]]] = field(default_factory=list)

    @property
    def total_return(self) -> float:
        return self.equity_curve[-1] / self.initial_cash - 1 if self.equity_curve else 0.0


def run_backtest_realistic(
    series: CandleSeries,
    strategy: Strategy,
    *,
    instrument: Instrument | None = None,
    costs: CostModel | None = None,
    cash: float = 10_000.0,
    risk_per_trade: float = 0.01,
    stop_loss_pct: float = 0.02,
    take_profit_r: float | None = None,
    limits: RiskLimits | None = None,
    trade_from: int = 0,
) -> BacktestResult:
    """`trade_from` : indice avant lequel on observe sans trader (période d'échauffement)."""
    inst = instrument or Instrument()
    cost = costs if costs is not None else CostModel()
    engine = RiskEngine(limits)
    unit = inst.contract_size

    balance = cash  # gains réalisés ; l'équité y ajoute le latent
    lots = 0.0
    entry = stop = tp = 0.0
    entry_time: datetime | None = None
    entry_commission = 0.0
    peak = day_start = week_start = cash
    day = week = None
    prev_equity = cash
    pending: Signal | None = None

    trades: list[Trade] = []
    times: list[datetime] = []
    curve: list[float] = []
    in_market: list[bool] = []
    skipped: Counter = Counter()
    vetoes: list[tuple[datetime, tuple[str, ...]]] = []
    candles = series.candles
    last = len(candles) - 1

    def close_position(price: float, when: datetime, reason: str) -> None:
        nonlocal balance, lots
        gross = (price - entry) * lots * unit
        commission = cost.commission_per_lot * lots
        balance += gross - commission
        spread_slip = (cost.spread + 2 * cost.slippage) * lots * unit
        trades.append(
            Trade(
                entry_time, when, entry, price, lots,
                pnl=gross - commission - entry_commission,
                costs=spread_slip + entry_commission + commission,
                reason=reason,
            )
        )
        lots = 0.0

    for i, c in enumerate(candles):
        d, w = c.time.date(), c.time.isocalendar()[:2]
        if d != day:
            day, day_start = d, prev_equity
        if w != week:
            week, week_start = w, prev_equity

        # 1. exécution à l'ouverture du signal décidé à la clôture précédente
        if i >= trade_from:
            if pending is Signal.BUY and lots == 0:
                ask = c.open + cost.spread + cost.slippage
                stop_price = ask * (1 - stop_loss_pct)
                equity_now = balance
                raw = (equity_now * risk_per_trade) / ((ask - stop_price) * unit)
                size = inst.round_lots(raw)
                if size < inst.min_lot:
                    skipped["lot_minimum"] += 1
                else:
                    account = AccountState(equity_now, max(peak, equity_now), day_start, week_start, 0.0)
                    decision = engine.check_order(Order("buy", size * unit, ask, stop_price), account)
                    if decision.approved:
                        lots, entry, stop, entry_time = size, ask, stop_price, c.time
                        tp = ask + take_profit_r * (ask - stop_price) if take_profit_r else 0.0
                        entry_commission = cost.commission_per_lot * size
                        balance -= entry_commission
                    else:
                        skipped["veto_risque"] += 1
                        vetoes.append((c.time, decision.reasons))
            elif pending is Signal.SELL and lots > 0:
                close_position(c.open - cost.slippage, c.time, "signal")

        # 2. stop-loss / take-profit pendant la bougie (stop d'abord : hypothèse prudente)
        if lots > 0:
            if c.low <= stop:
                close_position(min(stop, c.open) - cost.slippage, c.time, "stop")
            elif tp and c.high >= tp:
                close_position(max(tp, c.open), c.time, "take_profit")
        if i == last and lots > 0:
            close_position(c.close - cost.slippage, c.time, "fin_de_test")

        # 3. équité à la clôture (latent valorisé au bid)
        equity = balance + (lots * unit * (c.close - entry) if lots > 0 else 0.0)
        peak = max(peak, equity)
        prev_equity = equity
        if i >= trade_from:
            times.append(c.time)
            curve.append(equity)
            in_market.append(lots > 0)

        # 4. décision à la clôture, avec les seules données connues
        pending = strategy.signal(series.closes_visible_at(c.close_time))

    return BacktestResult(cash, times, curve, trades, in_market, skipped, vetoes)


def compare_costs(
    series: CandleSeries, strategy: Strategy, costs: CostModel | None = None, **kwargs
) -> tuple[BacktestResult, BacktestResult]:
    """(brut, net) : même stratégie sans frais puis avec frais, pour mesurer ce qu'ils coûtent."""
    gross = run_backtest_realistic(series, strategy, costs=ZERO_COSTS, **kwargs)
    net = run_backtest_realistic(series, strategy, costs=costs if costs is not None else CostModel(), **kwargs)
    return gross, net

