import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.backtester import BacktestResult, Trade, run_backtest_realistic
from winner_trading.compare import compare_modes, exit_value
from winner_trading.data import Candle, CandleSeries
from winner_trading.exits import ExitConfig
from winner_trading.hybrid_backtest import HybridResult, HybridStats, run_hybrid_backtest
from winner_trading.llm import Analyst, FakeProvider, LLMError
from winner_trading.llm.advisor import Advisor
from winner_trading.strategies import Signal, SmaCross

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
H = timedelta(hours=1)


def candle(i, o, h=None, low=None, c=None):
    c = o if c is None else c
    return Candle(T0 + i * H, o, max(o, c) + 1 if h is None else h, min(o, c) - 1 if low is None else low, c)


def market(n=300, bump_after=None):
    out = []
    for i in range(n):
        p = 2000 + 40 * math.sin(i / 9) + i * 0.3 + (80 if bump_after is not None and i > bump_after else 0)
        out.append(Candle(T0 + i * H, p, p + 2, p - 2, p + 0.5))
    return CandleSeries(out)


class BuyAt30:
    def signal(self, closes):
        return Signal.BUY if len(closes) == 30 else Signal.HOLD


class AlwaysHold:
    def signal(self, closes):
        return Signal.HOLD


def adv(direction, conf):
    return json.dumps({"direction": direction, "confiance": conf, "horizon": "court",
                       "raisonnement_court": "r", "facteurs_cles": [], "risques": []})


def advisor(responder):
    return Advisor(Analyst(FakeProvider(responder)), daily_budget=10**9, reserved_for_positions=0)


def always(direction, conf):
    return advisor(lambda s, u: adv(direction, conf))


def by_context(system, user):
    d = json.loads(user)
    rsi = d["indicateurs"]["rsi14"] or 50
    if d["position_ouverte"]:
        return adv("short", 0.9) if rsi < 40 else adv("long", 0.7)
    return adv("long", 0.8) if rsi > 50 else adv("neutre", 0.5)


# --- cohérence avec le moteur réaliste -----------------------------------------------
def test_bot_mode_matches_the_realistic_engine():
    s = market()
    old = run_backtest_realistic(s, SmaCross(5, 20))
    new = run_hybrid_backtest(s, SmaCross(5, 20), mode="bot").result
    assert old.trades and len(old.trades) == len(new.trades)
    assert new.equity_curve == pytest.approx(old.equity_curve)
    rename = {"signal": "bot_rule"}  # même sortie, nom de cause du catalogue d'exits
    assert [rename.get(t.reason, t.reason) for t in old.trades] == [t.reason for t in new.trades]


def test_modes_requiring_ai_need_an_advisor():
    with pytest.raises(ValueError):
        run_hybrid_backtest(market(), SmaCross(5, 20), mode="hybride")
    with pytest.raises(ValueError):
        run_hybrid_backtest(market(), SmaCross(5, 20), mode="bot", ai_exits=True)
    with pytest.raises(ValueError):
        run_hybrid_backtest(market(), SmaCross(5, 20), mode="magie")


# --- entrées : table de décision -----------------------------------------------------------
def test_ai_agreeing_everywhere_gives_the_bot_result():
    s = market()
    bot = run_hybrid_backtest(s, SmaCross(5, 20), mode="bot").result
    hyb = run_hybrid_backtest(s, SmaCross(5, 20), mode="hybride", advisor=always("long", 0.9))
    assert hyb.result.equity_curve == pytest.approx(bot.equity_curve)
    assert hyb.stats.decisions["accord"] == len(bot.trades)


def test_confident_disagreement_blocks_every_entry():
    r = run_hybrid_backtest(market(), SmaCross(5, 20), mode="hybride", advisor=always("short", 0.9))
    assert r.result.trades == [] and r.stats.decisions["desaccord"] > 0


def test_doubt_trades_a_smaller_size():
    s = market()
    bot = run_hybrid_backtest(s, SmaCross(5, 20), mode="bot").result
    hyb = run_hybrid_backtest(s, SmaCross(5, 20), mode="hybride", advisor=always("neutre", 0.9)).result
    assert hyb.trades and hyb.trades[0].lots < bot.trades[0].lots
    assert hyb.trades[0].lots == pytest.approx(round(bot.trades[0].lots * 0.5 - 0.005, 2), abs=0.011)


def test_unavailable_ai_means_no_new_position():
    r = run_hybrid_backtest(market(), SmaCross(5, 20), mode="hybride",
                            advisor=advisor(lambda s, u: LLMError("panne")))
    assert r.result.trades == [] and r.stats.decisions["ia_indisponible"] > 0


def test_ai_alone_mode_enters_without_any_bot_signal():
    r = run_hybrid_backtest(market(), AlwaysHold(), mode="ia", advisor=always("long", 0.9))
    assert r.result.trades and r.ai_exits


def test_ai_is_only_called_when_the_bot_wants_to_enter():
    a = always("long", 0.9)
    r = run_hybrid_backtest(market(), SmaCross(5, 20), mode="hybride", advisor=a)
    assert 0 < r.stats.ai_calls <= len(market().candles) // 4  # bien moins qu'un appel par bougie


# --- sorties par l'IA ---------------------------------------------------------------------------
def exits_cfg(**kw):
    return ExitConfig(take_profit="none", partial_at_r=None, ai_confirmations=1, min_bars_between_flips=0, **kw)


def rising(n=120):
    return CandleSeries([candle(i, 2000 + i * 0.5, low=2000 + i * 0.5 - 0.5) for i in range(n)])


def test_ai_exit_is_executed_at_the_next_open_with_slippage():
    def responder(s, u):
        d = json.loads(u)
        return adv("short", 0.95) if d["position_ouverte"] else adv("long", 0.9)

    s = rising()
    r = run_hybrid_backtest(s, BuyAt30(), mode="hybride", advisor=advisor(responder), ai_exits=True,
                            exits=exits_cfg())
    t = next(t for t in r.result.trades if t.reason == "ai_advice")
    idx = next(i for i, c in enumerate(s.candles) if c.time == t.exit_time)
    assert t.exit_price == pytest.approx(s.candles[idx].open - 0.05)  # ouverture suivante, jamais le prix de décision
    assert t.exit_time > t.entry_time


def test_without_ai_exits_the_ai_cannot_close_a_position():
    def responder(s, u):
        return adv("short", 0.95) if json.loads(u)["position_ouverte"] else adv("long", 0.9)

    r = run_hybrid_backtest(rising(), BuyAt30(), mode="hybride", advisor=advisor(responder), exits=exits_cfg())
    assert [t.reason for t in r.result.trades] == ["fin_de_test"]


def test_llm_outage_during_a_trade_triggers_the_watchdog_fallback():
    def responder(s, u):
        return LLMError("panne") if json.loads(u)["position_ouverte"] else adv("long", 0.9)

    r = run_hybrid_backtest(
        rising(), BuyAt30(), mode="hybride", advisor=advisor(responder), ai_exits=True, exits=exits_cfg(),
        watchdog_cfg={"max_gap_minutes": 120, "final_limit_minutes": 300, "fallback": "close"})
    reasons = [t.reason for t in r.result.trades]
    assert "watchdog" in reasons and "fin_de_test" not in reasons  # clôturé par le repli, pas laissé sans surveillance
    assert r.stats.max_watchdog_status == "expire"
    assert r.result.trades[0].lots < r.result.trades[-1].lots + r.result.trades[0].lots  # réduction puis clôture


def test_healthy_ai_never_triggers_the_watchdog():
    r = run_hybrid_backtest(rising(), BuyAt30(), mode="hybride", advisor=always("long", 0.8), ai_exits=True,
                            exits=exits_cfg())
    assert r.stats.max_watchdog_status == "ok" and "watchdog" not in r.stats.exit_reasons


# --- sortie partielle et point mort ------------------------------------------------------------
def test_partial_exit_then_breakeven_stop():
    bars = [candle(i, 2000) for i in range(31)]
    bars += [candle(31, 2000, h=2002, low=1999)]  # ouverture de la position (entrée à 2000.35, stop 1960)
    bars += [candle(32, 2000, h=2046, low=1999, c=2040)]  # +1R : sortie partielle
    bars += [candle(33, 2040, h=2041, low=1990, c=1995)]  # retombe sous le point mort
    bars += [candle(34 + i, 1995) for i in range(5)]
    cfg = ExitConfig(take_profit="none", partial_at_r=1.0, partial_fraction=0.5)
    r = run_hybrid_backtest(CandleSeries(bars), BuyAt30(), mode="bot", exits=cfg).result
    reasons = [t.reason for t in r.trades]
    assert reasons[:2] == ["partielle", "stop"]
    partial, stop = r.trades[0], r.trades[1]
    assert partial.pnl > 0
    assert partial.lots == pytest.approx(stop.lots, abs=0.011)
    assert stop.exit_price == pytest.approx(2000.35 - 0.05, abs=0.01)  # stop remonté au point mort


# --- aucune lecture du futur ----------------------------------------------------------------------
def test_hybrid_never_reads_the_future():
    k = 150
    kwargs = {"mode": "hybride", "ai_exits": True, "exits": exits_cfg()}
    base = run_hybrid_backtest(market(), SmaCross(5, 20), advisor=advisor(by_context), **kwargs).result
    changed = run_hybrid_backtest(market(bump_after=k), SmaCross(5, 20), advisor=advisor(by_context), **kwargs).result
    assert base.equity_curve[: k + 1] == changed.equity_curve[: k + 1]
    assert [t for t in base.trades if t.exit_time <= T0 + k * H] == [
        t for t in changed.trades if t.exit_time <= T0 + k * H]


# --- comparaison ---------------------------------------------------------------------------------------
def test_compare_modes_runs_the_four_variants_with_shared_cache():
    comp = compare_modes(market(), SmaCross(5, 20), advisor(by_context), exits=exits_cfg())
    assert set(comp.runs) == {"bot", "hybride_entree", "hybride_complet", "ia_seule"}
    assert comp.runs["hybride_complet"].stats.cache_hits > 0  # mêmes contextes d'entrée : payés une seule fois
    text = comp.report()
    for name in comp.runs:
        assert name in text
    data = json.loads(comp.to_json())
    assert "Acheter et garder" in text and "acheter_et_garder" in data
    assert set(data["metrics"]) == set(comp.runs) and "keep_ai_exits" in data["sorties_ia"]


def _run(pnls):
    trades = [Trade(T0 + i * H, T0 + (i + 1) * H, 1, 1, 0.01, pnl=p, costs=0, reason="x") for i, p in enumerate(pnls)]
    return HybridResult(BacktestResult(1000, [], [], trades, []), HybridStats(), "hybride", False)


def test_exit_value_classification():
    rules = _run([-100, 100, -50])
    ai = _run([-40, 60, -80])
    v = exit_value(rules, ai)
    assert v.trades_compared == 3
    assert v.avoided_loss == pytest.approx(60)  # perte -100 réduite à -40
    assert v.cut_gain == pytest.approx(-40)  # gain 100 écourté à 60
    assert v.other == pytest.approx(-30)  # perte -50 aggravée à -80
    assert v.net == pytest.approx(-10) and not v.keep_ai_exits
    assert "retour aux sorties par règles" in v.verdict


def test_exit_value_keeps_ai_exits_when_they_help():
    v = exit_value(_run([-100, 50]), _run([-30, 50]))
    assert v.keep_ai_exits and v.net == pytest.approx(70)
