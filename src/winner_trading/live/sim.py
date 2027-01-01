"""Broker simulé : exécution à l'ouverture suivante, spread, glissement, stop et objectif touchés dans la bougie."""

from __future__ import annotations

from dataclasses import replace

from ..costs import CostModel, Instrument
from ..data import Candle
from .protocol import Account, Closure, OrderRequest, OrderResult, Position, Quote


class SimBroker:
    def __init__(self, equity: float = 10_000.0, costs: CostModel | None = None, instrument: Instrument | None = None):
        self.last_response = ""
        self.cash = equity
        self.peak = equity
        self.costs = costs or CostModel()
        self.instrument = instrument or Instrument()
        self._candles: list[Candle] = []
        self._positions: dict[int, Position] = {}
        self._seen: dict[str, OrderResult] = {}
        self._next = 1
        self.closed: list[dict] = []
        self._pending: list[tuple[str, int | None, OrderRequest | None, str]] = []

    # --- données ------------------------------------------------------------------------------
    def feed(self, candle: Candle) -> None:
        """Nouvelle bougie terminée : exécute les ordres en attente à son ouverture, puis stops et objectifs."""
        self._candles.append(candle)
        pending, self._pending = self._pending, []
        for kind, ticket, req, cid in pending:
            if kind == "open" and req is not None:
                self._fill_open(req, candle)
            elif kind == "close" and ticket in self._positions:
                self._fill_close(ticket, candle.open - self.costs.slippage, cid, "ordre de fermeture", "moteur")
        for ticket, pos in list(self._positions.items()):
            if pos.stop is not None and candle.low <= pos.stop:
                price = min(pos.stop, candle.open) - self.costs.slippage  # gap : on sort à l'ouverture
                self._fill_close(ticket, price, "", "stop touché", "stop")
            elif pos.take_profit is not None and candle.high >= pos.take_profit:
                # stop et objectif dans la même bougie : on compte le stop, l'ordre réel est inconnu
                self._fill_close(ticket, pos.take_profit, "", "objectif touché", "objectif")

    def candles(self, symbol: str, count: int) -> list[Candle]:
        return self._candles[-count:]

    # --- compte -------------------------------------------------------------------------------
    def positions(self, symbol: str) -> list[Position]:
        return [p for p in self._positions.values() if p.symbol == symbol]

    def all_positions(self, symbol: str) -> list[Position]:
        return self.positions(symbol)

    def quote(self, symbol: str) -> Quote:
        bid = self._candles[-1].close
        return Quote(bid, bid + self.costs.spread, 2, 0.0, self.instrument.min_lot)

    def account(self) -> Account:
        last = self._candles[-1].close if self._candles else 0.0
        eq = self.cash + sum((last - p.entry) * p.lots * self.instrument.contract_size for p in self._positions.values())
        self.peak = max(self.peak, eq)
        return Account(equity=eq, balance=self.cash, demo=True)

    # --- ordres -------------------------------------------------------------------------------
    def send_order(self, req: OrderRequest) -> OrderResult:
        if req.client_id in self._seen:
            return replace(self._seen[req.client_id], status="duplicate")
        if req.stop is None:
            return self._remember(OrderResult(req.client_id, "rejected", reason="stop-loss obligatoire"))
        if req.side != "buy" or req.lots <= 0:
            return self._remember(OrderResult(req.client_id, "rejected", reason="achat seulement, lots > 0"))
        self._pending.append(("open", None, req, req.client_id))
        return self._remember(OrderResult(req.client_id, "filled", reason="exécuté à l'ouverture suivante"))

    def modify_stop(self, ticket: int, stop: float) -> bool:
        pos = self._positions.get(ticket)
        if pos is None or (pos.stop is not None and stop < pos.stop):
            return False
        self._positions[ticket] = replace(pos, stop=stop)
        return True

    def close(self, ticket: int, client_id: str) -> OrderResult:
        if client_id in self._seen:
            return replace(self._seen[client_id], status="duplicate")
        if ticket not in self._positions:
            return self._remember(OrderResult(client_id, "rejected", reason="position inconnue"))
        self._pending.append(("close", ticket, None, client_id))
        return self._remember(OrderResult(client_id, "filled", ticket=ticket, reason="fermeture à l'ouverture suivante"))

    def closure(self, ticket: int | None, client_id: str) -> Closure | None:
        d = next((d for d in reversed(self.closed) if d["id"] == client_id), None)
        return Closure(d["entry"], d["exit"], d["pnl"], d["cause"], d["time"]) if d else None

    # --- interne ------------------------------------------------------------------------------
    def _remember(self, res: OrderResult) -> OrderResult:
        self._seen[res.client_id] = res
        return res

    def _fill_open(self, req: OrderRequest, candle: Candle) -> None:
        price = candle.open + self.costs.spread + self.costs.slippage  # achat à l'ask
        if req.stop is not None and req.stop >= price:
            return  # stop invalide au prix d'exécution : ordre annulé
        ticket = self._next
        self._next += 1
        self._positions[ticket] = Position(ticket, req.symbol, req.side, req.lots, price, req.stop, candle.time, req.client_id,
                                           req.take_profit)  # fmt: skip
        self.cash -= self.costs.commission_per_lot * req.lots

    def _fill_close(self, ticket: int, price: float, client_id: str, why: str, cause: str) -> None:
        pos = self._positions.pop(ticket)
        pnl = (price - pos.entry) * pos.lots * self.instrument.contract_size - self.costs.commission_per_lot * pos.lots
        self.cash += pnl
        self.closed.append({"ticket": ticket, "entry": pos.entry, "exit": price, "pnl": pnl, "raison": why,
                            "cause": cause, "id": pos.client_id, "time": self._candles[-1].time})  # fmt: skip
