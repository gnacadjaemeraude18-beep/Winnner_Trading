"""Replay sur l'historique et boucle en direct."""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable

from ..costs import CostModel
from ..data import Candle
from .engine import EngineConfig, Journal, LiveEngine
from .sim import SimBroker


def run_replay(candles: list[Candle], cfg: EngineConfig, equity: float = 10_000.0, costs: CostModel | None = None,
               journal_path: str | None = None, limits=None) -> dict:  # fmt: skip
    """Rejoue l'historique bougie par bougie avec le même moteur que le compte démo."""
    broker = SimBroker(equity, costs)
    engine = LiveEngine(broker, cfg, journal=Journal(journal_path), limits=limits, kill_file=None)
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


TICK_SECONDS = 2


def run_loop(engine: LiveEngine, poll_seconds: int = 30, max_iterations: int | None = None,
             on_tick: Callable[[], None] | None = None) -> None:  # fmt: skip
    """Interroge le broker ; agit une fois par nouvelle bougie terminée. Ctrl+C pour arrêter.

    `on_tick` (tableau de bord) est appelé toutes les 2 s. Un fichier KILL interrompt l'attente."""
    on_tick = on_tick or (lambda: None)
    on_tick()  # réglages enregistrés appliqués avant la première décision
    n = 0
    while max_iterations is None or n < max_iterations:
        outcome = engine.step()
        if outcome == "arret":
            return
        n += 1
        on_tick()
        end = time.monotonic() + poll_seconds
        while (left := end - time.monotonic()) > 0:
            time.sleep(min(TICK_SECONDS, left))
            on_tick()
            if outcome != "arret_incomplet" and engine.kill_requested():
                break
