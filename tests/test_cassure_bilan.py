"""Stratégie de cassure, carnet des trades (stop et objectif compris) et bilan des pertes."""

import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from winner_trading import bilan
from winner_trading.data import Candle
from winner_trading.live import cli_live
from winner_trading.live.cassure import detecter
from winner_trading.live.engine import EngineConfig, Journal, LiveEngine
from winner_trading.live.mt5 import Mt5Broker
from winner_trading.live.protocol import OrderRequest
from winner_trading.live.sim import SimBroker

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
SOMMETS = (230, 245)


def bougie(i, close, high=None, low=None):
    return Candle(T0 + timedelta(hours=i), close, high or close + 1, low or close - 1, close, 100.0)


def marche(n=261, sommets=SOMMETS, cassure=2006.0):
    """Hausse lente jusqu'à 2000, deux sommets à 2004, puis une clôture au-dessus à la dernière bougie."""
    # hauts en légère baisse sur le plateau : aucun autre sommet que ceux voulus
    cs = [bougie(i, c := 1950 + min(i, 200) * 0.25, high=2004.0 if i in sommets else c + 1 - i * 0.001) for i in range(n - 1)]
    return [*cs, bougie(n - 1, cassure)]


def moteur(tmp_path, **kw):
    broker = SimBroker(100_000.0)
    journal = Journal(tmp_path / "j.jsonl")
    return broker, LiveEngine(broker, EngineConfig(strategy="cassure", **kw), journal=journal, kill_file=tmp_path / "KILL")


def avancer(broker, engine, cs):
    for c in cs:
        broker.feed(c)
        engine.step()


def lignes(tmp_path, nom):
    texte = (tmp_path / "j.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in texte.splitlines() if f'"{nom}"' in x]


# --- signal ---------------------------------------------------------------------------------------
def test_cassure_detectee():
    s = detecter(marche(), atr=2.0)
    assert s and s.niveau == 2004.0 and s.impacts == 2 and s.stop < 2001


@pytest.mark.parametrize("cs", [
    marche(sommets=(230,)),  # un seul impact
    marche(cassure=2003.5),  # clôture sous le niveau
    marche()[:-1],  # avant la cassure
    marche(sommets=(230, 258)),  # second sommet trop récent pour être confirmé
])  # fmt: skip
def test_pas_de_cassure(cs):
    assert detecter(cs, atr=2.0) is None


def test_niveau_deja_franchi_ne_compte_plus():
    cs = marche()
    cs[238] = bougie(238, 2005.0)
    assert detecter(cs, atr=2.0) is None


# --- moteur et carnet -----------------------------------------------------------------------------
def test_objectif_atteint_est_note(tmp_path):
    broker, engine = moteur(tmp_path)
    avancer(broker, engine, [*marche(), bougie(261, 2006), bougie(262, 2007)])
    pos = broker.positions("XAUUSD")[0]
    assert pos.client_id.startswith("cass-")
    assert pos.take_profit == pytest.approx(2006 + 3 * (2006 - pos.stop), abs=0.03)
    avancer(broker, engine, [bougie(263, 2030)])
    (t,) = lignes(tmp_path, "trade_ferme")
    assert t["cause"] == "objectif" and t["sortie"] == pos.take_profit and 2.5 < t["resultat_r"] < 3.1
    assert t["contexte"]["impacts"] == 2 and t["strategie"] == "cassure" and t["pnl"] > 0


def test_stop_touche_est_note_avec_le_meilleur_moment(tmp_path):
    broker, engine = moteur(tmp_path)
    avancer(broker, engine, [*marche(), bougie(261, 2006), bougie(262, 2010), bougie(263, 1990)])
    (t,) = lignes(tmp_path, "trade_ferme")
    assert t["cause"] == "stop" and t["resultat_r"] < -1 and t["gain_max_r"] > 0.5
    assert engine.suivi.ouverts == {}


def test_position_de_cassure_jamais_geree_par_la_tendance(tmp_path):
    """Changer de stratégie avec une position ouverte ne déplace ni son stop ni son objectif."""
    broker, engine = moteur(tmp_path)
    avancer(broker, engine, [*marche(), bougie(261, 2006)])
    avant = broker.positions("XAUUSD")
    autre = LiveEngine(broker, EngineConfig(), journal=Journal(None), kill_file=None)
    avancer(broker, autre, [bougie(262, 2012), bougie(263, 2008)])
    assert broker.positions("XAUUSD") == avant


def test_reprise_apres_redemarrage(tmp_path):
    broker, engine = moteur(tmp_path)
    avancer(broker, engine, [*marche(), bougie(261, 2006)])
    with open(tmp_path / "j.jsonl", "a", encoding="utf-8") as f:
        f.write('{"evenement": "trade_fer\n')  # ligne coupée par un arrêt brutal
    neuf = LiveEngine(broker, engine.cfg, journal=engine.journal, kill_file=None)
    assert neuf.suivi.reprendre() == 1
    avancer(broker, neuf, [bougie(262, 1990)])
    assert [t["cause"] for t in lignes(tmp_path, "trade_ferme")] == ["stop"]
    assert neuf.suivi.reprendre() == 0


def test_panne_du_carnet_n_arrete_pas_le_moteur(tmp_path):
    broker, engine = moteur(tmp_path)
    avancer(broker, engine, [*marche(), bougie(261, 2006)])

    def panne(*_):
        raise RuntimeError("historique indisponible")

    ok, broker.closure = broker.closure, panne
    avancer(broker, engine, [bougie(262, 1990)])
    assert lignes(tmp_path, "trade_ferme") == []
    broker.closure = ok  # l'historique revient : le trade est noté avec du retard, pas perdu
    avancer(broker, engine, [bougie(263, 1990)])
    assert len(lignes(tmp_path, "trade_ferme")) == 1


def test_strategie_inconnue_refusee():
    with pytest.raises(ValueError):
        EngineConfig(strategy="martingale")


# --- MT5 (faux module) ----------------------------------------------------------------------------
@pytest.fixture
def mt5(monkeypatch):
    envois = []
    pos = SimpleNamespace(ticket=7, symbol="XAUUSD", type=0, volume=0.01, sl=1990.0, tp=2030.0, price_open=2000.0,
                          time=0, comment="cass-x", magic=20260101)  # fmt: skip

    def send(r):
        envois.append(r)
        return SimpleNamespace(retcode=10009, comment="", order=7, price=2000.0)

    def deal(entry, price, reason, t, profit=0.0):
        return SimpleNamespace(entry=entry, price=price, reason=reason, time=t, volume=0.01, profit=profit,
                               commission=-0.1, swap=-0.2, fee=0.0)  # fmt: skip

    fake = SimpleNamespace(
        ACCOUNT_TRADE_MODE_DEMO=0, TRADE_ACTION_DEAL=1, TRADE_ACTION_SLTP=6, ORDER_TYPE_BUY=0, POSITION_TYPE_BUY=0,
        ORDER_TIME_GTC=0, TRADE_RETCODE_DONE=10009, ORDER_FILLING_IOC=1, DEAL_ENTRY_IN=0, DEAL_ENTRY_OUT=1,
        DEAL_ENTRY_OUT_BY=3, DEAL_REASON_EXPERT=3, DEAL_REASON_SL=4, DEAL_REASON_TP=5, DEAL_REASON_SO=6,
        initialize=lambda: True, last_error=lambda: (1, ""), symbol_select=lambda *_: True, order_send=send,
        account_info=lambda: SimpleNamespace(login=1, trade_mode=0), positions_get=lambda symbol: (pos,),
        symbol_info=lambda _: SimpleNamespace(filling_mode=2),
        symbol_info_tick=lambda _: SimpleNamespace(bid=1999.7, ask=2000.0),
        history_deals_get=lambda position: (deal(0, 2000.0, 3, 100), deal(1, 1989.5, 4, 7300, -10.5)),
        envois=envois, deal=deal,
    )  # fmt: skip
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake)
    return fake


def test_mt5_envoie_et_conserve_l_objectif(mt5):
    b = Mt5Broker()
    assert b.send_order(OrderRequest("n", "XAUUSD", "buy", 0.01, 1990.0, 2030.0)).status == "filled"
    assert b.modify_stop(7, 1995.0)
    assert [r["tp"] for r in mt5.envois] == [2030.0, 2030.0]


def test_mt5_lit_la_sortie_au_stop(mt5):
    c = Mt5Broker().closure(7, "cass-x")
    assert (c.entry, c.price, c.cause, c.time.timestamp()) == (2000.0, 1989.5, "stop", 7300)
    assert c.pnl == pytest.approx(-11.1)


@pytest.mark.parametrize("historique", [None, (), "ouverte"])
def test_mt5_sortie_introuvable_n_est_jamais_inventee(mt5, historique):
    mt5.history_deals_get = lambda position: (mt5.deal(0, 2000.0, 3, 100),) if historique == "ouverte" else historique
    assert Mt5Broker().closure(7, "cass-x") is None


# --- bilan ----------------------------------------------------------------------------------------
def trade(r, heure=8, gain_max=None, i=0):
    return {"evenement": "trade_ferme", "id": str(i), "strategie": "cassure", "bougie": "2024-01-01T08:00:00",
            "cause": "stop" if r < 0 else "objectif", "motif": "", "pnl": r * 10, "resultat_r": r,
            "gain_max_r": max(r, 0.2) if gain_max is None else gain_max,
            "contexte": {"heure": heure, "stop_atr": 1 + i % 5, "impacts": 2}}  # fmt: skip


def test_bilan_attend_100_trades():
    out = bilan.texte("cassure", [trade(-1, i=i) for i in range(40)], [])
    assert "Trop tôt pour juger : 40 trades" in out and "aucune faiblesse" not in out


def test_bilan_trouve_une_vraie_faiblesse_seulement():
    sain = [trade(3 if i % 3 == 0 else -1, heure=8, i=i) for i in range(120)]
    assert bilan.pistes(sain) == []
    (p,) = bilan.pistes(sain + [trade(-1, heure=20, i=i) for i in range(60)])
    assert "18 h et 24 h" in p


def test_types_de_perte():
    types = [bilan.type_de_perte(trade(-1, gain_max=g)).split(" (")[0] for g in (0.1, 1.0, 2.0)]
    assert types == ["jamais parti dans le bon sens", "parti puis revenu", "gros gain rendu"]


def test_commandes_replay_puis_bilan(tmp_path, capsys):
    data, journal = tmp_path / "x.csv", tmp_path / "r.jsonl"
    cs = [*marche(), bougie(261, 2006), bougie(262, 1990)]
    data.write_text("time,open,high,low,close,volume\n" + "".join(
        f"{c.time:%Y-%m-%d %H:%M},{c.open},{c.high},{c.low},{c.close},1\n" for c in cs), encoding="utf-8")  # fmt: skip
    cmd = ["--broker", "replay", "--data", str(data), "--strategie", "cassure", "--equity", "100000", "--journal", str(journal)]
    assert cli_live.run(cmd) == 0
    assert cli_live.run(cmd) == 2  # ne mélange pas deux replays
    assert bilan.run(["--journal", str(journal), "--reference", str(journal)]) == 0
    assert "1 trade fermé" in capsys.readouterr().out
    assert bilan.run(["--journal", str(tmp_path / "absent")]) == 2
    assert cli_live.run(["--broker", "mt5", "--sans-arret-pertes"]) == 2
