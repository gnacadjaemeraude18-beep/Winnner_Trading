"""Contrôle de qualité des données (US-1.2) : trous, doublons, valeurs aberrantes."""
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .data import Candle


@dataclass
class QualityReport:
    count: int = 0
    duplicates: int = 0
    unsorted: int = 0
    invalid_ohlc: list[datetime] = field(default_factory=list)
    outliers: list[datetime] = field(default_factory=list)
    gaps: list[tuple[datetime, datetime]] = field(default_factory=list)  # trous anormaux
    market_closures: int = 0  # trous attendus (week-end, pause) : non comptés comme erreurs

    @property
    def ok(self) -> bool:
        return not (self.duplicates or self.unsorted or self.invalid_ohlc or self.outliers or self.gaps)

    def summary(self) -> str:
        return (
            f"{self.count} bougies | doublons {self.duplicates} | désordre {self.unsorted} | "
            f"OHLC invalides {len(self.invalid_ohlc)} | aberrations {len(self.outliers)} | "
            f"trous anormaux {len(self.gaps)} | fermetures de marché {self.market_closures} | "
            f"{'OK' if self.ok else 'À CORRIGER'}"
        )


def _is_market_closure(start: datetime, end: datetime) -> bool:
    """Trou qui enjambe un week-end (vendredi soir → dimanche soir) : fermeture normale de l'or."""
    d = start
    while d < end:
        if d.weekday() == 5:  # samedi
            return True
        d += timedelta(hours=1)
    return False


def check_quality(candles: Sequence[Candle], max_jump_pct: float = 5.0) -> QualityReport:
    """Analyse les bougies *telles que lues* (avant tri et dédoublonnage).

    - doublon : deux bougies à la même heure ;
    - désordre : une bougie plus ancienne que la précédente ;
    - OHLC invalide : high < low, ou open/close hors de [low, high], ou prix <= 0 ;
    - aberration : close qui saute de plus de `max_jump_pct` % par rapport à la précédente ;
    - trou : bougies manquantes (hors week-end, compté à part).
    """
    r = QualityReport(count=len(candles))
    seen: set[datetime] = set()
    prev: Candle | None = None
    for c in candles:
        if c.time in seen:
            r.duplicates += 1
        seen.add(c.time)
        if not (c.low > 0 and c.low <= min(c.open, c.close) and c.high >= max(c.open, c.close)):
            r.invalid_ohlc.append(c.time)
        if prev is not None:
            if c.time < prev.time:
                r.unsorted += 1
            elif c.time > prev.time:
                if abs(c.close - prev.close) / prev.close * 100 > max_jump_pct:
                    r.outliers.append(c.time)
                if c.time - prev.time > timedelta(seconds=c.timeframe_seconds):
                    if _is_market_closure(prev.close_time, c.time):
                        r.market_closures += 1
                    else:
                        r.gaps.append((prev.close_time, c.time))
        prev = c
    return r
