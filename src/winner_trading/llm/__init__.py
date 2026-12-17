"""Couche LLM : l'analyste. Il donne un avis structuré, il n'exécute jamais rien."""
from .analyst import Analyst
from .context import NewsItem, PositionView, build_context, sanitize_external, wrap_external
from .prompts import PROMPT_VERSION
from .provider import (
    AnthropicProvider,
    FakeProvider,
    LLMError,
    LLMProvider,
    LLMResponse,
    OllamaProvider,
)
from .schema import ADVICE_SCHEMA, Advice, neutral, parse_advice

__all__ = [
    "ADVICE_SCHEMA", "PROMPT_VERSION", "Advice", "Analyst", "AnthropicProvider", "FakeProvider",
    "LLMError", "LLMProvider", "LLMResponse", "NewsItem", "OllamaProvider", "PositionView", "build_context",
    "neutral", "parse_advice", "sanitize_external", "wrap_external",
]
