import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from winner_trading.llm import ADVICE_SCHEMA, Analyst, LLMError, OllamaProvider, parse_advice


def good():
    return json.dumps({"direction": "long", "confiance": 0.7, "horizon": "court", "raisonnement_court": "r",
                       "facteurs_cles": [], "risques": []})


def reply(content=None, **extra):
    return {"message": {"role": "assistant", "content": content if content is not None else good()},
            "done": True, "done_reason": "stop", "prompt_eval_count": 1200, "eval_count": 90, **extra}


def test_request_shape_is_local_deterministic_and_schema_constrained():
    seen = {}

    def post(url, payload, timeout):
        seen.update(url=url, payload=payload, timeout=timeout)
        return reply()

    r = OllamaProvider("qwen3:14b", http_post=post, think=False).complete("sys", "ctx", ADVICE_SCHEMA)
    p = seen["payload"]
    assert seen["url"] == "http://localhost:11434/api/chat" and p["model"] == "qwen3:14b"
    assert p["stream"] is False and p["format"] is ADVICE_SCHEMA and p["think"] is False
    assert p["options"]["temperature"] == 0 and "seed" in p["options"]
    assert [m["role"] for m in p["messages"]] == ["system", "user"]
    assert r.input_tokens == 1200 and r.output_tokens == 90 and r.model == "qwen3:14b"
    assert parse_advice(r.text).valid


def test_think_is_not_sent_unless_requested():
    seen = {}
    OllamaProvider(http_post=lambda u, p, t: seen.update(p=p) or reply()).complete("s", "u", {})
    assert "think" not in seen["p"]


@pytest.mark.parametrize("bad", [{}, {"message": {}}, reply(content=""), reply(content="   "), "pas un dict"])
def test_empty_or_malformed_replies_become_llm_errors(bad):
    with pytest.raises(LLMError):
        OllamaProvider(http_post=lambda u, p, t: bad).complete("s", "u", {})


def test_truncated_reply_is_rejected():
    with pytest.raises(LLMError, match="tronquée"):
        OllamaProvider(http_post=lambda u, p, t: reply(done_reason="length")).complete("s", "u", {})


@pytest.mark.parametrize("exc", [ConnectionRefusedError("x"), TimeoutError("x"), OSError("x"), ValueError("x")])
def test_network_failures_become_llm_errors(exc):
    def post(u, p, t):
        raise exc

    with pytest.raises(LLMError, match="indisponible"):
        OllamaProvider(http_post=post).complete("s", "u", {})


def test_only_http_urls_are_accepted():
    with pytest.raises(ValueError):
        OllamaProvider(base_url="file:///etc/passwd")
    assert OllamaProvider(base_url="https://serveur.exemple:11434/").base_url == "https://serveur.exemple:11434"


def test_analyst_rejects_a_bad_answer_from_a_small_model():
    # un petit modèle peut renvoyer n'importe quoi : notre validation le transforme en avis neutre
    bad = OllamaProvider(http_post=lambda u, p, t: reply(content='{"direction": "acheter"}'))
    a = Analyst(bad).advise("{}")
    assert not a.valid and a.direction == "neutre"


# --- vrai échange HTTP avec un faux serveur local (chemin urllib réel) -------------------------
class _Handler(BaseHTTPRequestHandler):
    last: ClassVar[dict] = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).last = {"path": self.path, "body": body}
        out = json.dumps(reply()).encode()
        self.send_response(200 if self.path == "/api/chat" else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_real_http_roundtrip(server):
    r = OllamaProvider("m", base_url=server, timeout=5).complete("sys", "ctx", ADVICE_SCHEMA)
    assert parse_advice(r.text).valid and _Handler.last["path"] == "/api/chat"
    assert _Handler.last["body"]["messages"][1]["content"] == "ctx"


def test_real_http_error_status_becomes_llm_error(server):
    p = OllamaProvider("m", base_url=server + "/mauvais", timeout=5)
    with pytest.raises(LLMError):
        p.complete("s", "u", {})


def test_unreachable_server_becomes_llm_error():
    with pytest.raises(LLMError):
        OllamaProvider("m", base_url="http://127.0.0.1:9", timeout=2).complete("s", "u", {})
