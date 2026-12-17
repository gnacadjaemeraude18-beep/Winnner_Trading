import json
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.llm import Analyst, FakeProvider, LLMError
from winner_trading.llm.advisor import ENTRY, POSITION, Advisor

NOW = datetime(2024, 1, 2, 10, tzinfo=timezone.utc)


def adv(direction="long", conf=0.7):
    return json.dumps({"direction": direction, "confiance": conf, "horizon": "court",
                       "raisonnement_court": "r", "facteurs_cles": [], "risques": []})


def make(responses, **kw):
    prov = FakeProvider(responses if callable(responses) else list(responses))
    return Advisor(Analyst(prov), **kw), prov


def test_same_context_is_served_from_cache():
    a, prov = make([adv()])
    first = a.advise("ctx", NOW)
    second = a.advise("ctx", NOW)
    assert first == second and len(prov.calls) == 1 and a.cache_hits == 1


def test_failures_are_not_cached():
    a, prov = make([LLMError("panne"), adv()])
    assert not a.advise("ctx", NOW).valid
    assert a.advise("ctx", NOW).valid  # on a réessayé
    assert len(prov.calls) == 2


def test_budget_blocks_entries_but_reserve_protects_positions():
    a, _ = make(lambda s, u: adv(), daily_budget=5, reserved_for_positions=2)
    for i in range(3):
        assert a.advise(f"e{i}", NOW, ENTRY).valid
    refused = a.advise("e3", NOW, ENTRY)
    assert not refused.valid and "budget" in refused.error and a.refused_budget == 1
    # la réserve reste utilisable pour surveiller les positions ouvertes
    assert a.advise("p0", NOW, POSITION).valid and a.advise("p1", NOW, POSITION).valid
    assert not a.advise("p2", NOW, POSITION).valid  # budget total épuisé


def test_budget_resets_next_day():
    a, _ = make(lambda s, u: adv(), daily_budget=1, reserved_for_positions=0)
    assert a.advise("a", NOW).valid
    assert not a.advise("b", NOW).valid
    assert a.advise("c", NOW + timedelta(days=1)).valid


def test_reserve_cannot_exceed_budget_and_purpose_checked():
    with pytest.raises(ValueError):
        make([], daily_budget=1, reserved_for_positions=2)
    a, _ = make([adv()])
    with pytest.raises(ValueError):
        a.advise("x", NOW, "autre")


def test_cost_estimate_from_tokens():
    a, _ = make([adv()], price_in_per_mtok=2.0, price_out_per_mtok=10.0)
    a.advise("x" * 4000, NOW)
    assert a.cost_estimate > 0
    assert a.cost_estimate == pytest.approx((a.analyst.input_tokens * 2 + a.analyst.output_tokens * 10) / 1e6)


def test_record_then_replay_without_calling_the_provider(tmp_path):
    rec, _ = make([adv("long"), adv("short", 0.9)])
    first = [rec.advise("c1", NOW), rec.advise("c2", NOW)]
    path = tmp_path / "rejeu.json"
    rec.save(path)

    replay, prov = make([], replay_only=True)
    assert replay.load(path) == 2
    assert [replay.advise("c1", NOW), replay.advise("c2", NOW)] == first
    assert prov.calls == []
    unknown = replay.advise("inconnu", NOW)
    assert not unknown.valid and "rejeu" in unknown.error and prov.calls == []


def test_replay_is_tied_to_prompt_version(tmp_path, monkeypatch):
    rec, _ = make([adv()])
    rec.advise("c", NOW)
    path = tmp_path / "r.json"
    rec.save(path)
    from winner_trading.llm import advisor as mod

    monkeypatch.setattr(mod, "PROMPT_VERSION", "analyste-v2")
    monkeypatch.setattr(mod.cache_key, "__defaults__", ("analyste-v2",))
    replay, _ = make([], replay_only=True)
    replay.load(path)
    assert not replay.advise("c", NOW).valid  # nouvelle version de prompt : il faut réévaluer


def test_total_budget_caps_real_calls_for_the_whole_run():
    a, prov = make(lambda s, u: adv(), daily_budget=10**6, reserved_for_positions=0, total_budget=3)
    results = [a.advise(f"c{i}", NOW + timedelta(days=i)) for i in range(5)]  # un jour différent à chaque fois
    assert [r.valid for r in results] == [True, True, True, False, False]
    assert len(prov.calls) == 3 and a.calls_made == 3 and a.refused_budget == 2
    assert "budget total" in results[-1].error
    assert a.advise("c0", NOW).valid  # un contexte déjà payé reste servi par le cache


def test_cache_and_replay_do_not_count_against_total_budget():
    a, _ = make(lambda s, u: adv(), total_budget=1)
    a.advise("x", NOW)
    for _ in range(5):
        assert a.advise("x", NOW).valid
    assert a.calls_made == 1
