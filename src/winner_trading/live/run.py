"""Replay sur l'historique et boucle en direct."""

from __future__ import annotations

import time
from collections import defaultdict

from ..costs import CostModel
from ..data import Candle
from .engine import EngineConfig, Journal, LiveEngine
from .sim import SimBroker


def run_replay(candles: list[Candle], cfg: EngineConfig, equity: float = 10_000.0, costs: CostModel | None = None,
               journal_path: str | None = None, limits=None) -> dict:  # fmt: skip
    """Rejoue l'historique bougie par bougie avec le même moteur que le compte démo.

    Le journal d'un replay ne garde que les trades : c'est la référence de `winner_trading bilan`."""
    broker = SimBroker(equity, costs)
    engine = LiveEngine(broker, cfg, journal=Journal(journal_path, only=("trade_ouvert", "trade_ferme")), limits=limits, kill_file=None)
    curve: list[tuple[int, float]] = []
    for c in candles:
        broker.feed(c)
        engine.step()
        curve.append((c.time.year, broker.account().equity))
    peak, max_dd = equity, 0.0
    for _, e in curve:
        peak = max(peak, e)
        max_dd = max(max_dd, (peak - e) / peak)
    by_year: dict[int, list[float]] = defaultdict(list)
    for y, e in curve:
        by_year[y].append(e)
    prev, yearly = equity, {}
    for y in sorted(by_year):
        yearly[y] = by_year[y][-1] / prev - 1
        prev = by_year[y][-1]
    wins = [t for t in broker.closed if t["pnl"] > 0]
    return {
        "final_equity": curve[-1][1] if curve else equity, "trades": len(broker.closed),
        "win_rate": len(wins) / len(broker.closed) if broker.closed else 0.0,
        "max_drawdown": max_dd, "yearly_return": yearly, "closed": broker.closed,
    }  # fmt: skip


def run_loop(engine: LiveEngine, poll_seconds: int = 30, max_iterations: int | None = None) -> None:
    """Interroge le broker ; agit une fois par nouvelle bougie terminée. Ctrl+C pour arrêter."""
    n = 0
    while max_iterations is None or n < max_iterations:
        outcome = engine.step()
        if outcome == "arret":
            return
        n += 1
        time.sleep(poll_seconds)
