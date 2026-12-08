"""Logs structurés en JSON, avec identifiant de décision et masquage des secrets.

Un identifiant de décision relie signal, validation du risque, ordre et exécution :

    with decision_context() as decision_id:
        log_event(logger, "signal", direction="long", confiance=0.7)
        log_event(logger, "ordre", lots=0.1)   # même decision_id automatiquement
"""
import contextvars
import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

SENSITIVE_PARTS = ("key", "secret", "password", "token", "passwd", "authorization")
MASK = "***"

_decision_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("decision_id", default=None)


def new_decision_id() -> str:
    return uuid.uuid4().hex


def current_decision_id() -> str | None:
    return _decision_id.get()


@contextmanager
def decision_context(decision_id: str | None = None) -> Iterator[str]:
    """Associe un identifiant de décision à tous les logs émis dans le bloc."""
    decision_id = decision_id or new_decision_id()
    token = _decision_id.set(decision_id)
    try:
        yield decision_id
    finally:
        _decision_id.reset(token)


def redact(value):
    """Masque récursivement les valeurs dont la clé ressemble à un secret."""
    if isinstance(value, dict):
        return {
            k: MASK if any(p in str(k).lower() for p in SENSITIVE_PARTS) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(v) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "decision_id": current_decision_id(),
        }
        payload.update(redact(getattr(record, "fields", {})))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: int = logging.INFO) -> None:
    """Configure la racine : une ligne JSON par log, sur la sortie standard."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra={"fields": fields})
