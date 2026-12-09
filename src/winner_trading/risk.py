"""Gestion du risque."""
from dataclasses import dataclass


def position_size(equity: float, risk_per_trade: float, entry: float, stop: float) -> float:
    """Quantité à acheter pour ne risquer que `risk_per_trade` du capital.

    Limitée à ce que le capital permet d'acheter (pas d'effet de levier).
    La quantité est en unités ; la conversion en lots viendra avec le Bridge (US-13.12).
    """
    risk_per_unit = abs(entry - stop)
    if risk_per_unit <= 0 or entry <= 0:
        raise ValueError("entry et stop doivent être différents et positifs")
    qty = (equity * risk_per_trade) / risk_per_unit
    return min(qty, equity / entry)


# --- Moteur de risque : le dernier mot sur tout ordre (US-6.2, 6.3, 6.4) -------------------------

@dataclass(frozen=True)
class RiskLimits:
    """Plafonds, en fraction du capital. `max_exposure` = 1.0 signifie : pas de levier."""

    max_risk_per_trade: float = 0.02
    max_daily_loss: float = 0.03
    max_weekly_loss: float = 0.06
    max_drawdown: float = 0.15
    max_exposure: float = 1.0


@dataclass(frozen=True)
class AccountState:
    """Photo du compte. Les valeurs de début de jour et de semaine sont fournies par l'appelant."""

    equity: float
    peak_equity: float
    day_start_equity: float
    week_start_equity: float
    open_exposure: float = 0.0  # valeur des positions déjà ouvertes


@dataclass(frozen=True)
class Order:
    side: str  # "buy" ou "sell"
    qty: float
    price: float
    stop: float | None = None
    closing: bool = False  # un ordre qui ferme une position n'est jamais bloqué


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reasons: tuple[str, ...] = ()


class RiskEngine:
    """Valide chaque nouvel ordre. Il peut refuser, jamais être contourné par l'IA ni par le bot.

    Dépasser une limite de perte **arrête** les nouvelles positions jusqu'à une reprise manuelle.
    Fermer une position reste toujours possible.
    """

    def __init__(self, limits: RiskLimits | None = None):
        self.limits = limits or RiskLimits()
        self._halted: str | None = None

    @property
    def halted(self) -> str | None:
        """Raison de l'arrêt en cours, ou None."""
        return self._halted

    def resume(self, confirm: bool = False) -> None:
        """Reprise manuelle uniquement : exige un acquittement explicite."""
        if not confirm:
            raise ValueError("Reprise manuelle : confirm=True requis")
        self._halted = None

    def _loss_breach(self, a: AccountState) -> str | None:
        lim = self.limits
        daily = (a.day_start_equity - a.equity) / a.day_start_equity
        weekly = (a.week_start_equity - a.equity) / a.week_start_equity
        drawdown = (a.peak_equity - a.equity) / a.peak_equity
        if daily >= lim.max_daily_loss:
            return f"perte journalière {daily:.1%} >= {lim.max_daily_loss:.1%}"
        if weekly >= lim.max_weekly_loss:
            return f"perte hebdomadaire {weekly:.1%} >= {lim.max_weekly_loss:.1%}"
        if drawdown >= lim.max_drawdown:
            return f"drawdown {drawdown:.1%} >= {lim.max_drawdown:.1%}"
        return None

    def check_order(self, order: Order, account: AccountState) -> RiskDecision:
        if order.qty <= 0 or order.price <= 0:
            return RiskDecision(False, ("ordre invalide : quantité et prix doivent être > 0",))
        if order.closing:
            return RiskDecision(True)

        breach = self._loss_breach(account)
        if breach and not self._halted:
            self._halted = breach
        if self._halted:
            return RiskDecision(False, (f"arrêt des nouvelles positions : {self._halted}",))

        reasons: list[str] = []
        if order.stop is None or order.stop <= 0:
            reasons.append("stop-loss absent")
        else:
            wrong_side = order.stop >= order.price if order.side == "buy" else order.stop <= order.price
            if wrong_side:
                reasons.append("stop-loss du mauvais côté du prix")
            else:
                risk = order.qty * abs(order.price - order.stop) / account.equity
                if risk > self.limits.max_risk_per_trade:
                    reasons.append(
                        f"risque par trade {risk:.2%} > plafond {self.limits.max_risk_per_trade:.2%}"
                    )
        exposure = (account.open_exposure + order.qty * order.price) / account.equity
        if exposure > self.limits.max_exposure:
            reasons.append(f"exposition {exposure:.2f}x > plafond {self.limits.max_exposure:.2f}x")
        return RiskDecision(not reasons, tuple(reasons))
