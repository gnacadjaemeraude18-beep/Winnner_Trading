"""Moteur de décision en direct, appelé une fois par bougie terminée.

Deux règles au choix (`EngineConfig.strategy`), testées en recherche, non prouvées, achat seulement :
- « tendance » (défaut) : acheter quand le prix est au-dessus de sa moyenne mobile des 200 dernières
  bougies, sortir quand il repasse dessous ;
- « cassure » : acheter la cassure d'une résistance, stop et objectif fixes (voir `cassure.py`).

Garde-fous, dans cet ordre : stop-loss obligatoire sur chaque ordre, taille déduite du risque choisi,
moteur de risque (droit de veto), arrêt d'urgence (fichier KILL), pas de levier par défaut.
Chaque décision est écrite dans un journal JSONL.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..costs import Instrument
from ..data import Candle
from ..exits import ReentryGuard, tighten_stop, trailing_stop
from ..indicators import atr, sma
from ..risk import AccountState, Order, RiskEngine, RiskLimits, position_size
from .cassure import Cassure, detecter
from .protocol import Broker, OrderRequest
from .suivi import SuiviTrades

log = logging.getLogger("winner_trading.live")
STRATEGIES = ("tendance", "cassure")
PREFIXE_CASSURE = "cass-"  # dans l'identifiant de l'ordre : chaque position garde les règles de sa stratégie


@dataclass(frozen=True)
class EngineConfig:
    symbol: str = "XAUUSD"
    risk_per_trade: float = 0.01  # choisi par l'utilisateur, borné par `risk_cap`
    risk_cap: float = 0.03  # plafond serveur : le dashboard ne peut pas le dépasser
    sma_period: int = 200
    atr_period: int = 14
    stop_atr: float = 4.0  # stop initial = prix - stop_atr x ATR
    trail_atr: float = 6.0  # stop suiveur = plus haut - trail_atr x ATR (ne fait que monter)
    reentry_bars: int = 3
    max_exposure: float = 1.0  # 1.0 = pas de levier
    strategy: str = "tendance"
    target_r: float = 3.0  # objectif de la cassure, en multiple du risque

    def __post_init__(self):
        if self.strategy not in STRATEGIES:
            raise ValueError(f"stratégie inconnue : {self.strategy}")
        if not 0 < self.risk_per_trade <= self.risk_cap:
            raise ValueError(f"risque {self.risk_per_trade:.2%} hors de ]0 ; plafond {self.risk_cap:.2%}]")
        if self.trail_atr < self.stop_atr:
            raise ValueError("le stop suiveur ne doit pas être plus serré que le stop initial")

    @property
    def history_needed(self) -> int:
        return self.sma_period + 5


class Journal:
    """Une ligne JSON par événement, ajoutée à la suite (audit de chaque décision)."""

    def __init__(self, path: str | Path | None, only: tuple[str, ...] | None = None):
        self.path = Path(path) if path else None
        self.only = only  # None = tout écrire ; sinon seulement ces événements
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields) -> None:
        if self.only is not None and event not in self.only:
            return
        rec = {"t": datetime.now().astimezone().isoformat(timespec="seconds"), "evenement": event, **fields}
        log.info("%s %s", event, fields)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


class LiveEngine:
    def __init__(
        self,
        broker: Broker,
        cfg: EngineConfig | None = None,
        *,
        instrument: Instrument | None = None,
        limits: RiskLimits | None = None,
        journal: Journal | None = None,
        kill_file: str | Path | None = "KILL",
    ):
        self.broker = broker
        self.cfg = cfg or EngineConfig()
        self.instrument = instrument or Instrument(name=self.cfg.symbol)
        self.risk = RiskEngine(limits or RiskLimits(max_risk_per_trade=self.cfg.risk_cap, max_exposure=self.cfg.max_exposure))
        self.journal = journal or Journal(None)
        self.kill_file = Path(kill_file) if kill_file else None
        self.suivi = SuiviTrades(broker, self.journal, self.cfg.symbol)
        self.guard = ReentryGuard(self.cfg.reentry_bars)
        self.last_bar: datetime | None = None
        self.bar_count = 0
        self.highest: dict[int, float] = {}
        self.day_start: tuple[str, float] | None = None
        self.week_start: tuple[str, float] | None = None
        self.peak = 0.0
        self.running = True  # Stop IA (US-13.9) : False = plus aucune nouvelle position

    # --- une bougie terminée -------------------------------------------------------------------
    def step(self) -> str:
        """Retourne ce qui s'est passé : 'rien', 'nouvelle_bougie', 'ouverture', 'fermeture', 'arret'..."""
        candles = self.broker.candles(self.cfg.symbol, self.cfg.history_needed + 50)
        if not candles:
            return "pas_de_donnees"
        bar = candles[-1]
        if self.last_bar is not None and bar.time <= self.last_bar:
            return "rien"
        self.last_bar = bar.time
        self.bar_count += 1
        acct = self.broker.account()
        self._track_account(bar, acct.equity)
        positions = self.broker.positions(self.cfg.symbol)
        self.suivi.actualiser(positions, bar)

        if self.kill_file and self.kill_file.exists():
            for p in positions:
                self.broker.close(p.ticket, f"kill-{p.ticket}-{bar.time:%Y%m%d%H}")
                self.suivi.motif(p.ticket, "arrêt d'urgence")
            self.running = False
            self.suivi.actualiser(self.broker.positions(self.cfg.symbol), bar)
            self.journal.write("arret_urgence", positions_fermees=len(positions))
            return "arret"
        if len(candles) < self.cfg.history_needed:
            self.journal.write("historique_insuffisant", disponibles=len(candles))
            return "nouvelle_bougie"

        closes = [c.close for c in candles]
        ma = sma(closes, self.cfg.sma_period)[-1]
        a = atr([c.high for c in candles], [c.low for c in candles], closes, self.cfg.atr_period)[-1]
        if ma is None or a is None or a <= 0:
            return "nouvelle_bougie"
        above = bar.close > ma
        self.journal.write("analyse", heure=bar.time, cloture=bar.close, sma=round(ma, 2), atr=round(a, 2),
                           signal="achat" if above else "sortie", positions=len(positions))  # fmt: skip

        if positions:
            return self._supervise(positions, bar, a, above)
        cassure = None
        if self.cfg.strategy == "cassure":
            cassure = detecter(candles, a)
            if cassure is None:
                return "nouvelle_bougie"
            self.journal.write("cassure", heure=bar.time, niveau=round(cassure.niveau, 2), impacts=cassure.impacts)
        elif not above:
            return "nouvelle_bougie"
        if not self.running or not self.guard.allowed(self.bar_count):
            return "nouvelle_bougie"
        return self._open(bar, a, acct.equity, ma, cassure)

    # --- ouverture -----------------------------------------------------------------------------
    def _open(self, bar: Candle, a: float, equity: float, ma: float, cassure: Cassure | None = None) -> str:
        entry = bar.close
        stop = cassure.stop if cassure else entry - self.cfg.stop_atr * a
        qty = position_size(equity, self.cfg.risk_per_trade, entry, stop)  # onces, sans levier
        lots = self.instrument.round_lots(qty / self.instrument.contract_size)
        if lots < self.instrument.min_lot:
            self.journal.write("ordre_refuse", raison="taille sous le lot minimum", lots=lots, equity=equity)
            return "nouvelle_bougie"
        qty = lots * self.instrument.contract_size
        state = AccountState(equity, max(self.peak, equity), self.day_start[1] if self.day_start else equity,
                             self.week_start[1] if self.week_start else equity)  # fmt: skip
        verdict = self.risk.check_order(Order("buy", qty, entry, stop), state)
        if not verdict.approved:
            self.journal.write("ordre_refuse", raison="; ".join(verdict.reasons))
            return "nouvelle_bougie"
        target = round(entry + self.cfg.target_r * (entry - stop), 2) if cassure else None
        cid = f"{PREFIXE_CASSURE if cassure else 'open-'}{self.cfg.symbol}-{bar.time:%Y%m%d%H%M}"
        req = OrderRequest(cid, self.cfg.symbol, "buy", lots, round(stop, 2), target)
        res = self.broker.send_order(req)
        self.journal.write("ordre", demande=req, resultat=res)
        if res.status == "filled":
            contexte = {"heure": bar.time.hour, "atr": round(a, 2), "stop_atr": round((entry - stop) / a, 2),
                        "ecart_mm200_atr": round((entry - ma) / a, 2)}  # fmt: skip
            if cassure:
                contexte |= {"niveau": round(cassure.niveau, 2), "impacts": cassure.impacts}
            self.suivi.ouvrir(req, res, self.cfg.strategy, bar, contexte)
        return "ouverture" if res.status in ("filled", "duplicate") else "nouvelle_bougie"

    # --- supervision d'une position ouverte (à chaque bougie, jamais sans surveillance) ----------
    def _supervise(self, positions, bar: Candle, a: float, above: bool) -> str:
        acted = "nouvelle_bougie"
        for p in positions:
            if p.client_id.startswith(PREFIXE_CASSURE):
                continue  # stop et objectif fixes, déjà chez le courtier : rien à faire
            self.highest[p.ticket] = max(self.highest.get(p.ticket, p.entry), bar.high)
            if not above:  # sortie : le bot ferme, personne ne peut bloquer une fermeture
                res = self.broker.close(p.ticket, f"close-{p.ticket}-{bar.time:%Y%m%d%H%M}")
                self.suivi.motif(p.ticket, "le prix repasse sous la moyenne")
                self.guard.record_exit(self.bar_count)
                self.journal.write("fermeture", ticket=p.ticket, raison="le prix repasse sous la moyenne", resultat=res)
                acted = "fermeture"
                continue
            proposed = trailing_stop(self.highest[p.ticket], a, self.cfg.trail_atr)
            if p.stop is not None and proposed > p.stop:
                dec = tighten_stop(p.stop, proposed, bar.close)
                if dec.accepted and self.broker.modify_stop(p.ticket, round(dec.stop, 2)):
                    self.journal.write("stop_resserre", ticket=p.ticket, ancien=p.stop, nouveau=round(dec.stop, 2))
            self.journal.write("supervision", ticket=p.ticket, stop=p.stop, plus_haut=self.highest[p.ticket], etat="ok")
        return acted

    # --- suivi du compte -----------------------------------------------------------------------
    def _track_account(self, bar: Candle, equity: float) -> None:
        day, week = f"{bar.time:%Y-%m-%d}", f"{bar.time:%G-%V}"
        if self.day_start is None or self.day_start[0] != day:
            self.day_start = (day, equity)
        if self.week_start is None or self.week_start[0] != week:
            self.week_start = (week, equity)
        self.peak = max(self.peak, equity)
