"""Couche d'avis : contrat, contexte, budget et rejeu. L'avis n'exécute jamais rien."""
from .analyst import Analyst
from .context import NewsItem, PositionView, build_context, sanitize_external, wrap_external
from .prompts import PROMPT_VERSION
from .provider import (
    FakeProvider,
    LLMError,
    LLMProvider,
    LLMResponse,
)
from .schema import ADVICE_SCHEMA, Advice, neutral, parse_advice

__all__ = [
    "ADVICE_SCHEMA", "PROMPT_VERSION", "Advice", "Analyst", "FakeProvider",
    "LLMError", "LLMProvider", "LLMResponse", "NewsItem", "PositionView", "build_context",
    "neutral", "parse_advice", "sanitize_external", "wrap_external",
]
