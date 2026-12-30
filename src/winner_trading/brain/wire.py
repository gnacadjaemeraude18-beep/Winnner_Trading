"""Messages échangés entre le PC et le cerveau, et leur signature.

Le PC envoie seulement des bougies : ni compte, ni capital, ni position, ni identifiant. Le cerveau
répond un avis (réduire, bloquer, laisser), jamais un ordre, un prix ou un stop.

Chaque message est signé (HMAC-SHA256) avec un secret partagé. La réponse est signée avec la signature de
la demande : une réponse falsifiée, ou reprise d'une demande précédente, est refusée. La signature
ne chiffre rien : hors de la machine locale, la liaison passe par HTTPS.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from collections.abc import Sequence
from datetime import datetime

from ..data import Candle
from ..live.ai import Advice

VERSION = 1
ADVISE, STATUS = "/v1/avis", "/v1/etat"
SECRET_NAME = "BRIDGE_SHARED_SECRET"
MIN_SECRET = 32  # caractères
MAX_BODY = 512 * 1024
MAX_CANDLES = 2000
MAX_AGE = 300  # secondes ; tolère une horloge de PC mal réglée
H_TIME, H_NONCE, H_SIGN = "X-WT-Time", "X-WT-Nonce", "X-WT-Signature"


class WireError(ValueError):
    """Message mal formé ou non authentifié."""


def check_secret(secret: str) -> bytes:
    if len(secret) < MIN_SECRET:
        raise ValueError(f"{SECRET_NAME} trop court : {MIN_SECRET} caractères minimum")
    return secret.encode("utf-8")


def _sign(key: bytes, *parts: bytes) -> str:
    # longueur devant chaque partie : deux découpages différents ne donnent jamais la même signature
    msg = b"".join(len(p).to_bytes(8, "big") + p for p in parts)
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def sign_request(key: bytes, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    return _sign(key, b"demande", path.encode(), timestamp.encode(), nonce.encode(), body)


def sign_reply(key: bytes, request_signature: str, body: bytes) -> str:
    return _sign(key, b"reponse", request_signature.encode(), body)


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def dump(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _no_constant(name: str):
    raise WireError(f"nombre interdit : {name}")


def load(body: bytes) -> dict:
    try:
        d = json.loads(body, parse_constant=_no_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise WireError("JSON illisible") from exc
    if not isinstance(d, dict):
        raise WireError("objet JSON attendu")
    if d.get("version") != VERSION:
        raise WireError(f"version de protocole inconnue : {d.get('version')!r} (attendue : {VERSION})")
    return d


def _number(x) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise WireError("nombre attendu")
    try:
        v = float(x)
    except OverflowError as exc:
        raise WireError("nombre trop grand") from exc
    if not math.isfinite(v):
        raise WireError("nombre non fini")
    return v


def dump_candles(candles: Sequence[Candle]) -> bytes:
    rows = [[c.time.isoformat(), c.open, c.high, c.low, c.close, c.volume, c.timeframe_seconds] for c in candles]
    return dump({"version": VERSION, "bougies": rows})


def load_candles(d: dict) -> list[Candle]:
    rows = d.get("bougies")
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_CANDLES:
        raise WireError(f"entre 1 et {MAX_CANDLES} bougies attendues")
    out: list[Candle] = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 7 or not isinstance(row[0], str):
            raise WireError("bougie mal formée")
        try:
            t = datetime.fromisoformat(row[0])
        except ValueError as exc:
            raise WireError("heure de bougie illisible") from exc
        if t.tzinfo is None:
            raise WireError("heure de bougie sans fuseau")
        if out and t <= out[-1].time:
            raise WireError("bougies non croissantes")
        out.append(Candle(t, *(_number(x) for x in row[1:6]), int(_number(row[6]))))
    return out


def dump_advice(advice: Advice, bar: datetime) -> bytes:
    return dump({"version": VERSION, "bougie": bar.isoformat(), "facteur": float(advice.factor),
                 "bloque": bool(advice.block), "raison": str(advice.reason)})  # fmt: skip


def load_advice(d: dict, bar: datetime) -> Advice:
    """Le moteur vérifie en plus que le facteur est dans ]0 ; 1]."""
    if d.get("bougie") != bar.isoformat():
        raise WireError("avis donné pour une autre bougie")
    if not isinstance(d.get("bloque"), bool) or not isinstance(d.get("raison"), str):
        raise WireError("avis mal formé")
    return Advice(_number(d.get("facteur")), d["bloque"], d["raison"][:300])
