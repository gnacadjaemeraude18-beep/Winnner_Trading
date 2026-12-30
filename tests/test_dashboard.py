"""Tableau de bord : état publié par le moteur, réglages, arrêt d'urgence et serveur local."""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from winner_trading.dashboard.donnees import Donnees
from winner_trading.dashboard.server import creer_serveur
from winner_trading.live import run as run_mod
from winner_trading.live.engine import EngineConfig, Journal, LiveEngine
from winner_trading.live.etat import Liaison, ecrire_json, lire_json
from winner_trading.live.mt5 import Mt5Broker, Mt5Error
from winner_trading.live.protocol import Account, OrderResult, Position

NOW = datetime.now(timezone.utc)
MAGIC = 20260101


class FakeBroker:
    """Une position ouverte, un trade fermé ; aucune bougie."""

    def __init__(self):
        self.open, self.refuse, self.panne, self.closed = [7], False, False, []

    def candles(self, symbol, count):
        return []

    def account(self):
        return Account(10_050.0, 10_000.0, True)

    def positions(self, symbol):
        return [Position(t, symbol, "buy", 0.02, 4000.0, 3950.0, NOW) for t in self.open]

    def close(self, ticket, client_id):
        if self.refuse:
            return OrderResult(client_id, "rejected", reason="marché fermé")
        self.open.remove(ticket)
        self.closed.append(ticket)
        return OrderResult(client_id, "filled", ticket)

    def etat(self):
        if self.panne:
            raise Mt5Error("terminal fermé")
        return {
            "compte": {"solde": 10_000.0, "equite": 10_050.0, "devise": "USD", "numero": 1, "demo": True},
            "heure_courtier": False,
            "positions": [{"ticket": t, "actif": "XAUUSD", "id": "open-XAUUSD-202612301000", "lots": 0.02, "sens": "achat",
                           "entree": 4000.0, "actuel": 4025.0, "stop": 3950.0, "ouvert": NOW.isoformat(), "pnl": 50.0}
                          for t in self.open],
        }  # fmt: skip

    def trades_fermes(self):
        return []


@pytest.fixture
def poste(tmp_path):
    broker = FakeBroker()
    dossier = tmp_path / "journal"
    engine = LiveEngine(broker, EngineConfig(), journal=Journal(dossier / "live.jsonl"), kill_file=tmp_path / "KILL")
    return NS(broker=broker, engine=engine, liaison=Liaison(engine, dossier), donnees=Donnees(dossier), dossier=dossier)


# --- état ---------------------------------------------------------------------------------------------
def test_sans_moteur(tmp_path):
    d = Donnees(tmp_path).lire()
    assert d["statut"] == "jamais" and d["etat"] is None and d["evenements"] == []


def test_statuts_actif_muet_arrete(poste):
    poste.liaison.tick()
    assert poste.donnees.lire()["statut"] == "actif"
    etat = lire_json(poste.dossier / "etat.json")
    ecrire_json(poste.dossier / "etat.json", {**etat, "maj": (NOW - timedelta(minutes=5)).isoformat()})
    assert poste.donnees.lire()["statut"] == "muet"
    poste.liaison.arret("Ctrl+C")
    d = poste.donnees.lire()
    assert d["statut"] == "arrete" and d["etat"]["arret"] == "Ctrl+C"


def test_mt5_en_panne_est_affiche_sans_arreter_le_moteur(poste):
    poste.broker.panne = True
    poste.liaison.tick()
    etat = poste.donnees.lire()["etat"]
    assert etat["erreur"] == "terminal fermé" and etat["compte"] is None


def test_publication_impossible_n_arrete_pas_le_moteur(poste, monkeypatch):
    def boom(*_):
        raise PermissionError("fichier verrouillé")

    monkeypatch.setattr("winner_trading.live.etat.ecrire_json", boom)
    poste.liaison.tick()
    poste.liaison.arret("x")


def test_raison_du_trade_tiree_du_journal(poste):
    j = poste.engine.journal
    j.write("analyse", cloture=4000.0, sma=3900.0, atr=10.0, signal="achat", positions=0)
    j.write("ia_avis", facteur=0.5, bloque=False, raison="volatilité forte", applique=False)
    j.write("ordre", demande="OrderRequest(client_id='open-XAUUSD-202612301000', stop=3940.0, take_profit=None)",
            resultat=OrderResult("open-XAUUSD-202612301000", "filled", 7, 4000.0))  # fmt: skip
    j.write("supervision", ticket=7, etat="ok")
    with open(j.path, "a", encoding="utf-8") as f:
        f.write('{"evenement": "ana')  # ligne coupée
    poste.liaison.tick()
    d = poste.donnees.lire()
    p = d["etat"]["positions"][0]
    assert "au-dessus" in p["raison"] and "volatilité forte" in p["ia"] and "50 %" in p["ia"]
    assert p["stop_initial"] == 3940.0 and p["examen"]
    assert [e["type"] for e in d["evenements"]] == ["ordre", "ia_avis", "analyse"]


# --- réglages -----------------------------------------------------------------------------------------
def test_risque_applique_et_journalise(poste):
    poste.liaison.tick()
    poste.donnees.regler_risque(0.02)
    poste.liaison.tick()
    assert poste.engine.cfg.risk_per_trade == 0.02
    assert "reglage_risque" in (poste.dossier / "live.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("valeur", [0.05, 0, -0.01, "0.01", None, True, float("nan")])
def test_risque_invalide_refuse_des_deux_cotes(poste, valeur):
    poste.liaison.tick()
    with pytest.raises(ValueError):
        poste.donnees.regler_risque(valeur)
    ecrire_json(poste.dossier / "reglages.json", {"risque": valeur})  # fichier modifié à la main
    poste.liaison.tick()
    assert poste.engine.cfg.risk_per_trade == 0.01


def test_pause_et_reprise_gardent_le_risque(poste):
    poste.donnees.regler_risque(0.02)
    poste.donnees.autoriser(False)
    poste.liaison.tick()
    assert poste.engine.running is False and poste.donnees.lire()["statut"] == "pause"
    poste.donnees.autoriser(True)
    poste.liaison.tick()
    assert poste.engine.running is True and poste.engine.cfg.risk_per_trade == 0.02


# --- arrêt d'urgence ------------------------------------------------------------------------------------
def test_urgence_ferme_sans_attendre_une_bougie(poste):
    poste.liaison.tick()
    poste.donnees.urgence(True)
    assert poste.engine.step() == "arret" and poste.broker.closed == [7]
    poste.donnees.urgence(False)
    assert not poste.engine.kill_requested()


def test_urgence_refusee_par_le_courtier_reessaie(poste):
    poste.engine.kill_file.touch()
    poste.broker.refuse = True
    assert poste.engine.step() == "arret_incomplet" and poste.engine.step() == "arret_incomplet"
    journal = (poste.dossier / "live.jsonl").read_text(encoding="utf-8")
    assert journal.count("arret_urgence_incomplet") == 1 and "marché fermé" in journal
    poste.broker.refuse = False
    assert poste.engine.step() == "arret" and poste.broker.closed == [7]


def test_urgence_lecture_impossible_ne_conclut_pas_que_tout_est_ferme(poste):
    def panne(_):
        raise Mt5Error("déconnecté")

    poste.broker.all_positions = panne
    poste.engine.kill_file.touch()
    assert poste.engine.step() == "arret_incomplet"


def test_urgence_refusee_si_le_moteur_ne_tourne_pas(poste):
    with pytest.raises(ValueError, match="ne tourne pas"):
        poste.donnees.urgence(True)
    assert not poste.engine.kill_requested()


def test_la_boucle_reagit_au_kill_pendant_l_attente(poste, monkeypatch):
    attentes = []

    def dormir(s):
        attentes.append(s)
        poste.engine.kill_file.touch()

    monkeypatch.setattr(run_mod.time, "sleep", dormir)
    run_mod.run_loop(poste.engine, 3600, on_tick=poste.liaison.tick)
    assert attentes == [run_mod.TICK_SECONDS] and poste.broker.closed == [7]


# --- MT5 ----------------------------------------------------------------------------------------------
def deal(pos, entry, t, price, profit=0.0, vol=0.02, magic=MAGIC, reason=3, comment=""):
    return NS(position_id=pos, entry=entry, time=t, price=price, profit=profit, commission=-0.1, swap=0.0, fee=0.0,
              volume=vol, magic=magic, reason=reason, comment=comment, symbol="XAUUSD", type=0 if entry == 0 else 1)  # fmt: skip


@pytest.fixture
def mt5(monkeypatch):
    serveur = int(time.time()) + 7200  # courtier en UTC+2
    m = NS(
        ACCOUNT_TRADE_MODE_DEMO=0, POSITION_TYPE_BUY=0, DEAL_TYPE_BUY=0, DEAL_ENTRY_IN=0, DEAL_ENTRY_OUT=1,
        DEAL_ENTRY_OUT_BY=3, DEAL_REASON_SL=4, DEAL_REASON_TP=5, DEAL_REASON_SO=6, DEAL_REASON_EXPERT=3,
        initialize=lambda: True, symbol_select=lambda *_: True, last_error=lambda: (1, "ok"),
        account_info=lambda: NS(login=42, balance=10_000.0, equity=10_010.0, currency="EUR", trade_mode=0),
        symbol_info_tick=lambda _: NS(time=m.tick, bid=4000.0, ask=4000.3), tick=serveur - 5, serveur=serveur,
        positions_get=lambda **_: [
            NS(ticket=9, symbol="XAUUSD", comment="open-x", volume=0.02, price_open=4000.0, type=0, price_current=4005.0,
               sl=3950.0, time=serveur - 60, profit=10.0, swap=-1.0, magic=MAGIC),
            NS(magic=0),
        ],
        deals=[], history_deals_get=lambda *_: m.deals,
    )  # fmt: skip
    monkeypatch.setitem(sys.modules, "MetaTrader5", m)
    return m


def test_etat_mt5_et_heure_du_courtier(mt5):
    b = Mt5Broker()
    assert b.etat()["heure_courtier"] is True  # décalage encore inconnu
    mt5.tick = mt5.serveur
    e = b.etat()
    assert e["heure_courtier"] is False and e["compte"]["devise"] == "EUR" and e["compte"]["demo"] is True
    assert [p["ticket"] for p in e["positions"]] == [9] and e["positions"][0]["pnl"] == 9.0  # pas la position manuelle
    ouvert = datetime.fromisoformat(e["positions"][0]["ouvert"])
    assert abs((datetime.now(timezone.utc) - ouvert).total_seconds() - 60) < 5


def test_lecture_mt5_en_echec_n_est_pas_aucune_position(mt5):
    b = Mt5Broker()
    mt5.positions_get, mt5.last_error = lambda **_: None, lambda: (-10004, "No IPC connection")
    with pytest.raises(Mt5Error):
        b.etat()


def test_trades_fermes_avec_stop_loss(mt5):
    t = mt5.serveur - 9000
    mt5.deals = [
        deal(1, 0, t, 4000.0, comment="open-a"), deal(1, 1, t + 600, 3950.0, -100.0, reason=4, magic=0),
        deal(2, 0, t, 4000.0),  # encore ouverte
        deal(3, 0, t, 4000.0, magic=0), deal(3, 1, t + 60, 4100.0, 200.0, magic=0),  # ouverte à la main
        deal(4, 0, t, 4000.0), deal(4, 1, t + 60, 4010.0, 10.0, vol=0.01), deal(4, 1, t + 900, 4030.0, 30.0, vol=0.01),
        deal(0, 0, t, 0.0, 10_000.0),  # dépôt
    ]  # fmt: skip
    trades = Mt5Broker().trades_fermes()
    assert [x["ticket"] for x in trades] == [4, 1]
    assert trades[1]["pnl"] == -100.2 and trades[1]["cause"] == "stop" and trades[1]["id"] == "open-a"
    assert trades[0]["sortie"] == 4020.0 and trades[0]["pnl"] == 39.7


# --- serveur --------------------------------------------------------------------------------------------
@pytest.fixture
def web(poste):
    poste.liaison.tick()
    srv = creer_serveur(poste.donnees, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def call(path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data, headers)
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    yield call
    srv.shutdown()
    srv.server_close()


def test_serveur_page_etat_et_reglage(web, poste):
    assert "WINNER-T AI" in web("/")[1]
    assert json.loads(web("/api/etat")[1])["statut"] == "actif"
    assert web("/api/risque", {"risque": 0.02}, **{"X-Winner-T": "1"})[0] == 200
    assert lire_json(poste.dossier / "reglages.json") == {"risque": 0.02}
    code, body = web("/api/risque", {"risque": 0.05}, **{"X-Winner-T": "1"})
    assert code == 400 and "3,00 %" in body


def test_serveur_refuse_les_autres_sites(web, poste):
    assert web("/api/etat", Host="pirate.example")[0] == 403
    assert web("/api/urgence", {"actif": True})[0] == 403  # sans l'en-tête de la page
    assert web("/api/urgence", [], **{"X-Winner-T": "1"})[0] == 400
    assert web("/../etat.json")[0] == 404
    assert not poste.engine.kill_requested()
