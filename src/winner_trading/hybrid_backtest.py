"""Backtest hybride : bot à règles, décideur bot + IA, sorties et surveillance IA (US-5.1, 14.10).

Modes :
- "bot"     : règles seules (signal d'achat / vente), comme `run_backtest_realistic` ;
- "hybride" : le bot propose, l'IA confirme, réduit ou bloque l'entrée (table de décision) ;
- "ia"      : l'IA seule décide des entrées (référence de comparaison).
Avec `ai_exits=True`, l'IA examine la position à chaque bougie (surveillance, chien de garde, avis
de sortie filtrés par seuil, confirmations et anti-bascule). Sans, seules les règles du bot sortent.

Aucune lecture du futur : à la clôture de la bougie i, on ne connaît que ce qui est clos ; tout
ordre est exécuté à l'ouverture de la bougie suivante. Le stop resserré par l'IA s'applique à
partir de la bougie suivante et ne peut jamais être élargi.
"""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .backtester import BacktestResult, Trade
from .costs import CostModel, Instrument
from .data import CandleSeries
from .decider import OPEN, DecisionConfig, decide
from .exits import (
    ExitCause,
    ExitConfig,
    ExitRequest,
    duration_exit,
    partial_due,
    resolve_exit,
    take_profit_price,
)
from .llm.advisor import ENTRY, Advisor
from .llm.context import PositionView, build_context
from .risk import AccountState, Order, RiskEngine, RiskLimits
from .strategies import Signal, Strategy
from .supervision import PositionSupervisor, SupervisionWatchdog

MODES = ("bot", "hybride", "ia")


@dataclass
class HybridStats:
    ai_calls: int = 0
    cache_hits: int = 0
    skipped: Counter = field(default_factory=Counter)
    decisions: Counter = field(default_factory=Counter)  # accord, doute, desaccord, ...
    exit_reasons: Counter = field(default_factory=Counter)
    max_watchdog_status: str = "ok"


@dataclass
class HybridResult:
    result: BacktestResult
    stats: HybridStats
    mode: str
    ai_exits: bool


@dataclass
class _Pos:
    entry: float
    stop: float
    initial_stop: float
    tp: float | None
    lots: float
    opened_at: datetime
    opened_bar: int
    partial_done: bool = False
    supervisor: PositionSupervisor | None = None


def run_hybrid_backtest(
    series: CandleSeries,
    strategy: Strategy,
    *,
    mode: str = "bot",
    advisor: Advisor | None = None,
    ai_exits: bool = False,
    decision: DecisionConfig | None = None,
    exits: ExitConfig | None = None,
    watchdog_cfg: dict | None = None,
    review_every: timedelta = timedelta(minutes=30),
    instrument: Instrument | None = None,
    costs: CostModel | None = None,
    cash: float = 10_000.0,
    risk_per_trade: float = 0.01,
    stop_loss_pct: float = 0.02,
    limits: RiskLimits | None = None,
    trade_from: int = 0,
) -> HybridResult:
    if mode not in MODES:
        raise ValueError(f"mode inconnu : {mode!r}")
    ai_exits = ai_exits or mode == "ia"
    if (mode != "bot" or ai_exits) and advisor is None:
        raise ValueError("ce mode exige un advisor")
    inst, cost = instrument or Instrument(), costs if costs is not None else CostModel()
    dcfg, xcfg = decision or DecisionConfig(), exits or ExitConfig(take_profit="none", partial_at_r=None)
    lim = limits or RiskLimits()
    engine, unit = RiskEngine(lim), inst.contract_size
    stats = HybridStats()
    calls0, hits0 = (advisor.analyst.calls, advisor.cache_hits) if advisor else (0, 0)

    balance = peak = day_start = week_start = prev_equity = cash
    day = week = None
    pos: _Pos | None = None
    pending_entry: float | None = None
    pending_exit: ExitRequest | None = None
    trades: list[Trade] = []
    times: list[datetime] = []
    curve: list[float] = []
    in_market: list[bool] = []
    vetoes: list[tuple[datetime, tuple[str, ...]]] = []
    candles = series.candles
    last = len(candles) - 1

    def close(fraction: float, price: float, when: datetime, reason: str) -> None:
        nonlocal balance, pos
        p = pos
        part = inst.round_lots(p.lots * fraction)
        if fraction >= 1.0 or part < inst.min_lot or p.lots - part < inst.min_lot:
            part = p.lots
        gross = (price - p.entry) * part * unit
        commission = cost.commission_per_lot * part
        entry_comm = cost.commission_per_lot * part
        balance += gross - commission
        trades.append(Trade(
            p.opened_at, when, p.entry, price, part, pnl=gross - commission - entry_comm,
            costs=(cost.spread + 2 * cost.slippage) * part * unit + entry_comm + commission, reason=reason,
        ))
        stats.exit_reasons[reason] += 1
        p.lots = round(p.lots - part, 8)
        if p.lots <= 0:
            pos = None

    for i, c in enumerate(candles):
        d, w = c.time.date(), c.time.isocalendar()[:2]
        if d != day:
            day, day_start = d, prev_equity
        if w != week:
            week, week_start = w, prev_equity

        # 1. exécution à l'ouverture des décisions prises à la clôture précédente
        if i >= trade_from:
            if pending_exit is not None and pos is not None:
                close(pending_exit.fraction if pending_exit.action == "reduce" else 1.0,
                      c.open - cost.slippage, c.time, pending_exit.cause.name.lower())
            elif pending_entry is not None and pos is None:
                ask = c.open + cost.spread + cost.slippage
                stop_price = ask * (1 - stop_loss_pct)
                size = inst.round_lots(balance * risk_per_trade / ((ask - stop_price) * unit) * pending_entry)
                if size < inst.min_lot:
                    stats.skipped["lot_minimum"] += 1
                else:
                    account = AccountState(balance, max(peak, balance), day_start, week_start, 0.0)
                    verdict = engine.check_order(Order("buy", size * unit, ask, stop_price), account)
                    if verdict.approved:
                        balance -= cost.commission_per_lot * size
                        tp = take_profit_price(ask, stop_price, xcfg)
                        pos = _Pos(ask, stop_price, stop_price, tp, size, c.time, i)
                        if ai_exits:
                            wd = SupervisionWatchdog.from_dict(watchdog_cfg)
                            pos.supervisor = PositionSupervisor(advisor, wd, xcfg, review_every=review_every)
                            pos.supervisor.open(c.time)
                    else:
                        stats.skipped["veto_risque"] += 1
                        vetoes.append((c.time, verdict.reasons))
        pending_entry = pending_exit = None

        # 2. stop, sortie partielle et take-profit pendant la bougie
        if pos is not None:
            if c.low <= pos.stop:
                close(1.0, min(pos.stop, c.open) - cost.slippage, c.time, "stop")
            else:
                if partial_due(pos.entry, pos.initial_stop, c.high, xcfg, pos.partial_done):
                    level = pos.entry + xcfg.partial_at_r * (pos.entry - pos.initial_stop)
                    pos.partial_done = True
                    pos.stop = max(pos.stop, pos.entry)  # point mort après la sortie partielle
                    close(xcfg.partial_fraction, max(level, c.open) - cost.slippage, c.time, "partielle")
                if pos is not None and pos.tp and c.high >= pos.tp:
                    close(1.0, max(pos.tp, c.open) - cost.slippage, c.time, "take_profit")
        if i == last and pos is not None:
            close(1.0, c.close - cost.slippage, c.time, "fin_de_test")

        # 3. équité à la clôture
        equity = balance + (pos.lots * unit * (c.close - pos.entry) if pos else 0.0)
        peak = max(peak, equity)
        prev_equity = equity
        if i >= trade_from:
            times.append(c.time)
            curve.append(equity)
            in_market.append(pos is not None)

        # 4. décisions à la clôture, avec les seules données connues
        if i < trade_from or i >= last:
            continue
        now = c.close_time
        signal = strategy.signal(series.closes_visible_at(now)) if mode != "ia" else Signal.HOLD
        if pos is None:
            if mode == "bot":
                if signal is Signal.BUY:
                    pending_entry = 1.0
            else:
                call_ai = mode == "ia" or signal is Signal.BUY
                advice = advisor.advise(build_context(series, now), now, ENTRY) if call_ai else None
                if mode == "ia":
                    ok = advice.valid and advice.direction == "long" and advice.confidence >= dcfg.confidence_threshold
                    stats.decisions["ia_long" if ok else "ia_rien"] += 1
                    pending_entry = 1.0 if ok else None
                elif call_ai:
                    dec = decide(signal, advice, dcfg)
                    stats.decisions[dec.case] += 1
                    pending_entry = dec.size_factor if dec.action == OPEN else None
        else:
            requests: list[ExitRequest] = []
            if mode != "ia" and signal is Signal.SELL:
                requests.append(ExitRequest(ExitCause.BOT_RULE, detail="signal de vente"))
            dur = duration_exit(i - pos.opened_bar, pos.entry, pos.initial_stop, c.close, xcfg)
            if dur:
                requests.append(dur)
            if (day_start - equity) / day_start >= lim.max_daily_loss or (week_start - equity) / week_start >= lim.max_weekly_loss:
                requests.append(ExitRequest(ExitCause.CIRCUIT_BREAKER, detail="limite de perte"))
            if pos.supervisor is not None:
                view = PositionView("long", pos.entry, pos.stop, pos.lots, pos.opened_at)
                res = pos.supervisor.step(series, now, i, view, price=c.close, other_requests=requests)
                pending_exit = res.exit
                if res.new_stop is not None:
                    pos.stop = max(pos.stop, res.new_stop)  # jamais élargi
                if res.status.value != "ok":
                    stats.max_watchdog_status = res.status.value
            else:
                pending_exit = resolve_exit(requests)

    if advisor is not None:
        stats.ai_calls = advisor.analyst.calls - calls0
        stats.cache_hits = advisor.cache_hits - hits0
    result = BacktestResult(cash, times, curve, trades, in_market, stats.skipped, vetoes)
    return HybridResult(result, stats, mode, ai_exits)
