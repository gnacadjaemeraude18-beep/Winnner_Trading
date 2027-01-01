"""Évolution : les candidates sont notées sur les seuls trades nouveaux, sans ordre ni changement de réglage."""

from datetime import date, datetime, timedelta, timezone

import pytest

from tests.test_entrainement import ecrire, marche
from winner_trading import evolution as evo
from winner_trading.data import Candle
from winner_trading.entrainement import Frais, Historique, Trade, ecart_par_blocs
from winner_trading.live import mt5
from winner_trading.live.engine import EngineConfig
from winner_trading.live.run import run_replay
from winner_trading.risk import RiskLimits


def test_tendance_memes_trades_que_le_replay():
    cs = marche(5000)
    limites = RiskLimits(0.03, max_daily_loss=9, max_weekly_loss=9, max_drawdown=9, max_exposure=1.0)
    r = run_replay(cs, EngineConfig(), 1_000_000.0, limits=limites)
    trades = Historique(cs, Frais(spread_part=0, glissement_part=0, nuit=False)).jouer_tendance()
    assert len(trades) == r["trades"] > 10
    for t, ref in zip(trades, r["closed"], strict=True):
        assert cs[t.sortie].time == ref["time"] and (t.r > 0) == (ref["pnl"] > 0)


def test_ecart_par_blocs():
    a, b = {m: [2.0, -1.0] for m in range(12)}, {m: [1.0, -1.0] for m in range(12)}
    milieu, bas, haut = ecart_par_blocs(a, b)
    assert bas <= milieu <= haut and milieu == pytest.approx(2 / 3 - 1 / 2)
    assert ecart_par_blocs({1: []}, {1: []}) == (0.0, 0.0, 0.0)


# --- comparaison ----------------------------------------------------------------------------------
DEBUT = date(2027, 1, 2)


class FauxHistorique:
    def __init__(self, n=3000):
        t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.candles = [Candle(t0 + timedelta(hours=6 * i), 1, 1, 1, 1, 1) for i in range(n)]
        self.depart = next(i for i, c in enumerate(self.candles) if c.time.date() >= DEBUT)


def fausse(nom, resultats, avant=()):
    def jouer(hist):
        d = hist.depart
        return [Trade(i, i, 2026, r) for i, r in enumerate(avant)] + [Trade(d + 4 * i, 0, 2027, r) for i, r in enumerate(resultats)]

    return evo.Candidate(nom, "", DEBUT, jouer)


def installer(monkeypatch, en_place, *candidates):
    monkeypatch.setattr(evo, "EN_PLACE", en_place)
    monkeypatch.setattr(evo, "CANDIDATES", candidates)


def test_trades_d_avant_le_depart_ignores(monkeypatch):
    installer(monkeypatch, fausse("base", [1, -1] * 60), fausse("x", [1, -1] * 60, avant=[50.0] * 90))
    _, x = evo.comparer(FauxHistorique())
    assert x.resultats == [1, -1] * 60 and not x.proposee


def test_seule_une_candidate_nettement_meilleure_est_proposee(monkeypatch):
    installer(monkeypatch, fausse("base", [1, -1] * 60), fausse("pareille", [1, -1.0] * 60), fausse("forte", [3, -1] * 60))
    bilans = evo.comparer(FauxHistorique())
    assert [(b.candidate.nom, b.proposee) for b in bilans] == [("base", False), ("forte", True), ("pareille", False)]
    out = evo.texte(FauxHistorique())
    assert "PROPOSITION : forte" in out and "À toi de décider" in out


def test_trop_peu_de_trades_jamais_proposee(monkeypatch):
    installer(monkeypatch, fausse("base", [1, -1] * 60), fausse("forte", [3, -1] * 49))  # 98 trades
    assert "Trop tôt" in evo.texte(FauxHistorique())
    installer(monkeypatch, fausse("base", [1, -1] * 10), fausse("forte", [3, -1] * 60))  # référence trop maigre
    assert "Trop tôt" in evo.texte(FauxHistorique())


def test_candidate_ajoutee_plus_tard_comparee_sur_la_meme_periode(monkeypatch):
    base = fausse("base", [-1] * 40 + [1] * 200)
    tard = evo.Candidate("tard", "", DEBUT + timedelta(days=40), fausse("", [-1] * 40 + [1] * 200).jouer)
    installer(monkeypatch, base, tard)
    _, b = evo.comparer(FauxHistorique())
    assert len(b.resultats) == 200 and b.ecart[0] == 0  # mêmes trades : aucun avantage dû à la date


# --- commande -------------------------------------------------------------------------------------
def test_commande_fichier(tmp_path, capsys):
    data = ecrire(tmp_path / "x.csv", marche(4000))  # à partir du 1er janvier 2010
    assert evo.run(["--data", data, "--depuis", "2010-02-01"]) == 0
    out = capsys.readouterr().out
    assert "cassure *" in out and "date choisie à la main" in out
    assert evo.run(["--data", data, "--depuis", "2010-01-03"]) == 2  # pas assez de bougies avant
    assert evo.run(["--data", data]) == 2  # fichier trop ancien pour la date de départ
    assert evo.run(["--data", str(tmp_path / "absent")]) == 2


def test_commande_mt5_ne_fait_que_lire(monkeypatch, capsys):
    demandes = []

    class Lecteur:  # toute autre méthode appelée (ordre, fermeture) ferait échouer le test
        def __init__(self, symbol):
            pass

        def candles(self, symbol, count):
            demandes.append(count)
            return [Candle(c.time.replace(year=2026) + timedelta(days=334), c.open, c.high, c.low, c.close, 1) for c in marche(900)]

    monkeypatch.setattr(mt5, "Mt5Broker", Lecteur)
    assert evo.run(["--broker", "mt5"]) == 0
    assert "Trop tôt" in capsys.readouterr().out and demandes[0] >= 250
