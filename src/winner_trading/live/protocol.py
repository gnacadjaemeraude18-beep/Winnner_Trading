"""Messages échangés entre le moteur et un broker (US-13.2, US-9.4).

Un ordre porte un identifiant client unique : renvoyer le même identifiant ne crée jamais un
second ordre (idempotence). Tout ordre d'ouverture porte un stop-loss, sinon il est refusé.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..data import Candle


@dataclass(frozen=True)
class OrderRequest:
    client_id: str
    symbol: str
    side: str  # "buy" | "sell"
    lots: float
    stop: float | None = None
    take_profit: float | None = None


@dataclass(frozen=True)
class OrderResult:
    client_id: str
    status: str  # "filled" | "rejected" | "duplicate"
    ticket: int | None = None
    price: float | None = None
    reason: str = ""


@dataclass(frozen=True)
class Position:
    ticket: int
    symbol: str
    side: str
    lots: float
    entry: float
    stop: float | None
    opened_at: datetime
    client_id: str = ""
    take_profit: float | None = None


@dataclass(frozen=True)
class Closure:
    """Fin d'une position, quel que soit celui qui l'a fermée."""

    entry: float
    price: float
    pnl: float  # frais et swap compris quand le courtier les donne
    cause: str  # "stop" | "objectif" | "moteur" | "marge" | "manuel"
    time: datetime


@dataclass(frozen=True)
class Account:
    equity: float
    balance: float
    demo: bool


@dataclass(frozen=True)
class Quote:
    bid: float
    ask: float
    digits: int  # décimales du prix
    min_stop_distance: float  # distance minimale prix-stop imposée par le courtier
    min_lot: float


class Broker(Protocol):
    """Ce que le moteur attend d'un broker. Les bougies renvoyées sont toutes terminées."""

    def candles(self, symbol: str, count: int) -> list[Candle]: ...
    def positions(self, symbol: str) -> list[Position]: ...
    def account(self) -> Account: ...
    def send_order(self, req: OrderRequest) -> OrderResult: ...
    def modify_stop(self, ticket: int, stop: float) -> bool: ...
    def close(self, ticket: int, client_id: str) -> OrderResult: ...
    def closure(self, ticket: int | None, client_id: str) -> Closure | None:
        """Fin de la position ouverte par cet ordre. None : encore ouverte, inconnue ou lecture impossible."""
        ...


class CheckableBroker(Broker, Protocol):
    """Ce qu'il faut en plus pour le test unique (`live/ordre_unique.py`)."""

    last_response: str  # dernière réponse brute du courtier

    def quote(self, symbol: str) -> Quote: ...
    def all_positions(self, symbol: str) -> list[Position]:
        """Toutes les positions du symbole, même ouvertes à la main. Lève une erreur si la lecture échoue."""
        ...
