"""Comparaison bot / IA / hybride, et valeur des sorties de l'IA (US-5.1, US-14.10, base de l'US-7.6).

Quatre exécutions sur les MÊMES bougies, les mêmes frais et le même moteur de risque :
- bot            : règles seules ;
- hybride_entree : le bot propose, l'IA confirme / réduit / bloque l'entrée ; sorties par règles ;
- hybride_complet: idem + surveillance IA, chien de garde et sorties sur avis de l'IA ;
- ia_seule       : l'IA décide seule (référence).

Règle de décision (US-14.10) : les sorties de l'IA ne sont gardées que si elles apportent un gain
net de frais par rapport aux sorties par règles ; sinon retour aux sorties par règles.
"""
import json
from collections import defaultdict
from dataclasses import dataclass

from .data import CandleSeries
from .hybrid_backtest import HybridResult, run_hybrid_backtest
from .llm.advisor import Advisor
from .metrics import Metrics, compute_metrics
from .strategies import Strategy

NAMES = ("bot", "hybride_entree", "hybride_complet", "ia_seule")


@dataclass(frozen=True)
class ExitValue:
    """Ce que les sorties de l'IA ont changé, trade par trade (même entrée, avec et sans sortie IA)."""

    trades_compared: int
    avoided_loss: float  # perte réduite : somme des écarts positifs sur des trades perdants
    cut_gain: float  # gain écourté : somme des écarts négatifs sur des trades gagnants
    other: float  # tout le reste (trade perdant aggravé, gagnant amélioré, ...)
    net: float  # écart net total, après frais
    keep_ai_exits: bool

    @property
    def verdict(self) -> str:
        return ("garder les sorties de l'IA" if self.keep_ai_exits
                else "retour aux sorties par règles : l'IA dégrade le résultat net")


def _pnl_by_entry(run: HybridResult) -> dict:
    out: dict = defaultdict(float)
    for t in run.result.trades:
        out[t.entry_time] += t.pnl
    return out


def exit_value(rules_only: HybridResult, with_ai: HybridResult) -> ExitValue:
    a, b = _pnl_by_entry(rules_only), _pnl_by_entry(with_ai)
    avoided = cut = other = 0.0
    common = sorted(set(a) & set(b))
    for k in common:
        diff = b[k] - a[k]
        if a[k] < 0 and diff > 0:
            avoided += diff
        elif a[k] > 0 and diff < 0:
            cut += diff
        else:
            other += diff
    total_rules = sum(t.pnl for t in rules_only.result.trades)
    total_ai = sum(t.pnl for t in with_ai.result.trades)
    net = total_ai - total_rules
    return ExitValue(len(common), avoided, cut, other, net, keep_ai_exits=net >= 0)


@dataclass
class Comparison:
    runs: dict[str, HybridResult]
    metrics: dict[str, Metrics]
    exits: ExitValue
    buy_and_hold: float = 0.0  # rendement net d'un simple « acheter et garder » (référence US-7.6)

    def report(self) -> str:
        lines = []
        for name in NAMES:
            m, st = self.metrics[name], self.runs[name].stats
            lines += [f"== {name} ==", m.report(), f"Appels IA          : {st.ai_calls} (cache {st.cache_hits})", ""]
        e = self.exits
        lines += [
            f"Acheter et garder  : {self.buy_and_hold:+.2%} (référence, net du spread et du glissement)",
            "",
            "== Valeur des sorties de l'IA (hybride_complet contre hybride_entree) ==",
            f"Trades comparés    : {e.trades_compared}",
            f"Pertes évitées     : {e.avoided_loss:+.2f}",
            f"Gains écourtés     : {e.cut_gain:+.2f}",
            f"Autres écarts      : {e.other:+.2f}",
            f"Écart net de frais : {e.net:+.2f}  ->  {e.verdict}",
        ]
        return "\n".join(lines)

    def to_json(self) -> str:
        return json.dumps(
            {"acheter_et_garder": self.buy_and_hold,
             "metrics": {k: v.to_dict() for k, v in self.metrics.items()},
             "sorties_ia": {k: getattr(self.exits, k) for k in
                            ("trades_compared", "avoided_loss", "cut_gain", "other", "net", "keep_ai_exits")}},
            ensure_ascii=False, indent=2, default=str)


def compare_modes(series: CandleSeries, strategy: Strategy, advisor: Advisor, **kwargs) -> Comparison:
    """`advisor` est partagé : grâce au cache, un même contexte n'est payé qu'une fois, et le résultat
    est identique d'un mode à l'autre. Passer `replay_only=True` à l'Advisor pour rejouer sans réseau."""
    runs = {
        "bot": run_hybrid_backtest(series, strategy, mode="bot", **kwargs),
        "hybride_entree": run_hybrid_backtest(series, strategy, mode="hybride", advisor=advisor, **kwargs),
        "hybride_complet": run_hybrid_backtest(
            series, strategy, mode="hybride", advisor=advisor, ai_exits=True, **kwargs),
        "ia_seule": run_hybrid_backtest(series, strategy, mode="ia", advisor=advisor, **kwargs),
    }
    metrics = {k: compute_metrics(v.result) for k, v in runs.items()}
    cs = kwargs.get("costs")
    spread = cs.spread if cs else 0.30
    slip = cs.slippage if cs else 0.05
    first, final = series.candles[kwargs.get("trade_from", 0)].open, series.candles[-1].close
    hold = (final - first - spread - 2 * slip) / first
    return Comparison(runs, metrics, exit_value(runs["hybride_entree"], runs["hybride_complet"]), hold)
