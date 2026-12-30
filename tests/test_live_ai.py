"""L'IA ne peut que réduire ou bloquer une entrée ; sans elle ou en cas d'erreur, règle seule."""
import json

import pytest

from winner_trading.live.ai import Advice, Policy
from winner_trading.live.cli_live import load_advisor
from winner_trading.live.engine import EngineConfig, Journal, LiveEngine
from winner_trading.live.sim import SimBroker

from .test_live import candles


class Fake:
    def __init__(self, advice):
        self.advice, self.calls = advice, 0

    def advise(self, cs):
        self.calls += 1
        if isinstance(self.advice, Exception):
            raise self.advice
        return self.advice


class SpyBroker(SimBroker):
    def __init__(self, *a):
        super().__init__(*a)
        self.orders = []

    def send_order(self, req):
        self.orders.append(req)
        return super().send_order(req)


def orders(advisor, cs=None, journal=None, applies=True):
    broker = SpyBroker(50_000.0)
    engine = LiveEngine(broker, EngineConfig(), kill_file=None, advisor=advisor, journal=journal, ai_applies=applies)
    for c in cs or candles(320):
        broker.feed(c)
        engine.step()
    return broker.orders, engine


def test_reduit_la_taille_sans_toucher_au_stop():
    base, _ = orders(None)
    half, _ = orders(Fake(Advice(0.5)))
    assert base and half[0].lots == pytest.approx(base[0].lots * 0.5, abs=0.01)
    assert half[0].lots < base[0].lots
    assert half[0].stop == base[0].stop is not None


def test_bloque_l_entree():
    ai = Fake(Advice(block=True))
    sent, _ = orders(ai)
    assert sent == [] and ai.calls > 0


@pytest.mark.parametrize(
    "bad", [RuntimeError("panne"), None, Advice(2.0), Advice(0.0), Advice(-1.0), Advice(float("nan")), Advice("x")]
)
def test_erreur_ou_avis_invalide_revient_a_la_regle_seule(bad, tmp_path):
    base, _ = orders(None)
    path = tmp_path / "j.jsonl"
    got, _ = orders(Fake(bad), journal=Journal(path))
    assert got == base
    events = [json.loads(line)["evenement"] for line in path.read_text(encoding="utf-8").splitlines()]
    assert "ia_indisponible" in events


def test_reduire_ne_revient_jamais_a_bloquer():
    assert orders(Fake(Advice(0.0001)))[0][0].lots == 0.01


@pytest.mark.parametrize("advice", [Advice(block=True), Advice(0.5)])
def test_par_defaut_l_avis_est_note_et_l_ordre_part_inchange(advice, tmp_path):
    path = tmp_path / "j.jsonl"
    got, _ = orders(Fake(advice), journal=Journal(path), applies=False)
    assert got == orders(None)[0] != []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    [avis] = [x for x in lines if x["evenement"] == "ia_avis"]
    assert avis["applique"] is False and (avis["bloque"], avis["facteur"]) == (advice.block, advice.factor)
    assert LiveEngine(SimBroker(), kill_file=None).ai_applies is False


def test_l_ia_ne_contourne_pas_un_refus_du_moteur_de_risque():
    ai = Fake(Advice(0.5))
    broker = SpyBroker(50_000.0)
    engine = LiveEngine(broker, EngineConfig(), kill_file=None, advisor=ai, ai_applies=True)
    engine.peak = 100_000.0  # repli de 50 % : entrées interdites
    for c in candles(320):
        broker.feed(c)
        engine.step()
    assert broker.orders == [] and ai.calls == 0


def test_un_blocage_de_l_ia_n_empeche_pas_l_arret_sur_perte():
    broker = SpyBroker(50_000.0)
    engine = LiveEngine(broker, EngineConfig(), kill_file=None, advisor=Fake(Advice(block=True)), ai_applies=True)
    engine.peak = 100_000.0
    for c in candles(320):
        broker.feed(c)
        engine.step()
    assert engine.risk.halted


def test_l_ia_n_est_pas_consultee_position_ouverte():
    ai = Fake(Advice())
    sent, _ = orders(ai)
    assert ai.calls == len(sent) == 1


def test_politique():
    p = Policy(reduce_above=1.0, block_above=2.0)
    assert p.advice(0.5) == Advice(1.0, False, p.advice(0.5).reason)
    assert p.advice(1.5).factor == 0.5 and not p.advice(1.5).block
    assert p.advice(2.5).block
    assert Policy().neutral and Policy().advice(99.0).factor == 1.0
    with pytest.raises(ValueError):
        p.advice(float("nan"))
    with pytest.raises(ValueError):
        Policy(factor=1.5)


def test_modele_absent_ou_abime_donne_la_regle_seule(tmp_path, capsys):
    bad = tmp_path / "m.json"
    bad.write_text("{pas du json")
    assert load_advisor(None) is None
    assert load_advisor(str(bad)) is None
    assert load_advisor(str(tmp_path / "absent.json")) is None
    assert capsys.readouterr().out.count("règle seule") == 3
