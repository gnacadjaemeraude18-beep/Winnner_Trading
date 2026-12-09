"""Construction du contexte (US-4.2) et isolation du texte externe (US-4.7).

- uniquement des données connues à l'instant `now` (bougies clôturées, actualités déjà publiées) ;
- taille bornée, format stable (clés triées) -> mêmes données = même texte = rejeu déterministe ;
- le texte externe est nettoyé, tronqué et balisé : c'est de la donnée, pas une consigne.
"""
import json
import re
from dataclasses import dataclass
from datetime import datetime

from ..data import CandleSeries
from ..indicators import atr, ema, rsi, sma

TAG_OPEN, TAG_CLOSE = "<donnee_externe>", "</donnee_externe>"
MAX_NEWS = 5
MAX_NEWS_CHARS = 400
_ANGLE = re.compile(r"[<>]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass(frozen=True)
class NewsItem:
    published_at: datetime
    source: str
    text: str


@dataclass(frozen=True)
class PositionView:
    side: str  # "long"
    entry: float
    stop: float
    lots: float
    opened_at: datetime


def sanitize_external(text: str, limit: int = MAX_NEWS_CHARS) -> str:
    """Retire chevrons et caractères de contrôle, borne la longueur : le texte ne peut ni fermer
    la balise d'isolation ni en ouvrir une fausse."""
    text = _CTRL.sub(" ", _ANGLE.sub(" ", text))
    return " ".join(text.split())[:limit]


def wrap_external(text: str) -> str:
    return f"{TAG_OPEN}{sanitize_external(text)}{TAG_CLOSE}"


def _last(values: list, nd: int = 2):
    v = values[-1] if values else None
    return None if v is None else round(v, nd)


def build_context(
    series: CandleSeries,
    now: datetime,
    *,
    news: list[NewsItem] | None = None,
    position: PositionView | None = None,
    n_candles: int = 24,
) -> str:
    """Texte JSON stable, borné, sans aucune donnée postérieure à `now`."""
    visible = series.visible_at(now)
    if not visible:
        raise ValueError("aucune bougie clôturée avant 'now'")
    closes = [c.close for c in visible]
    recent = visible[-n_candles:]
    ctx = {
        "instant": now.isoformat(),
        "dernieres_bougies": [
            [c.time.isoformat(), round(c.open, 2), round(c.high, 2), round(c.low, 2), round(c.close, 2)]
            for c in recent
        ],
        "indicateurs": {
            "sma20": _last(sma(closes, 20)),
            "ema50": _last(ema(closes, 50)),
            "rsi14": _last(rsi(closes, 14)),
            "atr14": _last(atr([c.high for c in visible], [c.low for c in visible], closes, 14)),
        },
        "position_ouverte": None
        if position is None
        else {
            "sens": position.side,
            "entree": position.entry,
            "stop": position.stop,
            "lots": position.lots,
            "ouverte_le": position.opened_at.isoformat(),
            "prix_actuel": round(closes[-1], 2),
        },
        "actualites": [
            {"publie_le": n.published_at.isoformat(), "source": n.source[:40], "texte": wrap_external(n.text)}
            for n in sorted((n for n in (news or []) if n.published_at <= now), key=lambda n: n.published_at)[
                -MAX_NEWS:
            ]
        ],
    }
    return json.dumps(ctx, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
