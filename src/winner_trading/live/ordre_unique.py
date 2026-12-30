"""Test unique : valide l'envoi d'ordres sur le compte démo sans attendre un signal.

Ouvre 0,01 lot avec un stop-loss, resserre le stop, ferme, et affiche chaque réponse du courtier.
Quoi qu'il arrive après l'envoi de l'ouverture (refus, erreur, Ctrl+C, fichier KILL), la fermeture est
tentée. Si elle échoue, le message final dit si la position est protégée par son stop. Une position
n'est annoncée fermée que si le courtier a répondu à la lecture et ne la liste plus.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .engine import Journal
from .protocol import CheckableBroker, OrderRequest, Position

LOTS = 0.01
STOP_FRACTION = 0.01  # stop initial à 1 % sous le prix
TIGHTEN = 0.25  # le stop remonte d'un quart de la distance
READS = 10  # lectures (une par seconde) avant de conclure sur l'état d'une position
CLOSE_ATTEMPTS = 3


class _Abandon(Exception):
    """Étape ratée : on passe directement à la fermeture."""


def run_test_unique(
    broker: CheckableBroker,
    symbol: str,
    *,
    journal: Journal | None = None,
    kill_file: str | Path = "KILL",
    wait: Callable[[float], None] | None = None,
) -> int:
    """Retourne 0 si les trois étapes ont réussi et que la position est fermée, 1 sinon."""
    return _TestUnique(broker, symbol, journal or Journal(None), Path(kill_file), wait or time.sleep).run()


class _TestUnique:
    def __init__(self, broker: CheckableBroker, symbol: str, journal: Journal, kill_file: Path, wait):
        self.broker, self.symbol, self.journal = broker, symbol, journal
        self.kill_file, self.wait = kill_file, wait
        self.client_id = f"test-{datetime.now():%y%m%d%H%M%S}"
        self.ticket: int | None = None
        self.seen = False  # la position a été vue au moins une fois chez le courtier

    def say(self, message: str) -> None:
        print(message, flush=True)
        try:
            self.journal.write("test_unique", message=message)
        except OSError as exc:  # un journal illisible ne doit jamais empêcher la fermeture
            print(f"(journal non écrit : {exc})", flush=True)

    def answer(self, status: str, reason: str = "") -> None:
        detail = self.broker.last_response or reason
        self.say(f"      Réponse du courtier : {status}" + (f" | {detail}" if detail else ""))

    # --- déroulé --------------------------------------------------------------------------------
    def run(self) -> int:
        try:
            stop, new_stop = self.prepare()
        except _Abandon as exc:
            self.say(f"TEST REFUSÉ : {exc}. Aucun ordre envoyé.")
            return 1
        except Exception as exc:  # noqa: BLE001 - toute erreur ici précède le premier ordre
            self.say(f"TEST REFUSÉ : {exc or type(exc).__name__}. Aucun ordre envoyé.")
            return 1
        failure = ""
        try:
            self.open(stop)
            self.tighten(new_stop)
        except KeyboardInterrupt:
            failure = "interrompu par Ctrl+C"
        except Exception as exc:  # noqa: BLE001 - une position est peut-être ouverte : il faut fermer
            failure = str(exc) or type(exc).__name__
        if failure:
            self.say(f"ÉCHEC : {failure}. Fermeture de sécurité.")
        return self.finish(failure)

    def prepare(self) -> tuple[float, float]:
        if self.kill_file.exists():
            raise _Abandon(f"le fichier {self.kill_file.name} est présent, le supprimer pour lancer le test")
        if not self.broker.account().demo:
            raise _Abandon("ce compte n'est pas un compte démo")
        if self.broker.all_positions(self.symbol):
            raise _Abandon(f"une position est déjà ouverte sur {self.symbol}, la fermer d'abord")
        q = self.broker.quote(self.symbol)
        if q.min_lot > LOTS:
            raise _Abandon(f"le lot minimum du courtier est {q.min_lot}, supérieur à {LOTS}")
        distance = max(q.bid * STOP_FRACTION, 2 * q.min_stop_distance)
        stop = round(q.bid - distance, q.digits)
        if stop <= 0:
            raise _Abandon("impossible de placer un stop-loss valide")
        self.say(f"      Prix : vente {q.bid}, achat {q.ask}")
        return stop, round(stop + distance * TIGHTEN, q.digits)

    def open(self, stop: float) -> None:
        self.say(f"[1/3] Ouverture : achat {LOTS} lot {self.symbol}, stop-loss {stop}")
        res = self.broker.send_order(OrderRequest(self.client_id, self.symbol, "buy", LOTS, stop))
        self.ticket = res.ticket
        self.answer(res.status, res.reason)
        if res.status != "filled":
            raise _Abandon("ouverture non confirmée par le courtier")
        for _ in range(READS):
            pos = self.position()
            if pos:
                break
            self.wait(1)
        else:
            raise _Abandon("ouverture annoncée, mais la position n'apparaît pas")
        self.say(f"      Position {pos.ticket} ouverte à {pos.entry}, stop {pos.stop}")
        if pos.stop is None:
            raise _Abandon("la position est ouverte SANS stop-loss")

    def tighten(self, new_stop: float) -> None:
        self.check_kill()
        self.say(f"[2/3] Modification du stop : {new_stop}")
        self.broker.last_response = ""
        accepted = self.broker.modify_stop(self.ticket, new_stop)
        self.answer("accepté" if accepted else "refusé")
        if not accepted:
            raise _Abandon("modification du stop refusée")
        for _ in range(READS):
            pos = self.position()
            if pos is None:
                raise _Abandon("la position a disparu avant la fermeture (stop touché ?)")
            if pos.stop is not None and abs(pos.stop - new_stop) < 1e-6:
                self.say(f"      Stop relu chez le courtier : {pos.stop}")
                self.check_kill()
                return
            self.wait(1)
        raise _Abandon("modification acceptée, mais le stop relu n'a pas changé")

    def finish(self, failure: str) -> int:
        """Ferme et vérifie. Un Ctrl+C pendant cette phase n'abandonne pas la fermeture."""
        self.say("[3/3] Fermeture")
        closed, requested, last, error = False, False, None, ""
        for attempt in range(1, CLOSE_ATTEMPTS + 1):
            try:
                error = ""
                # Après une ouverture sans confirmation, l'ordre peut aboutir en retard : on insiste.
                last = self.position() if self.seen else self.wait_for(present=True)
                if last is None:
                    closed = True
                    break
                self.broker.last_response = ""
                res = self.broker.close(last.ticket, f"{self.client_id}-f{attempt}")
                self.answer(res.status, res.reason)
                requested = requested or res.status == "filled"
                if res.status == "filled" and self.wait_for(present=False) is None:
                    closed = True
                    break
            except KeyboardInterrupt:
                error = "Ctrl+C reçu"
                self.say("      Ctrl+C reçu : la fermeture continue.")
            except Exception as exc:  # noqa: BLE001 - on retente, puis on dit l'état réel
                error = str(exc) or type(exc).__name__
                self.say(f"      Erreur : {error}")
        if not closed:
            return self.report_open(last, error)
        if not requested and not failure:
            failure = "la position était déjà fermée avant la demande de fermeture (stop touché ?)"
        if failure:
            self.say(f"TEST ÉCHOUÉ : {failure}. Aucune position du test n'est ouverte chez le courtier.")
            return 1
        self.say("TEST RÉUSSI : ouverture, modification du stop et fermeture confirmées. Aucune position ouverte.")
        return 0

    def report_open(self, last: Position | None, error: str) -> int:
        try:
            last = self.position()
            if last is None:
                self.say("TEST ÉCHOUÉ : fermeture difficile, mais la position n'est plus ouverte chez le courtier.")
                return 1
            known = True
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
            known, error = False, str(exc) or type(exc).__name__
        if not known:
            self.say(f"TEST ÉCHOUÉ : ÉTAT INCONNU ({error}). Ouvrir MT5, onglet Trading, et fermer toute position {self.symbol}.")
        elif last.stop is not None:
            self.say(f"TEST ÉCHOUÉ : la position {last.ticket} est ENCORE OUVERTE, protégée par son stop à {last.stop}. "
                     "La fermer à la main dans MT5.")  # fmt: skip
        else:
            self.say(f"TEST ÉCHOUÉ : la position {last.ticket} est ENCORE OUVERTE SANS STOP. "
                     "La fermer immédiatement à la main dans MT5.")  # fmt: skip
        return 1

    # --- outils ---------------------------------------------------------------------------------
    def position(self) -> Position | None:
        """La position du test, reconnue par son ticket ou par l'identifiant de l'ordre."""
        for p in self.broker.all_positions(self.symbol):
            if p.ticket == self.ticket or p.client_id == self.client_id:
                self.ticket, self.seen = p.ticket, True
                return p
        return None

    def wait_for(self, *, present: bool) -> Position | None:
        for _ in range(READS):
            pos = self.position()
            if (pos is not None) == present:
                return pos
            self.wait(1)
        return self.position()

    def check_kill(self) -> None:
        if self.kill_file.exists():
            raise _Abandon(f"fichier {self.kill_file.name} détecté")
