"""Interface fournisseur LLM (US-4.1).

Le reste du code ne connaît que `LLMProvider`. Changer de modèle ou de fournisseur ne touche
que ce fichier. Le LLM n'a accès à AUCUN outil : il renvoie du texte, rien d'autre (US-4.7).
"""
import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from ..secrets import get_secret


class LLMError(RuntimeError):
    """Échec d'un appel LLM (réseau, délai, refus, quota). Le message ne contient aucun secret."""


@dataclass(frozen=True)
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider(Protocol):
    name: str

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        """Renvoie un texte JSON conforme à `schema`, ou lève `LLMError`."""
        ...


class FakeProvider:
    """Fournisseur simulé pour les tests et le rejeu : réponses prédéfinies, aucun réseau."""

    name = "fake"

    def __init__(self, responses: list[str] | Callable[[str, str], str], model: str = "fake-1"):
        self._responses = responses
        self._model = model
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        self.calls.append((system, user))
        if callable(self._responses):
            text = self._responses(system, user)
        elif not self._responses:
            raise LLMError("FakeProvider : plus de réponse prévue")
        else:
            text = self._responses.pop(0)
        if isinstance(text, Exception):
            raise text
        return LLMResponse(text, self._model, input_tokens=len(user) // 4, output_tokens=len(text) // 4)


class AnthropicProvider:
    """Claude via le SDK officiel `anthropic` (dépendance optionnelle, importée au dernier moment).

    - la clé vient de `ANTHROPIC_API_KEY` (env ou fichier), jamais du code ;
    - sortie structurée garantie par `output_config.format` ;
    - pas de `temperature` ni de budget de réflexion : non acceptés par les modèles récents,
      la profondeur se règle avec `effort` ;
    - un refus de sécurité (`stop_reason == "refusal"`) est traité comme une panne : jamais de
      décision tirée d'une réponse refusée.
    """

    name = "anthropic"

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        *,
        effort: str = "low",
        max_tokens: int = 2000,
        timeout: float = 30.0,
        max_retries: int = 2,
        client: Any = None,
    ):
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._timeout = timeout
        self._max_retries = max_retries
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - dépend de l'installation
                raise LLMError("Le paquet 'anthropic' n'est pas installé (pip install anthropic)") from e
            key = get_secret("ANTHROPIC_API_KEY")
            self._client = anthropic.Anthropic(
                api_key=key.reveal(), timeout=self._timeout, max_retries=self._max_retries
            )
        return self._client

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        client = self._get_client()
        try:
            resp = client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except Exception as e:  # SDK : erreurs réseau, délai, 4xx, 5xx -> une seule famille d'erreur
            raise LLMError(f"Appel LLM échoué : {type(e).__name__}") from e
        if getattr(resp, "stop_reason", None) in ("refusal", "max_tokens"):
            raise LLMError(f"Réponse LLM inutilisable : {resp.stop_reason}")
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), None)
        if text is None:
            raise LLMError("Réponse LLM sans texte")
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            text,
            self.model,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
        )


def _http_post_json(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class OllamaProvider:
    """Modèle open source servi par Ollama (sur notre propre serveur) : aucun coût par appel.

    - sortie contrainte par le schéma JSON (`format`), puis revalidée par notre code ;
    - déterministe : température 0 et graine fixe (les avis sont de toute façon enregistrés pour le rejeu) ;
    - aucune clé : l'adresse du serveur est locale (`http://localhost:11434` par défaut) ;
    - un modèle lent n'est pas une erreur : le délai est large (un serveur sans carte graphique
      peut mettre plusieurs minutes), et une réponse tronquée est rejetée.
    """

    name = "ollama"

    def __init__(
        self,
        model: str = "qwen3:14b",
        *,
        base_url: str = "http://localhost:11434",
        timeout: float = 600.0,
        max_tokens: int = 800,
        seed: int = 0,
        think: bool | None = None,
        http_post: Callable[[str, dict, float], dict] | None = None,
    ):
        if urlparse(base_url).scheme not in ("http", "https"):
            raise ValueError("base_url doit commencer par http:// ou https://")
        self.model, self.base_url, self.timeout = model, base_url.rstrip("/"), timeout
        self.max_tokens, self.seed, self.think = max_tokens, seed, think
        self._post = http_post or _http_post_json

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "format": schema,
            "options": {"temperature": 0, "seed": self.seed, "num_predict": self.max_tokens},
        }
        if self.think is not None:  # modèles à « réflexion » : la couper rend l'appel bien plus rapide
            payload["think"] = self.think
        try:
            data = self._post(f"{self.base_url}/api/chat", payload, self.timeout)
        except (OSError, ValueError) as e:  # réseau, délai, HTTP, JSON illisible
            raise LLMError(f"Ollama indisponible : {type(e).__name__}") from e
        content = (data.get("message") or {}).get("content") if isinstance(data, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMError("Réponse Ollama vide")
        if data.get("done_reason") == "length":
            raise LLMError("Réponse Ollama tronquée (max_tokens trop bas)")
        return LLMResponse(content, self.model, int(data.get("prompt_eval_count") or 0), int(data.get("eval_count") or 0))
