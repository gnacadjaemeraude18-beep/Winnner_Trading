"""Conseiller : budget d'appels, cache et rejeu déterministe (US-4.5, 4.6, 7.5).

- le même contexte avec la même version de prompt donne le même avis (cache) ;
- en mode rejeu, aucun appel réseau : un contexte inconnu donne un avis neutre invalide ;
- budget quotidien d'appels, dont une part RÉSERVÉE à la surveillance des positions ouvertes ;
- compteur de tokens et de coût estimé ; budget épuisé -> avis neutre (jamais de décision par défaut).
"""
import hashlib
import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from .analyst import Analyst
from .prompts import PROMPT_VERSION
from .schema import Advice, neutral

ENTRY, POSITION = "entree", "position"


def cache_key(context: str, prompt_version: str = PROMPT_VERSION) -> str:
    return hashlib.sha256(f"{prompt_version}\n{context}".encode()).hexdigest()


def _to_json(a: Advice) -> dict:
    d = asdict(a)
    d["key_factors"], d["risks"] = list(a.key_factors), list(a.risks)
    return d


def _from_json(d: dict) -> Advice:
    d = dict(d)
    d["key_factors"], d["risks"] = tuple(d["key_factors"]), tuple(d["risks"])
    return Advice(**d)


class Advisor:
    def __init__(
        self,
        analyst: Analyst,
        *,
        daily_budget: int = 200,
        reserved_for_positions: int = 50,
        price_in_per_mtok: float = 0.0,
        price_out_per_mtok: float = 0.0,
        replay_only: bool = False,
        total_budget: int | None = None,
    ):
        if reserved_for_positions > daily_budget:
            raise ValueError("la réserve ne peut pas dépasser le budget")
        self.analyst = analyst
        self.daily_budget = daily_budget
        self.reserved = reserved_for_positions
        self.price_in, self.price_out = price_in_per_mtok, price_out_per_mtok
        self.replay_only = replay_only
        self.total_budget = total_budget  # plafond d'appels réels sur toute la durée (backtest)
        self.calls_made = 0
        self._cache: dict[str, Advice] = {}
        self._day: date | None = None
        self._used = {ENTRY: 0, POSITION: 0}
        self.cache_hits = 0
        self.refused_budget = 0
        self.replay_misses = 0

    # -- budget ------------------------------------------------------------------
    def _roll_day(self, now: datetime) -> None:
        if self._day != now.date():
            self._day = now.date()
            self._used = {ENTRY: 0, POSITION: 0}

    def _allowed(self, purpose: str) -> bool:
        total = sum(self._used.values())
        if purpose == POSITION:
            return total < self.daily_budget
        # une entrée ne peut jamais consommer la réserve des positions ouvertes
        return self._used[ENTRY] < self.daily_budget - self.reserved

    @property
    def cost_estimate(self) -> float:
        a = self.analyst
        return (a.input_tokens * self.price_in + a.output_tokens * self.price_out) / 1_000_000

    # -- avis --------------------------------------------------------------------
    def advise(self, context: str, now: datetime, purpose: str = ENTRY) -> Advice:
        if purpose not in (ENTRY, POSITION):
            raise ValueError("purpose doit être 'entree' ou 'position'")
        key = cache_key(context)
        if key in self._cache:
            self.cache_hits += 1
            return self._cache[key]
        if self.replay_only:
            self.replay_misses += 1
            return neutral("rejeu : contexte absent de l'enregistrement")
        self._roll_day(now)
        if not self._allowed(purpose):
            self.refused_budget += 1
            return neutral("budget quotidien d'appels épuisé")
        if self.total_budget is not None and self.calls_made >= self.total_budget:
            self.refused_budget += 1
            return neutral("budget total d'appels épuisé")
        self._used[purpose] += 1
        self.calls_made += 1
        advice = self.analyst.advise(context, now)
        if advice.valid:  # une panne ne doit pas être mise en cache : on réessaiera
            self._cache[key] = advice
        return advice

    # -- enregistrement / rejeu (US-7.5) ------------------------------------------
    def save(self, path: str | Path) -> None:
        data = {k: _to_json(v) for k, v in sorted(self._cache.items())}
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def load(self, path: str | Path) -> int:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self._cache.update({k: _from_json(v) for k, v in data.items()})
        return len(data)
