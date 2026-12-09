"""Indicateurs techniques (US-3.1) : fonctions pures, sans fuite du futur.

Chaque fonction renvoie une liste de même longueur que l'entrée ; `None` tant que
l'indicateur n'a pas assez d'historique. La valeur au rang i n'utilise que les rangs <= i
(vérifié par `validation.assert_causal` dans les tests).
"""
import math
from collections.abc import Sequence


def _check_period(n: int) -> None:
    if n < 1:
        raise ValueError("La période doit être >= 1")


def sma(values: Sequence[float], n: int) -> list[float | None]:
    """Moyenne mobile simple."""
    _check_period(n)
    out: list[float | None] = [None] * len(values)
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= n:
            running -= values[i - n]
        if i >= n - 1:
            out[i] = running / n
    return out


def ema(values: Sequence[float], n: int) -> list[float | None]:
    """Moyenne mobile exponentielle, initialisée par la SMA des n premières valeurs."""
    _check_period(n)
    out: list[float | None] = [None] * len(values)
    if len(values) < n:
        return out
    alpha = 2 / (n + 1)
    prev = sum(values[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out


def rsi(values: Sequence[float], n: int = 14) -> list[float | None]:
    """RSI de Wilder, entre 0 et 100 (50 si le prix est resté plat)."""
    _check_period(n)
    out: list[float | None] = [None] * len(values)
    if len(values) <= n:
        return out

    def value(avg_gain: float, avg_loss: float) -> float:
        if avg_loss == 0:
            return 100.0 if avg_gain > 0 else 50.0
        return 100 - 100 / (1 + avg_gain / avg_loss)

    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    avg_gain = sum(max(c, 0) for c in changes[:n]) / n
    avg_loss = sum(max(-c, 0) for c in changes[:n]) / n
    out[n] = value(avg_gain, avg_loss)
    for i in range(n + 1, len(values)):
        change = changes[i - 1]
        avg_gain = (avg_gain * (n - 1) + max(change, 0)) / n
        avg_loss = (avg_loss * (n - 1) + max(-change, 0)) / n
        out[i] = value(avg_gain, avg_loss)
    return out


def atr(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 14
) -> list[float | None]:
    """Average True Range (Wilder) : mesure de la volatilité, utile pour placer un stop."""
    _check_period(n)
    size = len(closes)
    if not (len(highs) == len(lows) == size):
        raise ValueError("highs, lows et closes doivent avoir la même longueur")
    out: list[float | None] = [None] * size
    if size < n:
        return out
    tr = [highs[0] - lows[0]]
    for i in range(1, size):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    prev = sum(tr[:n]) / n
    out[n - 1] = prev
    for i in range(n, size):
        prev = (prev * (n - 1) + tr[i]) / n
        out[i] = prev
    return out


def bollinger(
    values: Sequence[float], n: int = 20, k: float = 2.0
) -> list[tuple[float, float, float] | None]:
    """Bandes de Bollinger : (milieu, haute, basse) = moyenne ± k écarts-types."""
    _check_period(n)
    out: list[tuple[float, float, float] | None] = [None] * len(values)
    for i in range(n - 1, len(values)):
        window = values[i - n + 1 : i + 1]
        mid = sum(window) / n
        std = math.sqrt(sum((v - mid) ** 2 for v in window) / n)
        out[i] = (mid, mid + k * std, mid - k * std)
    return out
