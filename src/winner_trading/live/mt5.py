"""Adaptateur MetaTrader 5 (paquet Python `MetaTrader5`, Windows uniquement).

Le type de compte (démo ou réel) n'est pas filtré : c'est le propriétaire qui le choisit, en connectant
le terminal au compte voulu. Le moteur reste sur ce compte : si le terminal en change, plus aucun ordre
ne part jusqu'au redémarrage.
Aucun mot de passe n'est lu ni stocké ici : le terminal MT5 doit déjà être ouvert et connecté.

ATTENTION : la lecture du marché a fonctionné sur un compte démo, mais l'envoi d'ordres n'a pas encore
été validé contre un vrai terminal MT5. C'est le but de `live --test-unique` (voir docs/test-demo.md).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from ..data import Candle
from .protocol import Account, OrderRequest, OrderResult, Position, Quote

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
        self._last_tick: float | None = None
        self._server_offset: int | None = None  # heure du courtier moins UTC, en secondes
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
        return Position(p.ticket, p.symbol, side, p.volume, p.price_open, p.sl or None, opened, p.comment)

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

    # --- lecture pour le tableau de bord (voir live/etat.py) -----------------------------------
    def _measure_offset(self) -> None:
        """MT5 date tout à l'heure de son serveur. Le décalage n'est lisible que sur un prix qui vient de bouger."""
        tick = self.mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return
        if self._last_tick is not None and tick.time > self._last_tick:
            gap = tick.time - datetime.now(timezone.utc).timestamp()
            self._server_offset = round(gap / 1800) * 1800
        self._last_tick = tick.time

    def _utc(self, server_time: float) -> str:
        return datetime.fromtimestamp(server_time - (self._server_offset or 0), timezone.utc).isoformat()

    def etat(self) -> dict:
        """Compte et positions du moteur. Lève Mt5Error si la lecture échoue."""
        refusal = self._account_refusal()
        if refusal:
            raise Mt5Error(refusal)
        self._measure_offset()
        i = self.mt5.account_info()
        raw = self.mt5.positions_get(symbol=self.symbol)
        if raw is None:
            err = self.mt5.last_error()
            if err[0] != RES_S_OK:
                raise Mt5Error(f"lecture des positions impossible : {err}")
            raw = []
        return {
            "compte": {"solde": i.balance, "equite": i.equity, "devise": i.currency, "numero": i.login,
                       "demo": i.trade_mode == self.mt5.ACCOUNT_TRADE_MODE_DEMO},
            "heure_courtier": self._server_offset is None,
            "positions": [
                {"ticket": p.ticket, "actif": p.symbol, "id": p.comment, "lots": p.volume, "entree": p.price_open,
                 "sens": "achat" if p.type == self.mt5.POSITION_TYPE_BUY else "vente",
                 "actuel": p.price_current, "stop": p.sl or None, "ouvert": self._utc(p.time),
                 "pnl": p.profit + p.swap}
                for p in raw if p.magic == self.magic
            ],
        }  # fmt: skip

    def trades_fermes(self) -> list[dict]:
        """Trades du moteur entièrement fermés, y compris par le stop-loss, d'après l'historique de MT5."""
        end = datetime.now(timezone.utc) + timedelta(days=2)  # l'heure du serveur peut être en avance
        deals = self.mt5.history_deals_get(datetime(2020, 1, 1, tzinfo=timezone.utc), end)
        if deals is None:
            raise Mt5Error(f"lecture de l'historique impossible : {self.mt5.last_error()}")
        groups = defaultdict(list)
        for d in deals:
            if d.position_id:
                groups[d.position_id].append(d)
        out = []
        for ticket, ds in groups.items():
            ins = [d for d in ds if d.entry == self.mt5.DEAL_ENTRY_IN and d.magic == self.magic]
            outs = [d for d in ds if d.entry in (self.mt5.DEAL_ENTRY_OUT, self.mt5.DEAL_ENTRY_OUT_BY)]
            lots, closed = sum(d.volume for d in ins), sum(d.volume for d in outs)
            if not ins or closed < lots - 1e-9:
                continue
            last = max(outs, key=lambda d: d.time)
            out.append({
                "ticket": ticket, "actif": ins[0].symbol, "id": ins[0].comment, "lots": round(lots, 8),
                "sens": "achat" if ins[0].type == self.mt5.DEAL_TYPE_BUY else "vente",
                "entree": sum(d.price * d.volume for d in ins) / lots,
                "sortie": sum(d.price * d.volume for d in outs) / closed,
                "ouvert": self._utc(min(d.time for d in ins)), "ferme": self._utc(last.time),
                "pnl": round(sum(d.profit + d.commission + d.swap + d.fee for d in ds), 2),
                "cause": {self.mt5.DEAL_REASON_SL: "stop", self.mt5.DEAL_REASON_TP: "objectif",
                          self.mt5.DEAL_REASON_SO: "marge", self.mt5.DEAL_REASON_EXPERT: "moteur"}.get(last.reason, "manuel"),
            })  # fmt: skip
        return sorted(out, key=lambda t: t["ferme"], reverse=True)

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
            "type": self.mt5.ORDER_TYPE_BUY, "price": tick.ask, "sl": req.stop, "deviation": self.deviation,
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
                            "position": ticket, "sl": stop, "tp": 0.0})  # fmt: skip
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
