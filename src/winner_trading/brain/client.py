"""Côté PC : conseiller distant, branché sur le moteur à la place du modèle local.

Toute panne (coupure, lenteur, réponse invalide) lève une exception avant `timeout` secondes. Le moteur
revient alors à la règle seule et l'écrit dans son journal (`ia_indisponible`).
"""

from __future__ import annotations

import queue
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from urllib.parse import urlsplit

from ..data import Candle
from ..live.ai import Advice
from . import wire

LOCAL = ("localhost", "127.0.0.1", "::1")


class BrainUnavailable(RuntimeError):
    """Cerveau injoignable, trop lent, ou réponse refusée."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # une redirection pourrait envoyer la demande ailleurs, ou hors HTTPS


class RemoteAdvisor:
    def __init__(self, url: str, secret: str, timeout: float = 5.0):
        parts = urlsplit(url)
        if not parts.hostname or parts.username or parts.query or parts.fragment:
            raise ValueError("adresse du cerveau invalide, exemple : https://cerveau.exemple.com")
        if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOCAL):
            raise ValueError("adresse du cerveau refusée : HTTPS obligatoire (http seulement sur cette machine)")
        if not 0 < timeout <= 30:
            raise ValueError("délai du cerveau attendu entre 0 et 30 secondes")
        self.url, self.timeout = url.rstrip("/"), timeout
        self._key = wire.check_secret(secret)
        handlers: list = [_NoRedirect]
        if parts.hostname in LOCAL:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def advise(self, candles: Sequence[Candle]) -> Advice:
        d = self._call(wire.ADVISE, wire.dump_candles(candles))
        try:
            return wire.load_advice(d, candles[-1].time)
        except wire.WireError as exc:
            raise BrainUnavailable(f"réponse refusée : {exc}") from exc

    def status(self) -> dict:
        """Vérifie l'adresse et le secret, et décrit le modèle chargé dans le cloud."""
        return self._call(wire.STATUS, wire.dump({"version": wire.VERSION}))

    def _call(self, path: str, body: bytes) -> dict:
        # Le délai de urllib vaut par opération réseau et ne couvre pas la recherche DNS : une réponse au
        # compte-gouttes bloquerait le moteur, donc ses stops suiveurs. D'où ce délai total.
        done: queue.Queue = queue.Queue(1)

        def work():
            try:
                done.put((self._exchange(path, body), None))
            except Exception as exc:  # noqa: BLE001 - rendue à l'appelant
                done.put((None, exc))

        threading.Thread(target=work, daemon=True, name="cerveau").start()
        try:
            result, exc = done.get(timeout=self.timeout)
        except queue.Empty:
            raise BrainUnavailable(f"pas de réponse en {self.timeout:g} s") from None
        if isinstance(exc, BrainUnavailable):
            raise exc
        if exc is not None:
            raise BrainUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return result

    def _exchange(self, path: str, body: bytes) -> dict:
        stamp, nonce = str(int(time.time())), secrets.token_hex(16)
        signature = wire.sign_request(self._key, path, stamp, nonce, body)
        req = urllib.request.Request(self.url + path, data=body, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": "winner-trading",
            wire.H_TIME: stamp, wire.H_NONCE: nonce, wire.H_SIGN: signature,
        })  # fmt: skip
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                raw = r.read(wire.MAX_BODY + 1)
                got = r.headers.get(wire.H_SIGN, "")
        except urllib.error.HTTPError as exc:
            exc.close()
            hint = " (secret différent, ou horloge du PC décalée)" if exc.code == 401 else ""
            raise BrainUnavailable(f"réponse HTTP {exc.code}{hint}") from exc
        if len(raw) > wire.MAX_BODY:
            raise BrainUnavailable("réponse trop longue")
        if not wire.same(got, wire.sign_reply(self._key, signature, raw)):
            raise BrainUnavailable("signature de la réponse invalide")
        return wire.load(raw)
