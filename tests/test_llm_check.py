import json

from winner_trading.__main__ import main
from winner_trading.llm import FakeProvider, LLMError
from winner_trading.llm_check import run


class Out(list):
    def __call__(self, line):
        self.append(line)

    @property
    def text(self):
        return "\n".join(self)


def adv(direction="long", conf=0.7):
    return json.dumps({"direction": direction, "confiance": conf, "horizon": "court", "raisonnement_court": "r",
                       "facteurs_cles": [], "risques": []})


def varied(system, user):
    d = json.loads(user)
    return adv("long" if (d["indicateurs"]["rsi14"] or 50) > 50 else "neutre")


def test_good_model_is_usable():
    out = Out()
    code = run(["--samples", "6"], provider_factory=lambda m: FakeProvider(varied), out=out)
    assert code == 0 and "utilisable" in out.text and "réponses au format exact" in out.text
    assert "Vitesse" in out.text and "Directions" in out.text


def test_model_that_breaks_the_format_is_not_usable():
    out = Out()
    code = run(["--samples", "6"], provider_factory=lambda m: FakeProvider(lambda s, u: '{"direction": "acheter"}'), out=out)
    assert code == 3 and "NON FIABLE" in out.text and "format" in out.text


def test_model_that_always_says_the_same_thing_is_flagged():
    out = Out()
    code = run(["--samples", "6"], provider_factory=lambda m: FakeProvider(lambda s, u: adv("long")), out=out)
    assert code == 3 and "toujours la même direction" in out.text


def test_unreachable_model_is_not_usable_and_explains_why():
    out = Out()
    code = run(["--samples", "4"], provider_factory=lambda m: FakeProvider(lambda s, u: LLMError("Ollama indisponible")), out=out)
    assert code == 3 and "Échec" in out.text and "Ollama indisponible" in out.text


def test_bad_parameters():
    out = Out()
    assert run(["--samples", "0"], provider_factory=lambda m: FakeProvider([]), out=out) == 1


def test_main_dispatch_reports_an_unreachable_server_cleanly(capsys):
    # aucun serveur Ollama ici : doit échouer proprement, sans trace d'erreur
    assert main(["llm-check", "--url", "http://127.0.0.1:9", "--timeout", "2", "--samples", "2"]) == 3
    assert "NON FIABLE" in capsys.readouterr().out
