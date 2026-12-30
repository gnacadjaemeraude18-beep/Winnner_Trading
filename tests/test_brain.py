"""Cerveau distant : même avis qu'en local ; toute panne ramène à la règle seule, dans un délai borné."""
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from winner_trading.brain import wire
from winner_trading.brain.client import BrainUnavailable, RemoteAdvisor
from winner_trading.brain.server import BrainServer
from winner_trading.live.ai import Advice
from winner_trading.live.cli_live import run as run_live
from winner_trading.live.engine import Journal

from .test_live import candles
from .test_live_ai import Fake, orders

SECRET = "s" * 40


@pytest.fixture
def serve():
    """Démarre un serveur local et rend son adresse."""
    started = []

    def start(server):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        started.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for s in started:
        s.shutdown()
        s.server_close()


def brain(advisor, secret=SECRET, **info):
    return BrainServer(("127.0.0.1", 0), advisor, secret, info)


def fake_http(respond):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            try:
                respond(self)
            except OSError:
                pass  # le client est parti

        def log_message(self, *a):
            pass

    return HTTPServer(("127.0.0.1", 0), H)


class Recorder:
    def __init__(self):
        self.seen = []

    def advise(self, cs):
        self.seen.append(cs)
        return Advice(0.5, reason="agité é")


def test_le_cerveau_recoit_exactement_les_bougies_du_pc(serve):
    rec, cs = Recorder(), candles(255)
    assert RemoteAdvisor(serve(brain(rec)), SECRET).advise(cs) == Advice(0.5, False, "agité é")
    assert rec.seen == [cs]


def test_seules_les_bougies_quittent_le_pc():
    assert set(json.loads(wire.dump_candles(candles(3)))) == {"version", "bougies"}


@pytest.mark.parametrize("advice", [Advice(), Advice(0.5), Advice(block=True)])
def test_memes_ordres_en_local_et_a_distance(serve, advice):
    local, _ = orders(Fake(advice))
    remote, _ = orders(RemoteAdvisor(serve(brain(Fake(advice))), SECRET))
    assert remote == local


def assert_rule_only(advisor, tmp_path):
    base, _ = orders(None)
    path = tmp_path / "j.jsonl"
    got, _ = orders(advisor, journal=Journal(path))
    assert base and got == base
    events = [json.loads(line)["evenement"] for line in path.read_text(encoding="utf-8").splitlines()]
    assert "ia_indisponible" in events and "ia_avis" not in events


def test_cloud_coupe_donne_la_regle_seule(tmp_path):
    s = brain(Fake(Advice(block=True)))
    url = f"http://127.0.0.1:{s.server_address[1]}"
    s.server_close()
    assert_rule_only(RemoteAdvisor(url, SECRET), tmp_path)


@pytest.mark.parametrize("bad", [Advice(2.0), Advice(0.0), Advice(float("nan")), RuntimeError("panne")])
def test_avis_invalide_ou_modele_en_panne_donne_la_regle_seule(serve, tmp_path, bad):
    assert_rule_only(RemoteAdvisor(serve(brain(Fake(bad))), SECRET), tmp_path)


def test_mauvais_secret_refuse(serve):
    ai = Fake(Advice())
    with pytest.raises(BrainUnavailable, match="401"):
        RemoteAdvisor(serve(brain(ai)), "x" * 40).advise(candles(3))
    assert ai.calls == 0


def test_demande_trop_ancienne_refusee(serve, monkeypatch):
    advisor = RemoteAdvisor(serve(brain(Fake(Advice()))), SECRET)
    monkeypatch.setattr(wire, "MAX_AGE", -1)
    with pytest.raises(BrainUnavailable, match="401"):
        advisor.advise(candles(3))


def test_reponse_falsifiee_ou_rejouee_refusee(serve):
    cs = candles(3)
    body = wire.dump_advice(Advice(block=True), cs[-1].time)
    old = wire.sign_reply(SECRET.encode(), "signature d'une ancienne demande", body)
    for signature in ("", "0" * 64, old):

        def respond(h, signature=signature):
            h.send_response(200)
            h.send_header(wire.H_SIGN, signature)
            h.end_headers()
            h.wfile.write(body)

        with pytest.raises(BrainUnavailable, match="signature"):
            RemoteAdvisor(serve(fake_http(respond)), SECRET).advise(cs)


def test_reponse_au_compte_gouttes_coupee_au_delai_total(serve):
    def respond(h):
        h.send_response(200)
        h.end_headers()
        for _ in range(30):  # chaque octet arrive bien avant le délai réseau de urllib
            h.wfile.write(b" ")
            time.sleep(0.05)

    advisor = RemoteAdvisor(serve(fake_http(respond)), SECRET, timeout=0.3)
    t0 = time.monotonic()
    with pytest.raises(BrainUnavailable, match="pas de réponse"):
        advisor.advise(candles(3))
    assert time.monotonic() - t0 < 1.0


def test_redirection_non_suivie(serve):
    ai = Fake(Advice())
    target = serve(brain(ai))

    def respond(h):
        h.send_response(302)
        h.send_header("Location", target + wire.ADVISE)
        h.end_headers()

    with pytest.raises(BrainUnavailable, match="302"):
        RemoteAdvisor(serve(fake_http(respond)), SECRET).advise(candles(3))


@pytest.mark.parametrize("url", ["http://exemple.com", "ftp://exemple.com", "exemple.com", "https://u:p@exemple.com", ""])
def test_adresse_non_sure_refusee(url):
    with pytest.raises(ValueError):
        RemoteAdvisor(url, SECRET)


def test_secret_trop_court_refuse():
    with pytest.raises(ValueError, match="trop court"):
        RemoteAdvisor("https://exemple.com", "court")


@pytest.mark.parametrize("rows", [None, [], [1], [["x", 1, 1, 1, 1, 1, 3600]], [["2024-01-01T00:00:00", 1, 1, 1, 1, 1, 3600]],
                                  [["2024-01-01T00:00:00+00:00", 1, "2", 1, 1, 1, 3600]],
                                  [["2024-01-01T00:00:00+00:00", 1, 1, 1, 1, 1, 3600]] * 2])  # fmt: skip
def test_bougies_mal_formees_refusees(rows):
    with pytest.raises(wire.WireError):
        wire.load_candles({"bougies": rows})


@pytest.mark.parametrize("body", [b"{", b"[]", b'{"version":2}', b'{"version":1,"x":NaN}', b"\xff"])
def test_json_invalide_refuse(body):
    with pytest.raises(wire.WireError):
        wire.load(body)


def test_avis_pour_une_autre_bougie_refuse():
    a, b = candles(2)
    with pytest.raises(wire.WireError, match="autre bougie"):
        wire.load_advice(json.loads(wire.dump_advice(Advice(), a.time)), b.time)


def replay_file(tmp_path):
    path = tmp_path / "h.csv"
    rows = [f"{c.time:%Y-%m-%d %H:%M:%S},{c.open},{c.high},{c.low},{c.close},{c.volume}" for c in candles(320)]
    path.write_text("time,open,high,low,close,volume\n" + "\n".join(rows))
    return str(path)


def test_commande_live_avec_cerveau_distant(serve, tmp_path, monkeypatch, capsys):
    ai = Fake(Advice(0.5))
    url = serve(brain(ai, appris_jusqu_au="2025-12-31", neutre=False))
    args = ["--broker", "replay", "--data", replay_file(tmp_path), "--equity", "50000", "--ai-url", url]
    monkeypatch.delenv("BRIDGE_SHARED_SECRET", raising=False)
    assert run_live(args) == 2
    monkeypatch.setenv("BRIDGE_SHARED_SECRET", SECRET)
    assert run_live(args) == 0
    assert "cerveau distant connecté" in capsys.readouterr().out and ai.calls == 1


def test_commande_live_demarre_meme_si_le_cloud_est_coupe(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BRIDGE_SHARED_SECRET", SECRET)
    args = ["--broker", "replay", "--data", replay_file(tmp_path), "--equity", "50000"]
    assert run_live([*args, "--ai-url", "http://127.0.0.1:1"]) == 0
    assert "injoignable" in capsys.readouterr().out


def test_le_pc_n_a_pas_besoin_des_dependances_ml():
    code = ("import sys, winner_trading.brain.client, winner_trading.live.engine;"
            "sys.exit(any(m in sys.modules for m in ('numpy', 'pandas', 'lightgbm')))")  # fmt: skip
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
