"""Broker simulé : argent fictif, aucune connexion à MT5 ni au broker."""


class PaperBroker:
    def __init__(self, cash: float = 10_000.0, fee_rate: float = 0.001):
        self.cash = cash
        self.qty = 0.0
        self.fee_rate = fee_rate

    def buy(self, price: float, qty: float) -> None:
        cost = price * qty * (1 + self.fee_rate)
        if qty <= 0 or cost > self.cash:
            return
        self.cash -= cost
        self.qty += qty

    def sell_all(self, price: float) -> None:
        if self.qty > 0:
            self.cash += price * self.qty * (1 - self.fee_rate)
            self.qty = 0.0

    def equity(self, price: float) -> float:
        return self.cash + self.qty * price
