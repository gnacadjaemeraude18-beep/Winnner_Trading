"""Interface fournisseur LLM (US-4.1).

Le reste du code ne connaît que `LLMProvider`. Changer de modèle ou de fournisseur ne touche
que ce fichier. Le LLM n'a accès à AUCUN outil : il renvoie du texte, rien d'autre (US-4.7).
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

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
