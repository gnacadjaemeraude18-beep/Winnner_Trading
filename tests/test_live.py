from datetime import datetime, timedelta, timezone

import pytest

from winner_trading.data import Candle
from winner_trading.live.engine import EngineConfig, LiveEngine
from winner_trading.live.protocol import OrderRequest
from winner_trading.live.run import run_replay
from winner_trading.live.sim import SimBroker


def candles(n, start=1800.0, step=0.5, noise=1.0):
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    out, px = [], start
    for i in range(n):
        px += step + (noise if i % 2 else -noise)
        out.append(Candle(t0 + timedelta(hours=i), px - 0.2, px + 1.0, px - 1.0, px, 100.0))
    return out


def run(cs, **kw):
    broker = SimBroker(50_000.0)
    engine = LiveEngine(broker, EngineConfig(**kw), kill_file=None)
    for c in cs:
        broker.feed(c)
        engine.step()
    return broker, engine


def test_ouvre_avec_stop_loss_en_tendance_haussiere():
    cs = candles(320)
    broker, _ = run(cs)
    pos = broker.positions("XAUUSD")
    # le stop suiveur peut passer au-dessus de l'entrée (gain verrouillé), jamais au-dessus du prix
    assert pos and all(p.stop is not None and p.stop < cs[-1].close for p in pos)


def test_taille_respecte_le_risque_choisi():
    broker, _ = run(candles(320), risk_per_trade=0.005)
    p = broker.positions("XAUUSD")[0]
    risk = (p.entry - p.stop) * p.lots * 100 / 50_000
    assert risk <= 0.005 + 1e-9


def test_risque_au_dessus_du_plafond_refuse():
    with pytest.raises(ValueError):
        EngineConfig(risk_per_trade=0.05, risk_cap=0.03)


def test_pas_de_levier_par_defaut():
    broker = SimBroker(1_000.0)  # trop petit pour 0,01 lot d'or : aucun ordre
    engine = LiveEngine(broker, EngineConfig(), kill_file=None)
    for c in candles(320):
        broker.feed(c)
        engine.step()
    assert broker.positions("XAUUSD") == []


def test_ordre_sans_stop_refuse_et_idempotence():
    b = SimBroker()
    assert b.send_order(OrderRequest("a", "XAUUSD", "buy", 0.01, None)).status == "rejected"
    ok = OrderRequest("b", "XAUUSD", "buy", 0.01, 1700.0)
    assert b.send_order(ok).status == "filled"
    assert b.send_order(ok).status == "duplicate"


def test_le_stop_ne_s_elargit_jamais():
    broker, _ = run(candles(320))
    p = broker.positions("XAUUSD")[0]
    assert broker.modify_stop(p.ticket, p.stop - 5) is False
    assert broker.modify_stop(p.ticket, p.stop + 1) is True


def test_arret_urgence_ferme_tout(tmp_path):
    broker = SimBroker(50_000.0)
    kill = tmp_path / "KILL"
    engine = LiveEngine(broker, EngineConfig(), kill_file=kill)
    cs = candles(330)
    for c in cs[:320]:
        broker.feed(c)
        engine.step()
    assert broker.positions("XAUUSD")
    kill.write_text("stop")
    broker.feed(cs[320])
    assert engine.step() == "arret"
    broker.feed(cs[321])
    assert broker.positions("XAUUSD") == [] and engine.running is False


def test_stop_ia_pas_de_nouvelle_position():
    broker = SimBroker(50_000.0)
    engine = LiveEngine(broker, EngineConfig(), kill_file=None)
    engine.running = False
    for c in candles(320):
        broker.feed(c)
        engine.step()
    assert broker.positions("XAUUSD") == []


def test_replay_rapporte_les_trades():
    r = run_replay(candles(600, noise=3.0), EngineConfig(), 50_000.0)
    assert r["trades"] >= 0 and 0 <= r["max_drawdown"] < 1
