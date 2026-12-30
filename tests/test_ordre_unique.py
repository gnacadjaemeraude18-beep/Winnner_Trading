"""Test unique : déroulé complet et échecs, avec le broker simulé puis un faux module MetaTrader5."""

import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from winner_trading.data import Candle
from winner_trading.live import cli_live
from winner_trading.live.mt5 import Mt5Broker, Mt5Error
from winner_trading.live.ordre_unique import run_test_unique
from winner_trading.live.protocol import OrderRequest, OrderResult
from winner_trading.live.sim import SimBroker

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Sim(SimBroker):
    """Broker simulé dont le temps avance quand le test attend."""

    def __init__(self):
        super().__init__()
        self.sent, self.n = [], 0
        self.tick()

    def tick(self, _seconds=0):
        self.feed(Candle(T0 + timedelta(hours=self.n), 4000.0, 4001.0, 3999.0, 4000.0, 1.0))
        self.n += 1

    def send_order(self, req):
        self.sent.append(req)
        return super().send_order(req)


def launch(broker, tmp_path):
    return run_test_unique(broker, "XAUUSD", kill_file=tmp_path / "KILL", wait=broker.tick)


def test_deroule_complet(tmp_path, capsys):
    b = Sim()
    assert launch(b, tmp_path) == 0
    out = capsys.readouterr().out
    assert [(r.lots, r.stop) for r in b.sent] == [(0.01, 3960.0)]
    assert b.positions("XAUUSD") == [] and len(b.closed) == 1
    assert "3970.0" in out and out.count("Réponse du courtier") == 3 and "TEST RÉUSSI" in out


def test_kill_present_aucun_ordre(tmp_path, capsys):
    (tmp_path / "KILL").touch()
    b = Sim()
    assert launch(b, tmp_path) == 1
    assert b.sent == [] and "Aucun ordre envoyé" in capsys.readouterr().out


def test_compte_reel_ou_position_existante_refuses(tmp_path):
    b = Sim()
    b.account = lambda: replace(SimBroker.account(b), demo=False)
    assert launch(b, tmp_path) == 1 and b.sent == []
    b = Sim()
    SimBroker.send_order(b, OrderRequest("autre", "XAUUSD", "buy", 0.01, 3900.0))
    b.tick()
    assert launch(b, tmp_path) == 1 and b.sent == []
    assert len(b.positions("XAUUSD")) == 1  # la position existante n'est pas touchée


def test_kill_pendant_le_test_ferme(tmp_path, capsys):
    b = Sim()

    def tick(_):
        (tmp_path / "KILL").touch()
        b.tick()

    assert run_test_unique(b, "XAUUSD", kill_file=tmp_path / "KILL", wait=tick) == 1
    out = capsys.readouterr().out
    assert b.positions("XAUUSD") == [] and len(b.closed) == 1
    assert "KILL détecté" in out and "[2/3]" not in out


@pytest.mark.parametrize("effect", [False, RuntimeError("panne"), KeyboardInterrupt()])
def test_echec_de_modification_ferme_quand_meme(tmp_path, capsys, effect):
    b = Sim()

    def modify(*_):
        if isinstance(effect, BaseException):
            raise effect
        return effect

    b.modify_stop = modify
    assert launch(b, tmp_path) == 1
    assert b.positions("XAUUSD") == [] and len(b.closed) == 1
    assert "TEST ÉCHOUÉ" in capsys.readouterr().out


def test_ouverture_annoncee_refusee_mais_executee_est_fermee(tmp_path):
    b = Sim()

    def send(req):
        SimBroker.send_order(b, req)
        return OrderResult(req.client_id, "rejected", reason="aucune réponse")

    b.send_order = send
    assert launch(b, tmp_path) == 1
    assert b.positions("XAUUSD") == [] and len(b.closed) == 1


def test_ctrl_c_avant_que_la_position_apparaisse(tmp_path):
    b, calls = Sim(), []

    def wait(_):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        b.tick()

    assert run_test_unique(b, "XAUUSD", kill_file=tmp_path / "KILL", wait=wait) == 1
    assert b.positions("XAUUSD") == [] and len(b.closed) == 1


def test_fermeture_refusee_garde_le_stop(tmp_path, capsys):
    b = Sim()
    b.close = lambda _t, cid: OrderResult(cid, "rejected", reason="refus")
    assert launch(b, tmp_path) == 1
    out = capsys.readouterr().out
    assert b.positions("XAUUSD")[0].stop == 3970.0
    assert "ENCORE OUVERTE, protégée par son stop à 3970.0" in out and out.count("rejected") == 3


def test_lecture_impossible_n_annonce_jamais_ferme(tmp_path, capsys):
    b = Sim()

    def close(_t, cid):
        def broken(_symbol):
            raise RuntimeError("connexion perdue")

        b.all_positions = broken
        return OrderResult(cid, "filled")

    b.close = close
    assert launch(b, tmp_path) == 1
    out = capsys.readouterr().out
    assert "ÉTAT INCONNU" in out and "Aucune position" not in out


# --- adaptateur MT5 avec un faux terminal ---------------------------------------------------------
class FakeMt5:
    """Imite les appels utilisés du paquet MetaTrader5. Ne remplace pas l'essai sur un vrai terminal."""

    ACCOUNT_TRADE_MODE_DEMO, TRADE_ACTION_DEAL, TRADE_ACTION_SLTP = 0, 1, 6
    ORDER_TYPE_BUY = POSITION_TYPE_BUY = 0
    ORDER_TYPE_SELL, ORDER_TIME_GTC, TRADE_RETCODE_DONE = 1, 0, 10009
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2

    def __init__(self):
        self.info = SimpleNamespace(trade_mode=0, login=1, equity=1e4, balance=1e4)
        self.pos, self.requests, self.retcodes, self.error = [], [], {}, (1, "Success")

    def initialize(self):
        return True

    def shutdown(self):
        pass

    def last_error(self):
        return self.error

    def account_info(self):
        return self.info

    def symbol_select(self, *_):
        return True

    def symbol_info(self, _):
        return SimpleNamespace(filling_mode=2, digits=2, trade_stops_level=10, point=0.01, volume_min=0.01)

    def symbol_info_tick(self, _):
        return SimpleNamespace(bid=4000.0, ask=4000.3)

    def positions_get(self, symbol):
        return None if self.error[0] != 1 else tuple(self.pos)

    def order_send(self, r):
        self.requests.append(r)
        code = self.retcodes.get(len(self.requests), 10009)
        if code != 10009:
            return SimpleNamespace(retcode=code, comment="refus", order=0, price=0.0)
        if r["action"] == self.TRADE_ACTION_SLTP:
            self.pos[0].sl = r["sl"]
        elif "position" in r:
            self.pos = []
        else:
            self.pos = [SimpleNamespace(ticket=77, symbol=r["symbol"], type=0, volume=r["volume"], sl=r["sl"],
                                        price_open=r["price"], time=0, comment=r["comment"], magic=r["magic"])]  # fmt: skip
        return SimpleNamespace(retcode=10009, comment="Request executed", order=77, price=r.get("price", 0.0))


@pytest.fixture
def mt5(monkeypatch, tmp_path):
    fake = FakeMt5()
    monkeypatch.setitem(sys.modules, "MetaTrader5", fake)
    monkeypatch.setattr("winner_trading.live.ordre_unique.time.sleep", lambda _s: None)
    monkeypatch.chdir(tmp_path)
    return fake


CMD = ["--broker", "mt5", "--symbol", "XAUUSD", "--test-unique"]


def test_commande_mt5_complete(mt5, capsys, tmp_path):
    assert cli_live.run(CMD) == 0
    assert [r["action"] for r in mt5.requests] == [1, 6, 1]
    assert mt5.requests[0]["volume"] == 0.01 and mt5.requests[0]["sl"] == 3960.0
    assert mt5.requests[2]["position"] == 77 and mt5.pos == []
    assert capsys.readouterr().out.count("code 10009") == 3
    assert "TEST RÉUSSI" in (tmp_path / "journal/live.jsonl").read_text(encoding="utf-8")


def test_commande_mt5_refus_affiche_le_code(mt5, capsys):
    mt5.retcodes = {1: 10027}
    assert cli_live.run(CMD) == 1
    out = capsys.readouterr().out
    assert len(mt5.requests) == 1 and "10027" in out and "Algo Trading" in out


def test_commande_mt5_compte_reel_refuse(mt5):
    mt5.info.trade_mode = 2
    assert cli_live.run(CMD) == 1 and mt5.requests == []


def test_changement_de_compte_apres_demarrage_bloque_les_ordres(mt5):
    b = Mt5Broker("XAUUSD")
    req = OrderRequest("x", "XAUUSD", "buy", 0.01, 3960.0)
    for change in ({"trade_mode": 2}, {"login": 2}):
        mt5.info = SimpleNamespace(**{"trade_mode": 0, "login": 1, **change})
        assert b.send_order(req).status == "rejected"
        with pytest.raises(Mt5Error):
            b.all_positions("XAUUSD")
    assert mt5.requests == []


def test_lecture_en_erreur_n_est_pas_aucune_position(mt5):
    b = Mt5Broker("XAUUSD")
    assert b.all_positions("XAUUSD") == []
    mt5.error = (-10004, "No IPC connection")
    with pytest.raises(Mt5Error):
        b.all_positions("XAUUSD")


def test_replay_refuse(capsys):
    assert cli_live.run(["--broker", "replay", "--test-unique"]) == 2
