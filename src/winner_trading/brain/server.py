"""Service cloud : `python -m winner_trading brain --model models/amplitude.json`

Il donne un avis sur des bougies. Il ne connaît ni compte ni position et ne peut envoyer aucun ordre.
Il écoute en HTTP : en ligne, le placer derrière le HTTPS de l'hébergeur ou d'un reverse proxy.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ..live.ai import EntryAdvisor
from ..secrets import MissingSecretError, get_secret
from . import wire

log = logging.getLogger("winner_trading.brain")


class _Refused(Exception):
    def __init__(self, code: int):
        self.code = code


class BrainServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], advisor: EntryAdvisor, secret: str, info: dict | None = None):
        self.advisor, self.key, self.info = advisor, wire.check_secret(secret), info or {}
        self.lock = threading.Lock()  # un calcul à la fois
        super().__init__(address, _Handler)


class _Handler(BaseHTTPRequestHandler):
    server: BrainServer
    server_version, sys_version = "winner-trading", ""
    timeout = 10  # un client muet ne garde pas la connexion ouverte

    def do_GET(self):
        # Contrôle de vie de l'hébergeur : sans signature, donc sans aucune information
        self._reply(200 if self.path == "/health" else 404, b"")

    def do_POST(self):
        try:
            body, signature = self._authenticated_body()
            reply = self._answer(body)
        except _Refused as exc:
            log.warning("demande refusée : HTTP %s", exc.code)
            return self._reply(exc.code, b"")
        except wire.WireError as exc:
            log.warning("demande mal formée : %s", exc)
            return self._reply(400, b"")
        except Exception:
            log.exception("erreur du modèle")
            return self._reply(500, b"")
        self._reply(200, reply, wire.sign_reply(self.server.key, signature, reply))

    def _authenticated_body(self) -> tuple[bytes, str]:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise _Refused(411) from None
        if not 0 <= length <= wire.MAX_BODY:
            raise _Refused(413)
        stamp = self.headers.get(wire.H_TIME, "")
        nonce, got = self.headers.get(wire.H_NONCE, ""), self.headers.get(wire.H_SIGN, "")
        body = self.rfile.read(length)
        if not wire.same(got, wire.sign_request(self.server.key, self.path, stamp, nonce, body)):
            raise _Refused(401)
        if abs(time.time() - int(stamp)) > wire.MAX_AGE:  # signé, donc écrit par notre client
            raise _Refused(401)
        return body, got

    def _answer(self, body: bytes) -> bytes:
        d = wire.load(body)
        if self.path == wire.STATUS:
            return wire.dump({"version": wire.VERSION, **self.server.info})
        if self.path != wire.ADVISE:
            raise _Refused(404)
        candles = wire.load_candles(d)
        with self.server.lock:
            advice = self.server.advisor.advise(candles)
        log.info("avis bougie=%s facteur=%s bloque=%s raison=%s",
                 candles[-1].time.isoformat(), advice.factor, advice.block, advice.reason)  # fmt: skip
        return wire.dump_advice(advice, candles[-1].time)

    def _reply(self, code: int, body: bytes, signature: str = "") -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if signature:
            self.send_header(wire.H_SIGN, signature)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading brain", description=__doc__)
    p.add_argument("--model", required=True, help="modèle d'amplitude (JSON) créé par compare-ai --save")
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 dans un conteneur, derrière HTTPS")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        secret = get_secret(wire.SECRET_NAME).reveal()
        wire.check_secret(secret)
    except (MissingSecretError, ValueError) as exc:
        print(f"Impossible de démarrer : {exc}")
        return 2
    try:
        from ..ml.amplitude import AmplitudeModel

        model = AmplitudeModel.load(a.model)
    except Exception as exc:  # noqa: BLE001 - fichier absent ou abîmé, dépendances ML manquantes
        print(f"Impossible de démarrer : modèle inutilisable ({type(exc).__name__}: {exc})")
        return 1
    info = {"modele": "amplitude", "appris_jusqu_au": model.trained_until, "neutre": model.policy.neutral}
    server = BrainServer((a.host, a.port), model, secret, info)
    print(f"Cerveau prêt sur {a.host}:{a.port}, modèle appris jusqu'au {model.trained_until}.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
