import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.__main__ import main
from winner_trading.cli_compare import CliError, parse_strategy, run
from winner_trading.llm import FakeProvider, LLMError

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def write_csv(path, n=400):
    lines = ["time,open,high,low,close,volume"]
    for i in range(n):
        p = 2000 + 40 * math.sin(i / 9) + i * 0.3
        t = (T0 + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"{t},{p:.2f},{p + 2:.2f},{p - 2:.2f},{p + 0.5:.2f},100")
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


def answer(direction="long", conf=0.8):
    return json.dumps({"direction": direction, "confiance": conf, "horizon": "court", "raisonnement_court": "r",
                       "facteurs_cles": [], "risques": []})


class Out(list):
    def __call__(self, line):
        self.append(line)

    @property
    def text(self):
        return "\n".join(self)


@pytest.fixture
def csv_file(tmp_path):
    return write_csv(tmp_path / "xauusd.csv")


def test_dry_run_estimates_without_any_call_or_key(csv_file, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    out = Out()
    code = run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--dry-run", "--model", "claude-sonnet-5-5"], out=out)
    assert code == 0 and "Estimation" in out.text and "appels" in out.text and "$" in out.text
    assert "Rendement net" not in out.text  # rien n'a été exécuté pour de vrai


def test_dry_run_with_unknown_model_asks_for_prices(csv_file):
    out = Out()
    assert run(["--csv", csv_file, "--dry-run", "--model", "autre"], out=out) == 0
    assert "coût inconnu" in out.text


def test_real_provider_requires_max_calls_and_confirmation(csv_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    out = Out()
    assert run(["--csv", csv_file, "--provider", "anthropic"], out=out) == 2
    assert "--max-calls et --yes sont obligatoires" in out.text
    assert run(["--csv", csv_file, "--provider", "anthropic", "--max-calls", "50"], out=Out()) == 2  # pas de --yes


def test_refuses_when_estimate_exceeds_the_cap(csv_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    called = []
    out = Out()
    code = run(["--csv", csv_file, "--provider", "anthropic", "--max-calls", "1", "--yes", "--strategy", "sma_cross:5,20"],
               provider_factory=lambda m, e: called.append(m) or FakeProvider([]), out=out)
    assert code == 2 and "dépasse --max-calls" in out.text and called == []  # le fournisseur n'est même pas créé


def test_refuses_without_api_key(csv_file, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY_FILE", raising=False)
    out = Out()
    code = run(["--csv", csv_file, "--provider", "anthropic", "--max-calls", "100000", "--yes", "--strategy", "sma_cross:5,20"], out=out)
    assert code == 2 and "ANTHROPIC_API_KEY est absente" in out.text


def test_full_run_records_answers_then_replays_for_free(csv_file, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    rec, result = tmp_path / "avis.json", tmp_path / "res.json"
    base = ["--csv", csv_file, "--strategy", "sma_cross:5,20", "--record", str(rec), "--out", str(result)]
    out = Out()
    code = run(base + ["--provider", "anthropic", "--max-calls", "100000", "--yes"],
               provider_factory=lambda m, e: FakeProvider(lambda s, u: answer()), out=out)
    assert code == 0 and rec.exists()
    assert "Acheter et garder" in out.text and "hybride_complet" in out.text and "Rappel" in out.text
    first = json.loads(result.read_text(encoding="utf-8"))
    assert first["meta"]["statut"] == "ok" and first["meta"]["appels_reels"] > 0 and not first["meta"]["jeu_de_test_final"]

    out2 = Out()  # rejeu : mêmes résultats, aucun appel
    assert run(base + ["--provider", "replay"], out=out2) == 0
    second = json.loads(result.read_text(encoding="utf-8"))
    assert second["meta"]["appels_reels"] == 0
    assert second["metrics"] == first["metrics"]


def test_replay_with_missing_answers_is_declared_invalid(csv_file, tmp_path):
    rec = tmp_path / "vide.json"
    rec.write_text("{}", encoding="utf-8")
    out = Out()
    code = run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--provider", "replay", "--record", str(rec)], out=out)
    assert code == 3 and "RÉSULTAT INVALIDE" in out.text


def test_replay_needs_an_existing_record(csv_file, tmp_path):
    out = Out()
    assert run(["--csv", csv_file, "--provider", "replay"], out=out) == 1
    assert "replay exige" in out.text


def _real_run(csv_file, monkeypatch, responder, out):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    return run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--provider", "anthropic", "--max-calls", "100000",
                "--yes"], provider_factory=lambda m, e: FakeProvider(responder), out=out)


def test_an_ai_that_fails_everywhere_gives_an_invalid_result(csv_file, monkeypatch):
    out = Out()
    code = _real_run(csv_file, monkeypatch, lambda s, u: LLMError("panne"), out)
    assert code == 3 and "RÉSULTAT INVALIDE" in out.text and "en échec" in out.text


def test_occasional_failures_are_flagged_as_unreliable(csv_file, monkeypatch):
    n = {"i": 0}

    def flaky(s, u):
        n["i"] += 1
        return LLMError("panne") if n["i"] % 10 == 0 else answer()

    out = Out()
    assert _real_run(csv_file, monkeypatch, flaky, out) == 0
    assert "peu fiable" in out.text


def test_exhausted_total_budget_makes_the_result_invalid(csv_file):
    from argparse import Namespace

    from winner_trading.cli_compare import _report, backtest_kwargs, load_series
    from winner_trading.compare import compare_modes
    from winner_trading.llm import Analyst
    from winner_trading.llm.advisor import Advisor

    series = load_series(csv_file, 3600, 0.0, lambda _: None)
    adv = Advisor(Analyst(FakeProvider(lambda s, u: answer())), daily_budget=10**9, reserved_for_positions=0,
                  total_budget=2)
    strat = parse_strategy("sma_cross:5,20")
    comp = compare_modes(series, strat, adv, **backtest_kwargs({}), trade_from=60)
    out = Out()
    args = Namespace(out=None, csv="x.csv", strategy="sma_cross:5,20", provider="anthropic", final_test=False)
    assert _report(args, comp, adv, series, strat, "m", out) == 3
    assert "budget épuisé" in out.text and adv.refused_budget > 0


def test_final_test_flag_warns_loudly(csv_file, tmp_path):
    out = Out()
    run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--final-test", "--dry-run"], out=out)
    assert "JEU DE TEST FINAL" in out.text


def test_bad_inputs_give_clean_errors(tmp_path):
    out = Out()
    assert run(["--csv", str(tmp_path / "absent.csv"), "--dry-run"], out=out) == 1 and "CSV" in out.text
    short = write_csv(tmp_path / "court.csv", n=30)
    out = Out()
    assert run(["--csv", short, "--dry-run"], out=out) == 1 and "trop peu de bougies" in out.text
    with pytest.raises(CliError) as e:
        parse_strategy("magie:1")
    assert "inconnue" in str(e.value)
    with pytest.raises(CliError):
        parse_strategy("sma_cross:50,20")  # fast >= slow


def test_main_dispatches_the_compare_subcommand(csv_file, capsys):
    assert main(["compare", "--csv", csv_file, "--strategy", "sma_cross:5,20", "--dry-run"]) == 0
    assert "Estimation" in capsys.readouterr().out


def test_ollama_provider_is_free_needs_no_key_and_no_confirmation(csv_file, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    out = Out()
    code = run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--provider", "ollama"],
               provider_factory=lambda m, e: FakeProvider(lambda s, u: answer()), out=out)
    assert code == 0 and "coût 0 $" in out.text and "Rendement net" in out.text


def test_ollama_dry_run_estimates_time_not_money(csv_file):
    out = Out()
    assert run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--provider", "ollama", "--dry-run",
                "--seconds-per-call", "60"], out=out) == 0
    assert "durée" in out.text and "60 s par appel" in out.text and "coût 0 $" in out.text


def test_ollama_still_respects_an_optional_call_cap(csv_file):
    out = Out()
    assert run(["--csv", csv_file, "--strategy", "sma_cross:5,20", "--provider", "ollama", "--max-calls", "1"],
               provider_factory=lambda m, e: FakeProvider([]), out=out) == 2
    assert "dépasse --max-calls" in out.text
