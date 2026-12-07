"""Gestion du risque."""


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
