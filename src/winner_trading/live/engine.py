"""Moteur de décision en direct, appelé une fois par bougie terminée.

Règle de départ (testée en recherche, non prouvée) : acheter quand le prix est au-dessus de sa
moyenne mobile des 200 dernières bougies, sortir quand il repasse dessous. Long seulement.

Garde-fous, dans cet ordre : stop-loss obligatoire sur chaque ordre, taille déduite du risque choisi,
moteur de risque (droit de veto), arrêt d'urgence (fichier KILL), pas de levier par défaut.
L'IA maison (facultative, `advisor`) note son avis dans le journal sans rien changer aux ordres. Avec
`ai_applies=True` seulement, elle peut réduire la taille d'une entrée ou la bloquer.
Chaque décision est écrite dans un journal JSONL.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..costs import Instrument
from ..data import Candle
from ..exits import ReentryGuard, tighten_stop, trailing_stop
from ..indicators import atr, sma
from ..risk import AccountState, Order, RiskEngine, RiskLimits, position_size
from .ai import Advice, EntryAdvisor
from .protocol import Broker, OrderRequest

log = logging.getLogger("winner_trading.live")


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

    def __post_init__(self):
        if not 0 < self.risk_per_trade <= self.risk_cap:
            raise ValueError(f"risque {self.risk_per_trade:.2%} hors de ]0 ; plafond {self.risk_cap:.2%}]")
        if self.trail_atr < self.stop_atr:
            raise ValueError("le stop suiveur ne doit pas être plus serré que le stop initial")

    @property
    def history_needed(self) -> int:
        return self.sma_period + 5


class Journal:
    """Une ligne JSON par événement, ajoutée à la suite (audit de chaque décision)."""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields) -> None:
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
        advisor: EntryAdvisor | None = None,  # None = règle seule
        ai_applies: bool = False,  # False = observation : l'avis est noté, l'ordre part inchangé
    ):
        self.broker = broker
        self.advisor = advisor
        self.ai_applies = ai_applies
        self.cfg = cfg or EngineConfig()
        self.instrument = instrument or Instrument(name=self.cfg.symbol)
        self.risk = RiskEngine(limits or RiskLimits(max_risk_per_trade=self.cfg.risk_cap, max_exposure=self.cfg.max_exposure))
        self.journal = journal or Journal(None)
        self.kill_file = Path(kill_file) if kill_file else None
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

        if self.kill_file and self.kill_file.exists():
            for p in positions:
                self.broker.close(p.ticket, f"kill-{p.ticket}-{bar.time:%Y%m%d%H}")
            self.running = False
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
        if not above or not self.running or not self.guard.allowed(self.bar_count):
            return "nouvelle_bougie"
        return self._open(candles, a, acct.equity)

    # --- ouverture -----------------------------------------------------------------------------
    def _ask_ai(self, candles: list[Candle]) -> Advice:
        """Avis de l'IA, ou avis neutre (règle seule) si elle est absente, en erreur ou incohérente."""
        if self.advisor is None:
            return Advice()
        try:
            adv = self.advisor.advise(candles)
            factor = float(adv.factor)
            if not (math.isfinite(factor) and 0 < factor <= 1):
                raise ValueError(f"facteur hors de ]0 ; 1] : {factor}")
            adv = Advice(factor, bool(adv.block), str(adv.reason))
        except Exception as exc:  # noqa: BLE001 - l'IA ne doit jamais arrêter le moteur
            self.journal.write("ia_indisponible", raison=f"{type(exc).__name__}: {exc}", repli="règle seule")
            return Advice()
        self.journal.write("ia_avis", facteur=adv.factor, bloque=adv.block, raison=adv.reason,
                           applique=self.ai_applies)  # fmt: skip
        return adv if self.ai_applies else Advice()

    def _open(self, candles: list[Candle], a: float, equity: float) -> str:
        bar = candles[-1]
        entry = bar.close
        stop = entry - self.cfg.stop_atr * a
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
        # L'IA passe après le moteur de risque : un blocage de sa part ne doit pas empêcher celui-ci de
        # constater une limite de perte et d'arrêter les entrées.
        advice = self._ask_ai(candles)
        if advice.block:
            self.journal.write("entree_bloquee_ia", raison=advice.reason)
            return "nouvelle_bougie"
        if advice.factor < 1:
            # au moins le lot minimum : réduire ne doit jamais revenir à bloquer
            lots = max(self.instrument.min_lot, self.instrument.round_lots(lots * advice.factor))
        req = OrderRequest(f"open-{self.cfg.symbol}-{bar.time:%Y%m%d%H%M}", self.cfg.symbol, "buy", lots, round(stop, 2))
        res = self.broker.send_order(req)
        self.journal.write("ordre", demande=req, resultat=res)
        return "ouverture" if res.status in ("filled", "duplicate") else "nouvelle_bougie"

    # --- supervision d'une position ouverte (à chaque bougie, jamais sans surveillance) ----------
    def _supervise(self, positions, bar: Candle, a: float, above: bool) -> str:
        acted = "nouvelle_bougie"
        for p in positions:
            self.highest[p.ticket] = max(self.highest.get(p.ticket, p.entry), bar.high)
            if not above:  # sortie : le bot ferme, personne ne peut bloquer une fermeture
                res = self.broker.close(p.ticket, f"close-{p.ticket}-{bar.time:%Y%m%d%H%M}")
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
