import pytest

from winner_trading.decider import CLOSE, NONE, OPEN, DecisionConfig, decide
from winner_trading.llm.schema import Advice, neutral
from winner_trading.strategies import Signal

BUY, HOLD, SELL = Signal.BUY, Signal.HOLD, Signal.SELL


def ai(direction, conf):
    return Advice(direction, conf, "court", "r")


CFG = DecisionConfig(confidence_threshold=0.6, reduced_size=0.5)


def test_agreement_gives_full_size():
    d = decide(BUY, ai("long", 0.8), CFG)
    assert (d.action, d.size_factor, d.case) == (OPEN, 1.0, "accord")


@pytest.mark.parametrize("advice", [ai("long", 0.4), ai("neutre", 0.9), ai("short", 0.3)])
def test_doubt_gives_reduced_size(advice):
    d = decide(BUY, advice, CFG)
    assert (d.action, d.size_factor, d.case) == (OPEN, 0.5, "doute")


def test_confident_disagreement_means_no_trade():
    d = decide(BUY, ai("short", 0.9), CFG)
    assert (d.action, d.size_factor, d.case) == (NONE, 0.0, "desaccord")


def test_major_event_pauses_even_when_everyone_agrees():
    d = decide(BUY, ai("long", 0.95), CFG, major_event=True)
    assert d.action == NONE and d.case == "pause"


@pytest.mark.parametrize("advice", [None, neutral("panne"), neutral("budget")])
def test_unusable_ai_means_no_new_position(advice):
    d = decide(BUY, advice, CFG)
    assert d.action == NONE and d.case == "ia_indisponible"


def test_ai_alone_never_creates_a_trade():
    for advice in (ai("long", 1.0), ai("short", 1.0)):
        assert decide(HOLD, advice, CFG).action == NONE


def test_ai_never_blocks_a_close():
    for advice in (ai("long", 1.0), ai("short", 1.0), neutral("panne"), None):
        d = decide(SELL, advice, CFG, has_position=True)
        assert d.action == CLOSE
    assert decide(SELL, ai("long", 1.0), CFG, has_position=False).action == NONE


def test_no_second_position():
    assert decide(BUY, ai("long", 0.9), CFG, has_position=True).action == NONE


def test_decision_records_both_opinions():
    d = decide(BUY, ai("long", 0.8), CFG)
    assert d.bot_signal == "BUY" and d.ai_direction == "long" and d.ai_confidence == 0.8 and d.reason


def test_config_validation_and_from_dict():
    assert DecisionConfig.from_dict({"confidence_threshold": 0.7}).confidence_threshold == 0.7
    assert DecisionConfig.from_dict(None).reduced_size == 0.5
    for bad in ({"confidence_threshold": 0}, {"confidence_threshold": 1.2}, {"reduced_size": 1.0}, {"reduced_size": 0}):
        with pytest.raises(ValueError):
            DecisionConfig.from_dict(bad)


def test_threshold_boundary_counts_as_agreement():
    assert decide(BUY, ai("long", 0.6), CFG).case == "accord"
