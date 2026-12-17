"""Surveillance continue des positions ouvertes et chien de garde (US-4.9, US-5.5).

Règle absolue : une position n'est jamais sans surveillance de l'IA. Si l'IA ne répond plus :
1. au-delà de `max_gap` : alerte, plus aucune nouvelle entrée, gestion prudente
   (stop resserré, réduction partielle) ;
2. au-delà de `final_limit` : politique de repli, par défaut la clôture ;
3. dès qu'un examen IA valide arrive, retour à la normale.

L'IA ne fait que conseiller : ce module renvoie des demandes de sortie et un stop resserré
éventuel ; l'ordre passe par le bot et le moteur de risque, qui garde son veto.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from .data import CandleSeries
from .exits import AiExitGate, ExitCause, ExitConfig, ExitRequest, resolve_exit, tighten_stop
from .indicators import atr
from .llm.advisor import POSITION, Advisor
from .llm.context import NewsItem, PositionView, build_context
from .llm.schema import Advice

log = logging.getLogger("winner_trading.supervision")

KEEP, TIGHTEN, REDUCE, CLOSE = "garder", "resserrer_stop", "reduire", "cloturer"


def position_action(advice: Advice) -> str:
    """Traduit un avis en recommandation pour une position LONGUE.
    L'IA propose seulement : garder, resserrer, réduire ou clôturer. Jamais d'ordre, jamais d'élargissement."""
    if not advice.valid or advice.direction == "long":
        return KEEP
    if advice.direction == "neutre":
        return TIGHTEN if advice.confidence >= 0.5 else KEEP
    return CLOSE if advice.confidence >= 0.8 else REDUCE  # direction « short »


@dataclass(frozen=True)
class Review:
    time: datetime
    advice: Advice
    action: str  # recommandation enregistrée avec la position (US-4.9)


class WatchStatus(Enum):
    OK = "ok"
    DEGRADED = "degrade"  # surveillance perdue : prudence, aucune entrée
    EXPIRED = "expire"  # limite finale dépassée : repli


class SupervisionWatchdog:
    def __init__(self, max_gap: timedelta, final_limit: timedelta, fallback: str = "close"):
        if not timedelta(0) < max_gap < final_limit:
            raise ValueError("il faut 0 < max_gap < final_limit")
        if fallback not in ("close", "reduce"):
            raise ValueError("fallback doit être 'close' ou 'reduce'")
        self.max_gap, self.final_limit, self.fallback = max_gap, final_limit, fallback
        self._last_ok: datetime | None = None

    @classmethod
    def from_dict(cls, d: dict | None) -> "SupervisionWatchdog":
        d = d or {}
        return cls(
            timedelta(minutes=d.get("max_gap_minutes", 120)),
            timedelta(minutes=d.get("final_limit_minutes", 300)),
            d.get("fallback", "close"),
        )

    def start(self, opened_at: datetime) -> None:
        self._last_ok = opened_at

    def record_review(self, when: datetime) -> None:
        """À appeler uniquement pour un examen IA VALIDE : reprise automatique."""
        self._last_ok = when

    def status(self, now: datetime, position_open: bool) -> WatchStatus:
        if not position_open or self._last_ok is None:
            return WatchStatus.OK
        gap = now - self._last_ok
        if gap > self.final_limit:
            return WatchStatus.EXPIRED
        return WatchStatus.DEGRADED if gap > self.max_gap else WatchStatus.OK

    def entries_allowed(self, now: datetime, position_open: bool) -> bool:
        return self.status(now, position_open) is WatchStatus.OK


def review_due(
    now: datetime, last_review: datetime | None, *, new_candle: bool, event: bool, every: timedelta
) -> bool:
    """Réexamen à chaque nouvelle bougie, à chaque événement, et au moins toutes les `every`."""
    return new_candle or event or last_review is None or now - last_review >= every


@dataclass(frozen=True)
class SupervisionResult:
    exit: ExitRequest | None
    new_stop: float | None
    entries_allowed: bool
    status: WatchStatus
    review: Review | None
    alert: str | None = None


class PositionSupervisor:
    """Surveille UNE position ouverte, pas à pas."""

    def __init__(
        self,
        advisor: Advisor,
        watchdog: SupervisionWatchdog,
        exit_cfg: ExitConfig,
        *,
        review_every: timedelta = timedelta(minutes=30),
    ):
        self.advisor, self.watchdog = advisor, watchdog
        self.gate = AiExitGate(exit_cfg)
        self.review_every = review_every
        self.last_review: Review | None = None
        self.reviews: list[Review] = []
        self._degraded_reduced = False
        self._alerted = False

    def open(self, opened_at: datetime) -> None:
        self.watchdog.start(opened_at)

    def step(
        self,
        series: CandleSeries,
        now: datetime,
        bar: int,
        position: PositionView,
        *,
        price: float,
        news: list[NewsItem] | None = None,
        event: bool = False,
        critical_event: bool = False,
        new_candle: bool = True,
        circuit_breaker: bool = False,
        other_requests: list[ExitRequest] | None = None,
    ) -> SupervisionResult:
        requests = list(other_requests or [])
        if circuit_breaker:
            requests.append(ExitRequest(ExitCause.CIRCUIT_BREAKER, detail="limite de perte atteinte"))
        review: Review | None = None
        proposed_stop: float | None = None
        visible = series.visible_at(now)
        vol = atr([c.high for c in visible], [c.low for c in visible], [c.close for c in visible], 14)[-1]

        last_t = self.last_review.time if self.last_review else None
        if review_due(now, last_t, new_candle=new_candle, event=event or critical_event, every=self.review_every):
            ctx = build_context(series, now, news=news, position=position)
            advice = self.advisor.advise(ctx, now, POSITION)
            review = Review(now, advice, position_action(advice))
            if advice.valid:  # seul un examen valide remet le chien de garde à zéro
                self.watchdog.record_review(now)
                self.last_review = review
                self.reviews.append(review)
                wants_exit = review.action in (REDUCE, CLOSE)
                req = self.gate.update(wants_exit, advice.confidence, bar, critical=critical_event)
                if req is not None:
                    requests.append(
                        ExitRequest(req.cause, "close" if review.action == CLOSE else "reduce",
                                    1.0 if review.action == CLOSE else 0.5, req.detail)
                    )
                if review.action == TIGHTEN and vol:
                    proposed_stop = price - 1.5 * vol
            else:
                log.warning("examen_ia_invalide", extra={"erreur": advice.error})

        status = self.watchdog.status(now, True)
        alert = None
        if status is WatchStatus.DEGRADED:
            alert = "surveillance IA perdue : gestion prudente, aucune nouvelle entrée"
            if vol:
                proposed_stop = max(proposed_stop or float("-inf"), price - 1.0 * vol)
            if not self._degraded_reduced:
                self._degraded_reduced = True
                requests.append(ExitRequest(ExitCause.WATCHDOG, "reduce", 0.5, "surveillance IA perdue"))
        elif status is WatchStatus.EXPIRED:
            alert = "surveillance IA perdue au-delà de la limite finale : repli"
            requests.append(ExitRequest(
                ExitCause.WATCHDOG, self.watchdog.fallback, 1.0 if self.watchdog.fallback == "close" else 0.5,
                "limite finale dépassée"))
        else:
            self._degraded_reduced = False
        if alert and not self._alerted:
            log.error("chien_de_garde", extra={"statut": status.value})
        self._alerted = alert is not None

        new_stop = None
        if proposed_stop is not None and proposed_stop > float("-inf"):
            decision = tighten_stop(position.stop, proposed_stop, price)
            new_stop = decision.stop if decision.accepted else None
        return SupervisionResult(resolve_exit(requests), new_stop, status is WatchStatus.OK, status, review, alert)
