import pytest

from winner_trading.exits import (
    AiExitGate,
    ExitCause,
    ExitConfig,
    ExitRequest,
    ReentryGuard,
    breakeven_stop,
    duration_exit,
    partial_due,
    resolve_exit,
    take_profit_price,
    tighten_stop,
    trailing_stop,
)

C = ExitCause


def test_priority_order_is_the_catalogue_order():
    order = [C.CIRCUIT_BREAKER, C.STOP_LOSS, C.WATCHDOG, C.MAJOR_EVENT, C.BOT_RULE, C.AI_ADVICE, C.TAKE_PROFIT, C.MAX_DURATION]
    assert sorted(order) == order and len(set(order)) == 8


def test_highest_priority_wins_whatever_the_order():
    reqs = [ExitRequest(C.AI_ADVICE), ExitRequest(C.WATCHDOG), ExitRequest(C.TAKE_PROFIT)]
    assert resolve_exit(reqs).cause is C.WATCHDOG
    assert resolve_exit(list(reversed(reqs))).cause is C.WATCHDOG
    assert resolve_exit([]) is None


def test_ai_advice_never_overrides_a_higher_priority_exit():
    for higher in (C.CIRCUIT_BREAKER, C.STOP_LOSS, C.WATCHDOG, C.MAJOR_EVENT, C.BOT_RULE):
        got = resolve_exit([ExitRequest(C.AI_ADVICE, "reduce", 0.5), ExitRequest(higher)])
        assert got.cause is higher


def test_same_priority_takes_the_largest_close():
    got = resolve_exit([ExitRequest(C.WATCHDOG, "reduce", 0.5), ExitRequest(C.WATCHDOG, "close", 1.0)])
    assert got.action == "close"


def test_request_validation():
    with pytest.raises(ValueError):
        ExitRequest(C.BOT_RULE, "vendre_tout")
    with pytest.raises(ValueError):
        ExitRequest(C.BOT_RULE, fraction=0)


# --- stop : jamais élargi ------------------------------------------------------------
def test_stop_can_only_tighten():
    ok = tighten_stop(1960, 1980, price=2010)
    assert ok.accepted and ok.stop == 1980
    wider = tighten_stop(1960, 1900, price=2010)
    assert not wider.accepted and wider.stop == 1960  # élargir : refusé, stop inchangé
    assert not tighten_stop(1960, 2010, price=2010).accepted  # au niveau du prix : refusé
    assert not tighten_stop(1960, 1960, price=2010).accepted


def test_breakeven_and_trailing():
    assert breakeven_stop(2000.0) == 2000.0
    assert trailing_stop(2050.0, 10.0, 2.0) == 2030.0


# --- take-profit et partiel ----------------------------------------------------------
def test_take_profit_modes():
    assert take_profit_price(2000, 1960, ExitConfig(take_profit="none")) is None
    assert take_profit_price(2000, 1960, ExitConfig(take_profit="r_multiple", take_profit_value=2)) == 2080
    assert take_profit_price(2000, 1960, ExitConfig(take_profit="fixed", take_profit_value=30)) == 2030


def test_partial_exit_once_at_threshold():
    cfg = ExitConfig(partial_at_r=1.0)
    assert not partial_due(2000, 1960, 2039, cfg, already_done=False)
    assert partial_due(2000, 1960, 2040, cfg, already_done=False)
    assert not partial_due(2000, 1960, 2100, cfg, already_done=True)
    assert not partial_due(2000, 1960, 2100, ExitConfig(partial_at_r=None), False)


# --- durée maximale -------------------------------------------------------------------
def test_duration_exit_only_without_enough_progress():
    cfg = ExitConfig(max_bars=20, min_progress_r=0.5)
    assert duration_exit(19, 2000, 1960, 2001, cfg) is None  # pas encore l'échéance
    r = duration_exit(20, 2000, 1960, 2001, cfg)
    assert r and r.cause is C.MAX_DURATION
    assert duration_exit(20, 2000, 1960, 2030, cfg) is None  # a progressé
    assert duration_exit(99, 2000, 1960, 1990, ExitConfig(max_bars=None)) is None


# --- avis IA : seuil, confirmations, anti-bascule -------------------------------------
CFG = ExitConfig(ai_exit_threshold=0.8, ai_confirmations=2, min_bars_between_flips=3, max_ai_exits_per_trade=2)


def test_exit_needs_threshold_and_consecutive_confirmations():
    g = AiExitGate(CFG)
    assert g.update(True, 0.7, 1) is None  # sous le seuil
    assert g.update(True, 0.9, 2) is None  # 1re confirmation
    out = g.update(True, 0.9, 3)
    assert out and out.cause is C.AI_ADVICE


def test_critical_event_skips_confirmations():
    assert AiExitGate(CFG).update(True, 0.9, 1, critical=True) is not None


def test_doubt_resets_the_streak():
    g = AiExitGate(CFG)
    g.update(True, 0.9, 1)
    g.update(False, 0.9, 5)  # l'IA change d'avis (assez de bougies)
    assert g.update(True, 0.9, 9) is None  # il faut recommencer à compter


def test_anti_flip_ignores_a_change_of_mind_that_comes_too_soon():
    def run(min_bars):
        g = AiExitGate(ExitConfig(ai_exit_threshold=0.8, ai_confirmations=2, min_bars_between_flips=min_bars))
        steps = [(False, 10), (True, 11), (False, 12), (True, 13)]  # l'IA hésite à chaque bougie
        return [g.update(w, 0.9, b) for w, b in steps]

    assert run(min_bars=0)[-1] is None  # sans anti-bascule : l'hésitation remet le compteur à zéro
    out = run(min_bars=3)
    assert out[:3] == [None, None, None]  # le retour en arrière à 12 est ignoré...
    assert out[3] is not None  # ...donc la 2e confirmation arrive à 13


def test_ai_exits_per_trade_are_capped():
    g = AiExitGate(ExitConfig(ai_exit_threshold=0.8, ai_confirmations=1, min_bars_between_flips=0, max_ai_exits_per_trade=2))
    assert g.update(True, 0.9, 1) and g.update(True, 0.9, 2)
    assert g.update(True, 0.9, 3) is None and g.ai_exits == 2


def test_reentry_guard():
    gd = ReentryGuard(min_bars=5)
    assert gd.allowed(0)
    gd.record_exit(10)
    assert not gd.allowed(14) and gd.allowed(15)


# --- configuration ---------------------------------------------------------------------
def test_exit_threshold_must_exceed_entry_threshold():
    ExitConfig(ai_exit_threshold=0.8).check_against_entry(0.6)
    with pytest.raises(ValueError):
        ExitConfig(ai_exit_threshold=0.6).check_against_entry(0.6)


@pytest.mark.parametrize("bad", [{"take_profit": "magique"}, {"partial_fraction": 1.0}, {"ai_exit_threshold": 0},
                                 {"ai_confirmations": 0}, {"max_ai_exits_per_trade": 0}])
def test_invalid_config(bad):
    with pytest.raises(ValueError):
        ExitConfig.from_dict(bad)


def test_default_config_is_valid_and_demands_more_than_entry_default():
    ExitConfig.from_dict(None).check_against_entry(0.6)
