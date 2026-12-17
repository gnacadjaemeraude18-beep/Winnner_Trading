import json
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.data import Candle, CandleSeries
from winner_trading.exits import ExitCause, ExitConfig, ExitRequest
from winner_trading.llm import Analyst, FakeProvider, LLMError, PositionView
from winner_trading.llm.advisor import Advisor
from winner_trading.llm.schema import Advice
from winner_trading.supervision import (
    CLOSE,
    KEEP,
    REDUCE,
    TIGHTEN,
    PositionSupervisor,
    SupervisionWatchdog,
    WatchStatus,
    position_action,
    review_due,
)

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
H = timedelta(hours=1)


def series(n=80):
    return CandleSeries([Candle(T0 + i * H, 2000 + i, 2003 + i, 1998 + i, 2001 + i) for i in range(n)])


def advice_json(direction, conf):
    return json.dumps({"direction": direction, "confiance": conf, "horizon": "court",
                       "raisonnement_court": "r", "facteurs_cles": [], "risques": []})


def make(responder, max_gap=2, final=5, **cfg):
    prov = FakeProvider(responder)
    adv = Advisor(Analyst(prov), daily_budget=10_000, reserved_for_positions=0)
    dog = SupervisionWatchdog(timedelta(hours=max_gap), timedelta(hours=final))
    sup = PositionSupervisor(adv, dog, ExitConfig(**cfg) if cfg else ExitConfig(ai_confirmations=1))
    return sup, prov


def pos(opened=60):
    return PositionView("long", 2060.0, 2020.0, 0.02, T0 + opened * H)


def run_step(sup, k, price=2100.0, **kw):
    s = series()
    now = T0 + k * H
    return sup.step(s, now, k, pos(), price=price, **kw)


# --- traduction avis -> recommandation ---------------------------------------------------
@pytest.mark.parametrize("direction,conf,expected", [
    ("long", 0.9, KEEP), ("neutre", 0.7, TIGHTEN), ("neutre", 0.3, KEEP),
    ("short", 0.9, CLOSE), ("short", 0.6, REDUCE),
])
def test_position_action(direction, conf, expected):
    assert position_action(Advice(direction, conf, "court", "r")) == expected


def test_invalid_advice_is_never_a_recommendation():
    assert position_action(Advice("short", 0.99, "court", "", valid=False, error="x")) == KEEP


# --- chien de garde ---------------------------------------------------------------------------
def test_watchdog_thresholds_and_recovery():
    d = SupervisionWatchdog(timedelta(hours=2), timedelta(hours=5))
    d.start(T0)
    assert d.status(T0 + 1 * H, True) is WatchStatus.OK
    assert d.status(T0 + 3 * H, True) is WatchStatus.DEGRADED
    assert d.status(T0 + 6 * H, True) is WatchStatus.EXPIRED
    d.record_review(T0 + 6 * H)  # reprise automatique après un examen valide
    assert d.status(T0 + 6 * H, True) is WatchStatus.OK
    assert d.status(T0 + 99 * H, False) is WatchStatus.OK  # pas de position : rien à surveiller


def test_watchdog_blocks_entries_while_unsupervised():
    d = SupervisionWatchdog(timedelta(hours=2), timedelta(hours=5))
    d.start(T0)
    assert d.entries_allowed(T0 + 1 * H, True)
    assert not d.entries_allowed(T0 + 3 * H, True)
    assert d.entries_allowed(T0 + 3 * H, False)


def test_watchdog_config_validation():
    with pytest.raises(ValueError):
        SupervisionWatchdog(timedelta(hours=5), timedelta(hours=2))
    with pytest.raises(ValueError):
        SupervisionWatchdog(timedelta(hours=1), timedelta(hours=2), fallback="vendre")


def test_review_scheduling():
    every = timedelta(minutes=30)
    assert review_due(T0, None, new_candle=False, event=False, every=every)
    assert review_due(T0 + 5 * timedelta(minutes=1), T0, new_candle=True, event=False, every=every)
    assert review_due(T0 + timedelta(minutes=5), T0, new_candle=False, event=True, every=every)
    assert review_due(T0 + timedelta(minutes=30), T0, new_candle=False, event=False, every=every)
    assert not review_due(T0 + timedelta(minutes=10), T0, new_candle=False, event=False, every=every)


# --- surveillance continue ---------------------------------------------------------------------
def test_every_candle_produces_a_dated_review_recorded_with_the_position():
    sup, prov = make(lambda s, u: advice_json("long", 0.8))
    sup.open(T0 + 60 * H)
    for k in (61, 62, 63):
        r = run_step(sup, k)
        assert r.review and r.review.time == T0 + k * H and r.status is WatchStatus.OK
    assert len(sup.reviews) == 3 and len(prov.calls) == 3
    assert sup.last_review.action == KEEP


def test_ai_close_advice_becomes_an_exit_request_not_an_order():
    sup, _ = make(lambda s, u: advice_json("short", 0.95))
    sup.open(T0 + 60 * H)
    r = run_step(sup, 61)
    assert r.exit and r.exit.cause is ExitCause.AI_ADVICE and r.exit.action == "close"


def test_ai_tighten_never_widens_the_stop():
    sup, _ = make(lambda s, u: advice_json("neutre", 0.9))
    sup.open(T0 + 60 * H)
    r = run_step(sup, 61, price=2100.0)
    assert r.new_stop is not None and r.new_stop > 2020.0  # resserré (stop initial 2020)
    # prix retombé tout près du stop : un stop plus bas que l'actuel serait refusé
    r2 = run_step(sup, 62, price=2021.0)
    assert r2.new_stop is None


# --- panne du LLM simulée (US-5.5) --------------------------------------------------------------
def test_llm_outage_degrades_then_triggers_fallback_close_then_recovers():
    state = {"down": False}

    def responder(s, u):
        if state["down"]:
            return LLMError("panne simulée")
        return advice_json("long", 0.8)

    sup, _ = make(responder, max_gap=2, final=5, ai_confirmations=1)
    sup.open(T0 + 60 * H)
    assert run_step(sup, 61).status is WatchStatus.OK  # examen valide à 61 h

    state["down"] = True
    r = run_step(sup, 62)
    assert r.status is WatchStatus.OK and r.review and not r.review.advice.valid  # panne, mais délai pas dépassé

    r = run_step(sup, 64)  # 3 h sans examen valide > max_gap (2 h)
    assert r.status is WatchStatus.DEGRADED and not r.entries_allowed and r.alert
    assert r.exit and r.exit.cause is ExitCause.WATCHDOG and r.exit.action == "reduce"  # réduction partielle
    assert r.new_stop is not None and r.new_stop > 2020.0  # stop resserré

    r = run_step(sup, 65)  # la réduction n'est demandée qu'une fois
    assert r.status is WatchStatus.DEGRADED and (r.exit is None)

    r = run_step(sup, 67)  # 6 h > limite finale (5 h) : repli = clôture
    assert r.status is WatchStatus.EXPIRED and r.exit.cause is ExitCause.WATCHDOG and r.exit.action == "close"

    state["down"] = False  # l'IA revient : reprise automatique
    r = run_step(sup, 68)
    assert r.status is WatchStatus.OK and r.entries_allowed and r.alert is None


def test_budget_exhaustion_counts_as_unsupervised():
    prov = FakeProvider(lambda s, u: advice_json("long", 0.8))
    adv = Advisor(Analyst(prov), daily_budget=1, reserved_for_positions=0)
    sup = PositionSupervisor(adv, SupervisionWatchdog(timedelta(hours=2), timedelta(hours=5)), ExitConfig())
    sup.open(T0 + 60 * H)
    assert run_step(sup, 61).status is WatchStatus.OK  # seul appel du jour
    assert run_step(sup, 64).status is WatchStatus.DEGRADED  # budget épuisé : plus d'examen valide


def test_watchdog_exit_outranks_ai_advice():
    sup, _ = make(lambda s, u: advice_json("short", 0.95), max_gap=2, final=5)
    sup.open(T0 + 50 * H)  # jamais d'examen valide depuis 50 h, puis un avis IA arrive
    sup.watchdog._last_ok = T0 + 50 * H
    r = sup.step(series(), T0 + 61 * H, 61, pos(), price=2100.0)
    # l'examen valide a remis le chien de garde à zéro : seul l'avis IA reste
    assert r.exit.cause is ExitCause.AI_ADVICE
    # circuit-breaker + avis IA : le coupe-circuit l'emporte
    r2 = sup.step(series(), T0 + 62 * H, 62, pos(), price=2100.0, circuit_breaker=True)
    assert r2.exit.cause is ExitCause.CIRCUIT_BREAKER


def test_other_requests_are_resolved_with_priority():
    sup, _ = make(lambda s, u: advice_json("long", 0.8))
    sup.open(T0 + 60 * H)
    r = run_step(sup, 61, other_requests=[ExitRequest(ExitCause.BOT_RULE), ExitRequest(ExitCause.TAKE_PROFIT)])
    assert r.exit.cause is ExitCause.BOT_RULE
