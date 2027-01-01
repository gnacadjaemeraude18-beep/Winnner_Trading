"""Winrate pondéré et entraînement : mêmes signaux et trades que le moteur, aucun regard vers le futur."""

import random
from datetime import datetime, timedelta, timezone

import pytest

from winner_trading import entrainement as ent
from winner_trading.data import Candle
from winner_trading.live.cassure import Reglages, detecter
from winner_trading.live.engine import EngineConfig
from winner_trading.live.run import run_replay
from winner_trading.risk import RiskLimits
from winner_trading.winrate import winrate


def marche(n, heures=1, graine=3):
    rng, prix, out = random.Random(graine), 2000.0, []
    for i in range(n):
        o, c = prix, prix + rng.gauss(0.05, 3)
        out.append(Candle(datetime(2010, 1, 1, tzinfo=timezone.utc) + timedelta(hours=heures * i), o,
                          max(o, c) + rng.random() * 2, min(o, c) - rng.random() * 2, c, 1.0))  # fmt: skip
        prix = c
    return out


# --- note -----------------------------------------------------------------------------------------
def test_winrate_compte_les_montants():
    w = winrate([3, -1, -1, -1])  # 1 trade gagné sur 4, mais autant gagné que perdu
    assert (w.gagnants, w.gains, w.pertes, w.pondere) == (1, 3, 3, 0.5)
    assert winrate([0.1] * 9 + [-9]).pondere < 0.1  # 90 % de réussite, et pourtant une règle perdante


def test_le_nombre_de_trades_compte():
    petit, grand = winrate([3, -1] * 2), winrate([3, -1] * 200)
    assert petit.pondere == grand.pondere == 0.75
    assert petit.prudent < 0.5 < grand.prudent < 0.75
    assert winrate([2, 2, 2]).prudent < winrate([3, -1] * 200).prudent


def test_winrate_sans_trade():
    assert winrate([]).prudent == winrate([0.0]).pondere == 0.0


# --- fidélité au moteur ---------------------------------------------------------------------------
@pytest.mark.parametrize("g", [Reglages(), Reglages(0.5, 3, 100, 6.0, True), Reglages(0.15, 2, 75, 1.0, True)])
def test_memes_signaux_que_le_moteur(g):
    cs = marche(1500)
    hist = ent.Historique(cs)
    attendu = [i for i in range(199, len(cs)) if detecter(cs[max(0, i - 254) : i + 1], hist.atr[i], g)]
    assert attendu and [i for i in hist.signaux(g) if i >= 199] == attendu


def test_memes_trades_que_le_replay():
    cs = marche(4000)
    limites = RiskLimits(0.03, max_daily_loss=9, max_weekly_loss=9, max_drawdown=9, max_exposure=1.0)
    r = run_replay(cs, EngineConfig(strategy="cassure"), 1_000_000.0, limits=limites)
    hist = ent.Historique(cs, ent.Frais(spread_part=0, glissement_part=0, nuit=False))
    signaux = [i for i in hist.signaux(Reglages()) if i >= 204]  # le moteur attend 205 bougies
    trades = hist.jouer(Reglages(), signaux)
    assert len(trades) == r["trades"] > 10
    for t, ref in zip(trades, r["closed"], strict=True):
        assert cs[t.sortie].time == ref["time"] and (t.r > 0) == (ref["pnl"] > 0)


# --- aucun regard vers le futur -------------------------------------------------------------------
def test_le_choix_ignore_l_annee_jouee_et_la_suite():
    a, b = Reglages(), Reglages(impacts=3)
    passe = {a: [ent.Trade(i, i, 2010, 3.0 if i % 3 else -1.0) for i in range(150)],
             b: [ent.Trade(i, i, 2010, 1.0 if i % 3 else -1.0) for i in range(150)]}  # fmt: skip
    futur = {a: passe[a] + [ent.Trade(200 + i, 200 + i, 2011, -1.0) for i in range(500)],
             b: passe[b] + [ent.Trade(200 + i, 200 + i, 2011, 9.0) for i in range(500)]}  # fmt: skip
    assert ent.entrainer(passe, 2011) == ent.entrainer(futur, 2011) == a
    assert ent.entrainer(futur, 2012) == b


def test_trade_encore_ouvert_au_nouvel_an_exclu():
    trades = {Reglages(): [ent.Trade(i, i + 50, 2010, 1.0) for i in range(100)]}
    assert ent.entrainer(trades, 2011, limite=150) == Reglages()
    assert ent.entrainer(trades, 2011, limite=149) is None  # 99 trades fermés : pas assez


# --- commande -------------------------------------------------------------------------------------
def ecrire(path, cs):
    path.write_text("time,open,high,low,close,volume\n" + "".join(
        f"{c.time:%Y-%m-%d %H:%M},{c.open},{c.high},{c.low},{c.close},1\n" for c in cs), encoding="utf-8")  # fmt: skip
    return str(path)


def test_commande_ne_retient_rien_sur_du_hasard(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ent, "GRILLE", [Reglages(), Reglages(objectif_r=1.0)])
    monkeypatch.setattr(ent, "TRADES_MIN", 10)
    data = ecrire(tmp_path / "x.csv", marche(12000, heures=6))  # 8 ans
    assert ent.run(["--data", data, "--premiere-annee", "2012"]) == 0
    out = capsys.readouterr().out
    assert "NON RETENU" in out and "note prudente" in out


def test_commande_historique_court_ou_absent(tmp_path, capsys):
    assert ent.run(["--data", str(tmp_path / "absent.csv")]) == 2
    assert ent.run(["--data", ecrire(tmp_path / "c.csv", marche(50))]) == 2
    assert ent.run(["--data", ecrire(tmp_path / "m.csv", marche(400))]) == 0
    assert "trop court" in capsys.readouterr().out.splitlines()[-1]
