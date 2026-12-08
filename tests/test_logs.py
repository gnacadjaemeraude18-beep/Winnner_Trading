import json
import logging

from winner_trading.logs import (
    JsonFormatter,
    current_decision_id,
    decision_context,
    log_event,
    redact,
)


def capture(caplog_logger_name="wt.test"):
    logger = logging.getLogger(caplog_logger_name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    lines = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(self.format(record))

    handler = Collect()
    handler.setFormatter(JsonFormatter())
    logger.handlers[:] = [handler]
    return logger, lines


def test_each_log_is_valid_json():
    logger, lines = capture()
    log_event(logger, "signal", direction="long", confiance=0.7)
    entry = json.loads(lines[0])
    assert entry["event"] == "signal"
    assert entry["direction"] == "long"
    assert entry["level"] == "INFO"
    assert entry["ts"].endswith("+00:00")


def test_decision_id_links_logs_inside_context():
    logger, lines = capture()
    log_event(logger, "avant")
    with decision_context() as did:
        log_event(logger, "signal")
        log_event(logger, "ordre")
    log_event(logger, "apres")
    entries = [json.loads(line) for line in lines]
    assert entries[0]["decision_id"] is None
    assert entries[1]["decision_id"] == entries[2]["decision_id"] == did
    assert entries[3]["decision_id"] is None
    assert current_decision_id() is None


def test_explicit_decision_id():
    with decision_context("abc123") as did:
        assert did == "abc123"
        assert current_decision_id() == "abc123"


def test_secrets_are_masked():
    logger, lines = capture()
    log_event(logger, "connexion", api_key="sk-123", user="moi", nested={"Password": "x", "ok": 1})
    entry = json.loads(lines[0])
    assert entry["api_key"] == "***"
    assert entry["user"] == "moi"
    assert entry["nested"] == {"Password": "***", "ok": 1}
    assert "sk-123" not in lines[0]


def test_redact_lists():
    assert redact([{"token": "t"}, 1]) == [{"token": "***"}, 1]


def test_exception_is_included():
    logger, lines = capture()
    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("echec")
    assert "boom" in json.loads(lines[0])["exception"]
