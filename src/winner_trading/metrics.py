"""Métriques de performance (US-7.3), avec intervalle de confiance sur le gain moyen par trade.

Avertissement : ces chiffres décrivent le passé. Avec peu de trades, ils ne prouvent rien :
regarder l'intervalle de confiance et le nombre de trades avant toute conclusion.
"""
import itertools
import json
import math
import random
import statistics
from dataclasses import asdict, dataclass

from .backtester import BacktestResult

SECONDS_PER_YEAR = 365.25 * 24 * 3600


@dataclass(frozen=True)
class Metrics:
    total_return: float
    max_drawdown: float
    sharpe: float | None  # annualisé, taux sans risque = 0 ; None si non défini
    sortino: float | None
    win_rate: float | None
    profit_factor: float | None  # gains / pertes ; None si aucune perte ou aucun trade
    n_trades: int
    avg_win: float | None
    avg_loss: float | None
    expectancy: float | None  # gain net moyen par trade
    expectancy_ci: tuple[float, float] | None  # intervalle à 95 % (rééchantillonnage)
    time_in_market: float
    total_costs: float

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def report(self) -> str:
        def f(x, pct=False, nd=2):
            if x is None:
                return "n/a"
            return f"{x:.{nd}%}" if pct else f"{x:.{nd}f}"

        ci = "n/a" if self.expectancy_ci is None else f"[{self.expectancy_ci[0]:.2f} ; {self.expectancy_ci[1]:.2f}]"
        return "\n".join(
            [
                f"Rendement net      : {f(self.total_return, pct=True)}",
                f"Drawdown maximal   : {f(self.max_drawdown, pct=True)}",
                f"Sharpe / Sortino   : {f(self.sharpe)} / {f(self.sortino)}",
                f"Trades             : {self.n_trades} (réussite {f(self.win_rate, pct=True)})",
                f"Profit factor      : {f(self.profit_factor)}",
                f"Gain moyen / trade : {f(self.expectancy)}  IC 95 % {ci}",
                f"Temps en marché    : {f(self.time_in_market, pct=True)}",
                f"Frais totaux       : {f(self.total_costs)}",
            ]
        )


def _ratios(result: BacktestResult) -> tuple[float | None, float | None]:
    curve, times = result.equity_curve, result.times
    if len(curve) < 3:
        return None, None
    rets = [b / a - 1 for a, b in itertools.pairwise(curve) if a]
    years = (times[-1] - times[0]).total_seconds() / SECONDS_PER_YEAR
    if years <= 0 or len(rets) < 2:
        return None, None
    per_year = len(rets) / years  # nombre de bougies par an, mesuré sur les données
    mean = statistics.fmean(rets)
    std = statistics.stdev(rets)
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in rets) / len(rets))
    sharpe = mean / std * math.sqrt(per_year) if std > 0 else None
    sortino = mean / downside * math.sqrt(per_year) if downside > 0 else None
    return sharpe, sortino


def bootstrap_ci(values: list[float], n_boot: int = 1000, seed: int = 0, level: float = 0.95):
    """Intervalle de confiance de la moyenne par rééchantillonnage (déterministe grâce à `seed`)."""
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(n_boot))
    lo = means[int((1 - level) / 2 * n_boot)]
    hi = means[min(n_boot - 1, int((1 + level) / 2 * n_boot))]
    return lo, hi


def compute_metrics(result: BacktestResult, seed: int = 0, n_boot: int = 1000) -> Metrics:
    curve = result.equity_curve
    peak, max_dd = (curve[0] if curve else result.initial_cash), 0.0
    for v in curve:
        peak = max(peak, v)
        max_dd = max(max_dd, (peak - v) / peak)

    pnls = [t.pnl for t in result.trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    sharpe, sortino = _ratios(result)
    return Metrics(
        total_return=result.total_return,
        max_drawdown=max_dd,
        sharpe=sharpe,
        sortino=sortino,
        win_rate=len(wins) / len(pnls) if pnls else None,
        profit_factor=sum(wins) / abs(sum(losses)) if losses and wins else None,
        n_trades=len(pnls),
        avg_win=statistics.fmean(wins) if wins else None,
        avg_loss=statistics.fmean(losses) if losses else None,
        expectancy=statistics.fmean(pnls) if pnls else None,
        expectancy_ci=bootstrap_ci(pnls, n_boot, seed),
        time_in_market=sum(result.in_market) / len(result.in_market) if result.in_market else 0.0,
        total_costs=sum(t.costs for t in result.trades),
    )
