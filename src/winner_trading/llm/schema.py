"""Sortie structurée obligatoire (US-4.3).

Tout ce qui n'est pas exactement conforme est rejeté : on renvoie alors un avis NEUTRE avec la
raison, jamais une décision devinée.
"""
import json
import math
from dataclasses import dataclass, field
from typing import Any

DIRECTIONS = ("long", "short", "neutre")
HORIZONS = ("court", "moyen", "long")
MAX_TEXT = 600
MAX_ITEMS = 8

ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "direction": {"type": "string", "enum": list(DIRECTIONS)},
        "confiance": {"type": "number"},
        "horizon": {"type": "string", "enum": list(HORIZONS)},
        "raisonnement_court": {"type": "string"},
        "facteurs_cles": {"type": "array", "items": {"type": "string"}},
        "risques": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["direction", "confiance", "horizon", "raisonnement_court", "facteurs_cles", "risques"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Advice:
    direction: str  # "long" | "short" | "neutre"
    confidence: float  # 0 à 1
    horizon: str
    reasoning: str
    key_factors: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()
    valid: bool = True
    error: str | None = None  # raison du rejet quand valid = False
    prompt_version: str = ""  # renseigné par l'analyste (US-4.4)
    model: str = ""
    extra: dict = field(default_factory=dict)

    def with_meta(self, prompt_version: str, model: str) -> "Advice":
        return Advice(
            self.direction, self.confidence, self.horizon, self.reasoning, self.key_factors,
            self.risks, self.valid, self.error, prompt_version, model, self.extra,
        )


def neutral(error: str) -> Advice:
    return Advice("neutre", 0.0, "court", "", valid=False, error=error)


def _strings(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS or not all(isinstance(x, str) for x in value):
        raise ValueError(f"{name} doit être une liste de {MAX_ITEMS} textes au plus")
    return tuple(x[:MAX_TEXT] for x in value)


def parse_advice(text: str) -> Advice:
    """Valide la réponse du LLM. Toute anomalie -> avis neutre invalide, avec la raison."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return neutral("JSON invalide")
    if not isinstance(data, dict):
        return neutral("la réponse n'est pas un objet JSON")
    expected = set(ADVICE_SCHEMA["required"])
    if set(data) != expected:
        return neutral(f"champs inattendus ou manquants : {sorted(set(data) ^ expected)}")
    try:
        direction, horizon = data["direction"], data["horizon"]
        if direction not in DIRECTIONS:
            raise ValueError("direction inconnue")
        if horizon not in HORIZONS:
            raise ValueError("horizon inconnu")
        conf = data["confiance"]
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not math.isfinite(conf):
            raise ValueError("confiance non numérique")
        if not 0.0 <= conf <= 1.0:
            raise ValueError("confiance hors de [0, 1]")
        reasoning = data["raisonnement_court"]
        if not isinstance(reasoning, str):
            raise TypeError("raisonnement_court doit être un texte")
        return Advice(
            direction, float(conf), horizon, reasoning[:MAX_TEXT],
            _strings(data["facteurs_cles"], "facteurs_cles"), _strings(data["risques"], "risques"),
        )
    except (ValueError, TypeError) as e:
        return neutral(str(e))
