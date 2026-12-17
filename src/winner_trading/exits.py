"""Règles de sortie (Epic 14) : un trade peut se fermer avant son stop ou son take-profit.

L'IA recommande, le bot exécute, le moteur de risque garde le veto. Rien ici n'envoie d'ordre :
ce module décide QUELLE sortie s'applique, jamais comment l'exécuter.
"""
import logging
from dataclasses import dataclass
from enum import IntEnum

log = logging.getLogger("winner_trading.exits")


class ExitCause(IntEnum):
    """Catalogue fermé des causes de sortie. Plus le nombre est petit, plus la priorité est haute (US-14.1)."""

    CIRCUIT_BREAKER = 1  # coupe-circuit ou limite de perte
    STOP_LOSS = 2
    WATCHDOG = 3  # chien de garde : plus de surveillance IA
    MAJOR_EVENT = 4
    BOT_RULE = 5
    AI_ADVICE = 6
    TAKE_PROFIT = 7
    MAX_DURATION = 8


@dataclass(frozen=True)
class ExitRequest:
    cause: ExitCause
    action: str = "close"  # "close" ou "reduce"
    fraction: float = 1.0  # part de la position concernée
    detail: str = ""

    def __post_init__(self):
        if self.action not in ("close", "reduce"):
            raise ValueError("action doit être 'close' ou 'reduce'")
        if not 0.0 < self.fraction <= 1.0:
            raise ValueError("fraction doit être dans ]0, 1]")


def resolve_exit(requests: list[ExitRequest]) -> ExitRequest | None:
    """La cause la plus prioritaire l'emporte. À priorité égale, la plus grosse fermeture.
    L'avis de l'IA ne peut jamais retarder ni annuler une sortie plus prioritaire."""
    if not requests:
        return None
    return min(requests, key=lambda r: (r.cause, -r.fraction))


# --- stop-loss : jamais élargi (US-14.2) -----------------------------------------
@dataclass(frozen=True)
class StopDecision:
    stop: float  # stop à garder après la demande
    accepted: bool
    reason: str


def tighten_stop(current: float, proposed: float, price: float) -> StopDecision:
    """Position longue : le stop ne peut que monter, et rester sous le prix actuel.
    Toute tentative d'élargir est refusée et journalisée, qu'elle vienne du bot ou de l'IA."""
    if proposed < current:
        log.warning("stop_elargissement_refuse", extra={"actuel": current, "propose": proposed})
        return StopDecision(current, False, "élargir le stop est interdit")
    if proposed >= price:
        return StopDecision(current, False, "le stop doit rester sous le prix actuel")
    if proposed == current:
        return StopDecision(current, False, "stop inchangé")
    return StopDecision(proposed, True, "stop resserré")


def breakeven_stop(entry: float) -> float:
    return entry


def trailing_stop(highest_price: float, atr_value: float, multiple: float = 2.0) -> float:
    """Stop suiveur : `multiple` fois l'ATR sous le plus haut atteint."""
    return highest_price - multiple * atr_value


# --- configuration -----------------------------------------------------------------
@dataclass(frozen=True)
class ExitConfig:
    take_profit: str = "r_multiple"  # "none" | "fixed" | "r_multiple"
    take_profit_value: float = 2.0  # prix pour "fixed", multiple du risque pour "r_multiple"
    partial_at_r: float | None = 1.0  # sortie partielle à ce multiple du risque
    partial_fraction: float = 0.5
    max_bars: int | None = None  # durée maximale en bougies
    min_progress_r: float = 0.5  # progression minimale exigée à l'échéance
    ai_exit_threshold: float = 0.8  # supérieur au seuil d'entrée (US-14.4)
    ai_confirmations: int = 2  # examens consécutifs nécessaires
    min_bars_between_flips: int = 3  # anti-bascule (US-14.5)
    max_ai_exits_per_trade: int = 2

    def __post_init__(self):
        if self.take_profit not in ("none", "fixed", "r_multiple"):
            raise ValueError("take_profit inconnu")
        if not 0.0 < self.partial_fraction < 1.0:
            raise ValueError("partial_fraction doit être dans ]0, 1[")
        if not 0.0 < self.ai_exit_threshold <= 1.0:
            raise ValueError("ai_exit_threshold doit être dans ]0, 1]")
        if self.ai_confirmations < 1 or self.min_bars_between_flips < 0 or self.max_ai_exits_per_trade < 1:
            raise ValueError("paramètres d'anti-bascule invalides")

    @classmethod
    def from_dict(cls, d: dict | None) -> "ExitConfig":
        return cls(**(d or {}))

    def check_against_entry(self, entry_threshold: float) -> None:
        """Le seuil de sortie par l'IA doit être plus exigeant que le seuil d'entrée."""
        if self.ai_exit_threshold <= entry_threshold:
            raise ValueError("ai_exit_threshold doit dépasser le seuil de confiance d'entrée")


def take_profit_price(entry: float, stop: float, cfg: ExitConfig) -> float | None:
    if cfg.take_profit == "none":
        return None
    if cfg.take_profit == "fixed":
        return entry + cfg.take_profit_value
    return entry + cfg.take_profit_value * (entry - stop)


def partial_due(entry: float, initial_stop: float, price: float, cfg: ExitConfig, already_done: bool) -> bool:
    """Sortie partielle une seule fois ; ensuite le stop passe au point mort (`breakeven_stop`)."""
    if cfg.partial_at_r is None or already_done:
        return False
    return price >= entry + cfg.partial_at_r * (entry - initial_stop)


def duration_exit(bars_open: int, entry: float, initial_stop: float, price: float, cfg: ExitConfig) -> ExitRequest | None:
    """Ferme un trade trop long qui n'a pas assez progressé (US-14.6)."""
    if cfg.max_bars is None or bars_open < cfg.max_bars:
        return None
    risk = entry - initial_stop
    progress = (price - entry) / risk if risk > 0 else 0.0
    if progress >= cfg.min_progress_r:
        return None
    return ExitRequest(ExitCause.MAX_DURATION, detail=f"{bars_open} bougies, progression {progress:.2f}R")


# --- sortie sur avis de l'IA : seuil, confirmations, anti-bascule (US-14.4, 14.5) -------
class AiExitGate:
    """Filtre les avis « réduire » / « clôturer » d'un trade. Un état par trade.

    Anti-bascule : un changement d'avis qui survient moins de `min_bars_between_flips` bougies après le
    changement précédent est ignoré (il ne compte ni comme confirmation ni comme annulation)."""

    def __init__(self, cfg: ExitConfig):
        self.cfg = cfg
        self._streak = 0
        self._last_opinion: str | None = None  # "sortir" | "garder"
        self._last_flip_bar: int | None = None
        self.ai_exits = 0

    def update(self, wants_exit: bool, confidence: float, bar: int, *, critical: bool = False) -> ExitRequest | None:
        opinion = "sortir" if wants_exit and confidence >= self.cfg.ai_exit_threshold else "garder"
        flipped = self._last_opinion is not None and opinion != self._last_opinion
        too_soon = self._last_flip_bar is not None and bar - self._last_flip_bar < self.cfg.min_bars_between_flips
        if flipped and not critical and too_soon:
            return None  # changement d'avis trop rapproché du précédent : ignoré, rien n'est modifié
        if flipped:
            self._last_flip_bar = bar
        self._last_opinion = opinion
        self._streak = self._streak + 1 if opinion == "sortir" else 0
        if opinion != "sortir" or self.ai_exits >= self.cfg.max_ai_exits_per_trade:
            return None
        if self._streak < self.cfg.ai_confirmations and not critical:
            return None
        self.ai_exits += 1
        self._streak = 0
        return ExitRequest(ExitCause.AI_ADVICE, detail=f"avis IA confirmé (confiance {confidence:.2f})")


class ReentryGuard:
    """Pas de réouverture trop vite après une sortie (US-14.5)."""

    def __init__(self, min_bars: int):
        self.min_bars = min_bars
        self._exit_bar: int | None = None

    def record_exit(self, bar: int) -> None:
        self._exit_bar = bar

    def allowed(self, bar: int) -> bool:
        return self._exit_bar is None or bar - self._exit_bar >= self.min_bars
