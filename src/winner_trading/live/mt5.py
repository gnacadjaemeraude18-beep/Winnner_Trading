"""Adaptateur MetaTrader 5 (paquet Python `MetaTrader5`, Windows uniquement).

Le type de compte (démo ou réel) n'est pas filtré : c'est le propriétaire qui le choisit, en connectant
le terminal au compte voulu. Le moteur reste sur ce compte : si le terminal en change, plus aucun ordre
ne part jusqu'au redémarrage.
Aucun mot de passe n'est lu ni stocké ici : le terminal MT5 doit déjà être ouvert et connecté.

ATTENTION : la lecture du marché a fonctionné sur un compte démo, mais l'envoi d'ordres n'a pas encore
été validé contre un vrai terminal MT5. C'est le but de `live --test-unique` (voir docs/test-demo.md).
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..data import Candle
from .protocol import Account, Closure, OrderRequest, OrderResult, Position, Quote

RES_S_OK = 1  # code de mt5.last_error() quand le dernier appel a réussi
AIDE_CODES = {
    10016: "stop invalide (trop proche du prix ?)",
    10017: "trading désactivé sur ce compte ou ce symbole",
    10018: "marché fermé",
    10019: "marge insuffisante",
    10026: "trading algorithmique bloqué par le serveur du courtier",
    10027: "activer le bouton « Algo Trading » dans le terminal MT5",
    10030: "mode de remplissage refusé par le courtier",
    10031: "terminal sans connexion au serveur",
}


class Mt5Error(RuntimeError):
    pass


class Mt5Broker:
    def __init__(self, symbol: str = "XAUUSD", magic: int = 20260101, deviation: int = 20):
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:  # pragma: no cover
            raise Mt5Error("Paquet MetaTrader5 absent : pip install MetaTrader5 (Windows)") from exc
        self.mt5 = mt5
        self.last_response = ""
        self.symbol, self.magic, self.deviation = symbol, magic, deviation
        if not mt5.initialize():
            raise Mt5Error(f"MT5 injoignable : {mt5.last_error()}. Ouvrir le terminal et se connecter.")
        info = mt5.account_info()
        if info is None:
            raise Mt5Error("Aucun compte connecté dans MT5")
        self.login = info.login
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
        return [self._position(p) for p in raw if p.magic == self.magic]

    def _position(self, p) -> Position:
        side = "buy" if p.type == self.mt5.POSITION_TYPE_BUY else "sell"
        opened = datetime.fromtimestamp(p.time, timezone.utc)
        return Position(p.ticket, p.symbol, side, p.volume, p.price_open, p.sl or None, opened, p.comment,
                        p.tp or None)  # fmt: skip

    def all_positions(self, symbol: str) -> list[Position]:
        """Toutes les positions du symbole (tous `magic`). Une lecture en échec n'est jamais « aucune position »."""
        refusal = self._account_refusal()
        if refusal:
            raise Mt5Error(refusal)
        raw = self.mt5.positions_get(symbol=symbol)
        if raw is None:
            err = self.mt5.last_error()
            if err[0] != RES_S_OK:
                raise Mt5Error(f"lecture des positions impossible : {err}")
            raw = []
        return [self._position(p) for p in raw]

    def quote(self, symbol: str) -> Quote:
        info, tick = self.mt5.symbol_info(symbol), self.mt5.symbol_info_tick(symbol)
        if info is None or tick is None or tick.bid <= 0 or tick.ask <= 0:
            raise Mt5Error(f"aucune cotation pour {symbol} (marché fermé ?)")
        return Quote(tick.bid, tick.ask, info.digits, info.trade_stops_level * info.point, info.volume_min)

    def account(self) -> Account:
        i = self.mt5.account_info()
        return Account(float(i.equity), float(i.balance), i.trade_mode == self.mt5.ACCOUNT_TRADE_MODE_DEMO)

    # --- ordres -------------------------------------------------------------------------------
    def _account_refusal(self) -> str:
        """Le terminal peut changer de compte après le démarrage : revérifié avant chaque ordre."""
        info = self.mt5.account_info()
        if info is None:
            return "aucun compte connecté dans MT5"
        if info.login != self.login:
            return "le compte connecté dans MT5 a changé depuis le démarrage : refus"
        return ""

    def _send(self, request: dict):
        """Seul point d'envoi vers MT5. Retourne (accepté, réponse) et garde la réponse en clair."""
        refusal = self._account_refusal()
        if refusal:
            self.last_response = f"ordre non envoyé : {refusal}"
            return False, None
        res = self.mt5.order_send(request)
        if res is None:
            self.last_response = f"aucune réponse à l'ordre, last_error={self.mt5.last_error()}"
            return False, None
        self.last_response = f"code {res.retcode} {res.comment}"
        if res.retcode in AIDE_CODES:
            self.last_response += f" ({AIDE_CODES[res.retcode]})"
        return res.retcode == self.mt5.TRADE_RETCODE_DONE, res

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
        ok, res = self._send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": req.symbol, "volume": req.lots,
            "type": self.mt5.ORDER_TYPE_BUY, "price": tick.ask, "sl": req.stop,
            "tp": req.take_profit or 0.0, "deviation": self.deviation,
            "magic": self.magic, "comment": req.client_id[:31], "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        })  # fmt: skip
        if not ok:
            return OrderResult(req.client_id, "rejected", reason=f"refus MT5 : {self.last_response}")
        return OrderResult(req.client_id, "filled", res.order, res.price)

    def modify_stop(self, ticket: int, stop: float) -> bool:
        pos = next((p for p in self.positions(self.symbol) if p.ticket == ticket), None)
        if pos is None or (pos.stop is not None and stop < pos.stop):
            return False  # jamais élargi
        ok, _ = self._send({"action": self.mt5.TRADE_ACTION_SLTP, "symbol": self.symbol,
                            "position": ticket, "sl": stop, "tp": pos.take_profit or 0.0})  # fmt: skip
        return ok

    def close(self, ticket: int, client_id: str) -> OrderResult:
        pos = next((p for p in self.positions(self.symbol) if p.ticket == ticket), None)
        if pos is None:
            return OrderResult(client_id, "rejected", reason="position introuvable")
        tick = self.mt5.symbol_info_tick(self.symbol)
        ok, res = self._send({
            "action": self.mt5.TRADE_ACTION_DEAL, "symbol": self.symbol, "volume": pos.lots,
            "type": self.mt5.ORDER_TYPE_SELL, "position": ticket, "price": tick.bid, "deviation": self.deviation,
            "magic": self.magic, "comment": client_id[:31], "type_time": self.mt5.ORDER_TIME_GTC,
            "type_filling": self._filling(),
        })  # fmt: skip
        if not ok:
            return OrderResult(client_id, "rejected", reason=f"refus MT5 : {self.last_response}")
        return OrderResult(client_id, "filled", ticket, res.price)

    def closure(self, ticket: int | None, client_id: str) -> Closure | None:
        """Lit l'historique de MT5 : seule trace d'une sortie exécutée par le courtier (stop, objectif)."""
        if ticket is None or self._account_refusal():
            return None
        m = self.mt5
        deals = m.history_deals_get(position=ticket) or ()
        ins = [d for d in deals if d.entry == m.DEAL_ENTRY_IN]
        outs = [d for d in deals if d.entry in (m.DEAL_ENTRY_OUT, m.DEAL_ENTRY_OUT_BY)]
        lots, closed = sum(d.volume for d in ins), sum(d.volume for d in outs)
        if not ins or closed < lots - 1e-9:
            return None
        last = max(outs, key=lambda d: d.time)
        causes = {m.DEAL_REASON_SL: "stop", m.DEAL_REASON_TP: "objectif", m.DEAL_REASON_SO: "marge",
                  m.DEAL_REASON_EXPERT: "moteur"}  # fmt: skip
        return Closure(
            entry=sum(d.price * d.volume for d in ins) / lots,
            price=sum(d.price * d.volume for d in outs) / closed,
            pnl=sum(d.profit + d.commission + d.swap + d.fee for d in deals),
            cause=causes.get(last.reason, "manuel"),
            time=datetime.fromtimestamp(last.time, timezone.utc),
        )
