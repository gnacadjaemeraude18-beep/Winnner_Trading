"""Adaptateur MetaTrader 5 (paquet Python `MetaTrader5`, Windows uniquement).

Sécurité : ce broker **refuse de fonctionner sur un compte réel**. Il n'y a volontairement aucune
option pour l'autoriser tant que le paper et la démo n'ont pas validé les critères de sortie (US-8.4).
Aucun mot de passe n'est lu ni stocké ici : le terminal MT5 doit déjà être ouvert et connecté.

ATTENTION : cet adaptateur n'a pas pu être exécuté contre un vrai terminal MT5 au moment de son
écriture. Il est écrit d'après la documentation du paquet ; à valider sur le compte démo.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..data import Candle
from .protocol import Account, OrderRequest, OrderResult, Position


class Mt5Error(RuntimeError):
    pass


class Mt5Broker:
    def __init__(self, symbol: str = "XAUUSD", magic: int = 20260101, deviation: int = 20):
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:  # pragma: no cover
            raise Mt5Error("Paquet MetaTrader5 absent : pip install MetaTrader5 (Windows)") from exc
        self.mt5 = mt5
        self.symbol, self.magic, self.deviation = symbol, magic, deviation
        if not mt5.initialize():
            raise Mt5Error(f"MT5 injoignable : {mt5.last_error()}. Ouvrir le terminal et se connecter.")
        info = mt5.account_info()
        if info is None:
            raise Mt5Error("Aucun compte connecté dans MT5")
        if info.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
            mt5.shutdown()
            raise Mt5Error("Compte réel détecté : refus. Ce moteur ne tourne que sur un compte DÉMO.")
        if not mt5.symbol_select(symbol, True):
            raise Mt5Error(f"Symbole {symbol} introuvable chez ce courtier (vérifier le nom exact)")

    # --- lecture ------------------------------------------------------------------------------
    def candles(self, symbol: str, count: int) -> list[Candle]:
        # début à 1 : on saute la bougie en cours de formation, seules les bougies terminées servent
        rates = self.mt5.copy_rates_from_pos(symbol, self.mt5.TIMEFRAME_H1, 1, count)
        if rates is None or len(rates) == 0:
            return []
        return [
            Candle(datetime.fromtimestamp(int(r["time"]), timezone.utc), float(r["open"]), float(r["high"]),
                   float(r["low"]), float(r["close"]), float(r["tick_volume"]), 3600)
            for r in rates
        ]  # fmt: skip

    def positions(self, symbol: str) -> list[Position]:
        raw = self.mt5.positions_get(symbol=symbol) or []
        return [
            Position(p.ticket, p.symbol, "buy" if p.type == self.mt5.POSITION_TYPE_BUY else "sell", p.volume,
                     p.price_open, p.sl or None, datetime.fromtimestamp(p.time, timezone.utc), p.comment)
            for p in raw if p.magic == self.magic
        ]  # fmt: skip

    def account(self) -> Account:
        i = self.mt5.account_info()
        return Account(float(i.equity), float(i.balance), i.trade_mode == self.mt5.ACCOUNT_TRADE_MODE_DEMO)

    # --- ordres -------------------------------------------------------------------------------
    def _filling(self) -> int:
        mode = self.mt5.symbol_info(self.symbol).filling_mode
        if mode & 2:
            return self.mt5.ORDER_FILLING_IOC
        if mode & 1:
            return self.mt5.ORDER_FILLING_FOK
        return self.mt5.ORDER_FILLING_RETURN

    def _already_sent(self, client_id: str) -> bool:
        return any(p.comment == client_id[:31] for p in (self.mt5.positions_get(symbol=self.symbol) or []))

    def send_order(self, req: OrderRequest) -> OrderResult:
        if req.stop is None:
            return OrderResult(req.client_id, "rejected", reason="stop-loss obligatoire")
        if req.side != "buy":
            return OrderResult(req.client_id, "rejected", reason="achat seulement")
        if self._already_sent(req.client_id):
            return OrderResult(req.client_id, "duplicate", reason="identifiant déjà envoyé")
        tick = self.mt5.symbol_info_tick(req.symbol)
        res = self.mt5.order_send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": req.symbol, "volume": req.lots,
            "type": self.mt5.ORDER_TYPE_BUY, "price": tick.ask, "sl": req.stop, "deviation": self.deviation,
            "magic": self.magic, "comment": req.client_id[:31], "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        })  # fmt: skip
        if res is None or res.retcode != self.mt5.TRADE_RETCODE_DONE:
            return OrderResult(req.client_id, "rejected", reason=f"refus MT5 : {getattr(res, 'retcode', None)} {getattr(res, 'comment', '')}")
        return OrderResult(req.client_id, "filled", res.order, res.price)

    def modify_stop(self, ticket: int, stop: float) -> bool:
        pos = next((p for p in self.positions(self.symbol) if p.ticket == ticket), None)
        if pos is None or (pos.stop is not None and stop < pos.stop):
            return False  # jamais élargi
        res = self.mt5.order_send({"action": self.mt5.TRADE_ACTION_SLTP, "symbol": self.symbol,
                                   "position": ticket, "sl": stop, "tp": 0.0})  # fmt: skip
        return res is not None and res.retcode == self.mt5.TRADE_RETCODE_DONE

    def close(self, ticket: int, client_id: str) -> OrderResult:
        pos = next((p for p in self.positions(self.symbol) if p.ticket == ticket), None)
        if pos is None:
            return OrderResult(client_id, "rejected", reason="position introuvable")
        tick = self.mt5.symbol_info_tick(self.symbol)
        res = self.mt5.order_send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": pos.lots,
            "type": self.mt5.ORDER_TYPE_SELL, "position": ticket, "price": tick.bid, "deviation": self.deviation,
            "magic": self.magic, "comment": client_id[:31], "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        })  # fmt: skip
        if res is None or res.retcode != self.mt5.TRADE_RETCODE_DONE:
            return OrderResult(client_id, "rejected", reason=f"refus MT5 : {getattr(res, 'retcode', None)}")
        return OrderResult(client_id, "filled", ticket, res.price)
