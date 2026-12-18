"""Contrat d'un fournisseur d'avis (US-4.1) et fournisseur simulé.

Aucun fournisseur externe n'est livré : le projet n'utilise aucune IA externe, payante ou open
source. Le contrat reste pour brancher plus tard notre propre modèle. Le fournisseur n'a accès à
AUCUN outil : il renvoie un avis, rien d'autre (US-4.7).
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(RuntimeError):
    """Échec d'un appel au fournisseur d'avis (délai, refus, sortie invalide). Le message ne contient aucun secret."""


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
