"""Bougies de marché datées : chaque bougie sait à quel moment elle est connue.

Règle anti-fuite du futur (US-1.4) : à l'instant T, on ne voit que les bougies dont la
clôture est <= T. Une bougie H1 ouverte à 10:00 n'est connue qu'à 11:00.

Les heures sont en UTC. Les exports MT5 sont à l'heure du *serveur* du broker : indiquer
`utc_offset_hours` au chargement, sinon un décalage horaire crée lui-même une fuite du futur.
"""
import bisect
import csv
import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc


class DataError(ValueError):
    """Données invalides (ordre, doublons, format)."""


@dataclass(frozen=True)
class Candle:
    time: datetime  # ouverture (UTC)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    timeframe_seconds: int = 3600

    @property
    def close_time(self) -> datetime:
        """Instant où la bougie est complète, donc connue."""
        return self.time + timedelta(seconds=self.timeframe_seconds)


class CandleSeries:
    """Suite de bougies strictement croissantes, avec accès limité au passé connu."""

    def __init__(self, candles: Sequence[Candle]):
        for prev, cur in itertools.pairwise(candles):
            if cur.time <= prev.time:
                raise DataError(f"Bougies non strictement croissantes à {cur.time.isoformat()}")
        self.candles = list(candles)
        self._close_times = [c.close_time for c in self.candles]

    def __len__(self) -> int:
        return len(self.candles)

    def visible_at(self, now: datetime) -> list[Candle]:
        """Bougies connues à l'instant `now` (clôture <= now). Jamais de donnée plus récente."""
        n = bisect.bisect_right(self._close_times, now)
        return self.candles[:n]

    def closes_visible_at(self, now: datetime) -> list[float]:
        return [c.close for c in self.visible_at(now)]


def dedupe_sorted(candles: Sequence[Candle]) -> tuple[list[Candle], int]:
    """Trie par heure et supprime les doublons (garde la dernière occurrence).

    Renvoie (bougies propres, nombre de doublons retirés). Le rejet est documenté :
    c'est à l'appelant d'enregistrer ce nombre (voir `quality.check_quality`).
    """
    by_time: dict[datetime, Candle] = {}
    for c in candles:
        by_time[c.time] = c
    clean = [by_time[t] for t in sorted(by_time)]
    return clean, len(candles) - len(clean)


def _parse_time(text: str, utc_offset_hours: float) -> datetime:
    text = text.strip()
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            naive = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise DataError(f"Heure illisible : {text!r}") from exc
        if parsed.tzinfo is not None:
            return parsed.astimezone(UTC)
        naive = parsed
    return (naive - timedelta(hours=utc_offset_hours)).replace(tzinfo=UTC)


def load_csv(path: str | Path, timeframe_seconds: int = 3600, utc_offset_hours: float = 0.0) -> list[Candle]:
    """Charge un CSV (export MT5 `<DATE> <TIME> <OPEN>...` ou colonnes `time,open,high,low,close,volume`).

    Renvoie les bougies telles que lues (non triées, doublons possibles) : passer ensuite par
    `check_quality` puis `dedupe_sorted`.
    """
    with open(path, encoding="utf-8-sig", newline="") as f:
        head = f.readline()
        f.seek(0)
        delimiter = "\t" if "\t" in head else ","
        rows = list(csv.reader(f, delimiter=delimiter))
    if not rows:
        raise DataError("Fichier vide")
    header = [h.strip().strip("<>").lower() for h in rows[0]]
    idx = {name: i for i, name in enumerate(header)}
    mt5 = "date" in idx and "time" in idx
    needed = ("open", "high", "low", "close")
    if not all(k in idx for k in needed) or not (mt5 or "time" in idx):
        raise DataError(f"Colonnes attendues : time/open/high/low/close (trouvé : {header})")
    candles = []
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or not "".join(row).strip():
            continue
        try:
            stamp = f"{row[idx['date']]} {row[idx['time']]}" if mt5 else row[idx["time"]]
            vol_key = "tickvol" if "tickvol" in idx else ("volume" if "volume" in idx else None)
            candles.append(
                Candle(
                    time=_parse_time(stamp, utc_offset_hours),
                    open=float(row[idx["open"]]),
                    high=float(row[idx["high"]]),
                    low=float(row[idx["low"]]),
                    close=float(row[idx["close"]]),
                    volume=float(row[idx[vol_key]]) if vol_key else 0.0,
                    timeframe_seconds=timeframe_seconds,
                )
            )
        except (ValueError, IndexError) as exc:
            raise DataError(f"Ligne {line_no} invalide : {row}") from exc
    return candles
