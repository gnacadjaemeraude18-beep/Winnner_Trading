"""Analyste : transforme un contexte en avis validé, sans jamais lever d'exception (US-4.3, 4.4).

Une panne, un refus ou une sortie invalide donnent un avis neutre invalide, avec la raison :
le bot n'ouvre alors aucune position (US-4.5) et la surveillance applique son repli (US-5.5).
"""
import logging
from datetime import datetime

from .prompts import PROMPT_VERSION, SYSTEM_PROMPT
from .provider import LLMError, LLMProvider
from .schema import ADVICE_SCHEMA, Advice, neutral, parse_advice

log = logging.getLogger("winner_trading.llm")


class Analyst:
    def __init__(self, provider: LLMProvider):
        self.provider = provider
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        self.failures = 0  # appels en échec ou sorties invalides

    def advise(self, context: str, now: datetime | None = None) -> Advice:
        try:
            resp = self.provider.complete(SYSTEM_PROMPT, context, ADVICE_SCHEMA)
        except LLMError as e:
            self.failures += 1
            log.warning("llm_indisponible", extra={"erreur": str(e), "prompt": PROMPT_VERSION})
            return neutral(f"LLM indisponible : {e}").with_meta(PROMPT_VERSION, getattr(self.provider, "name", ""))
        self.calls += 1
        self.input_tokens += resp.input_tokens
        self.output_tokens += resp.output_tokens
        advice = parse_advice(resp.text)
        if not advice.valid:
            self.failures += 1
            log.warning("sortie_llm_invalide", extra={"erreur": advice.error, "prompt": PROMPT_VERSION})
        return advice.with_meta(PROMPT_VERSION, resp.model)
