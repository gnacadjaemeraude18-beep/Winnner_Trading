"""Outils de test contre la fuite du futur (US-1.4)."""
import math
from collections.abc import Callable, Sequence


def _same(a, b, tol=1e-9) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(a, tuple | list):
        return len(a) == len(b) and all(_same(x, y, tol) for x, y in zip(a, b, strict=True))
    return math.isclose(a, b, rel_tol=tol, abs_tol=tol)


def assert_causal(fn: Callable[..., Sequence], *series: Sequence[float], points: int = 12) -> None:
    """Vérifie qu'un indicateur n'utilise jamais le futur.

    La valeur calculée au rang i sur la série complète doit être identique à celle calculée
    sur la série tronquée à i. Sinon l'indicateur a regardé des données postérieures.
    """
    n = len(series[0])
    full = fn(*series)
    step = max(1, n // points)
    for i in range(0, n, step):
        truncated = fn(*[s[: i + 1] for s in series])
        if not _same(truncated[-1], full[i]):
            raise AssertionError(f"Fuite du futur détectée au rang {i} : {truncated[-1]} != {full[i]}")
