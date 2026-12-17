"""Commande `python -m winner_trading llm-check` : ce modèle est-il utilisable pour le trading ?

Envoie quelques vrais contextes au modèle et mesure ce qui compte avant de lui confier quoi que ce soit :
- combien de réponses respectent EXACTEMENT le format demandé ;
- la vitesse (un modèle trop lent ne tient pas le rythme des bougies) ;
- le biais : un modèle qui répond toujours « long » n'analyse rien.
Ne dit rien de la rentabilité : pour cela, il faut la commande `compare` sur un historique.
"""
import argparse
import math
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from .data import Candle, CandleSeries
from .llm import (
    ADVICE_SCHEMA,
    LLMError,
    LLMProvider,
    OllamaProvider,
    PositionView,
    build_context,
    parse_advice,
)
from .llm.prompts import SYSTEM_PROMPT

MIN_VALID_RATE = 0.9
OK, ERROR, NOT_USABLE = 0, 1, 3


def _synthetic(n: int = 200) -> CandleSeries:
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    out = []
    for i in range(n):
        p = 2000 + 40 * math.sin(i / 9) + i * 0.3
        out.append(Candle(t0 + timedelta(hours=i), p, p + 2, p - 2, p + 0.5))
    return CandleSeries(out)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m winner_trading llm-check", description=__doc__.split("\n")[0])
    p.add_argument("--model", default="qwen3:14b")
    p.add_argument("--url", default="http://localhost:11434")
    p.add_argument("--timeout", type=float, default=600.0)
    p.add_argument("--samples", type=int, default=8)
    p.add_argument("--csv", help="historique réel pour tirer les contextes (sinon bougies fabriquées)")
    p.add_argument("--no-think", action="store_true")
    return p


def run(argv: list[str], provider_factory: Callable[..., LLMProvider] | None = None,
        out: Callable[[str], None] = print) -> int:
    args = build_parser().parse_args(argv)
    if args.csv:
        from .cli_compare import CliError, load_series

        try:
            series = load_series(args.csv, 3600, 0.0, out)
        except CliError as e:
            out(f"Erreur : {e}")
            return ERROR
    else:
        series = _synthetic()
    if len(series) < 80 or args.samples < 1:
        out("Erreur : il faut au moins 80 bougies et 1 échantillon.")
        return ERROR
    make = provider_factory or (lambda m: OllamaProvider(
        m, base_url=args.url, timeout=args.timeout, think=False if args.no_think else None))
    provider = make(args.model)

    idx = [60 + k * (len(series) - 61) // max(args.samples - 1, 1) for k in range(args.samples)]
    valid, dirs, times, out_tokens, errors = 0, Counter(), [], 0, Counter()
    for k, i in enumerate(idx):
        c = series.candles[i]
        now = c.close_time
        pos = PositionView("long", c.close, c.close * 0.98, 0.02, series.candles[i - 5].time) if k % 2 else None
        ctx = build_context(series, now, position=pos)
        t = time.perf_counter()
        try:
            resp = provider.complete(SYSTEM_PROMPT, ctx, ADVICE_SCHEMA)
        except LLMError as e:
            errors[str(e)] += 1
            continue
        times.append(time.perf_counter() - t)
        out_tokens += resp.output_tokens
        adv = parse_advice(resp.text)
        if adv.valid:
            valid += 1
            dirs[adv.direction] += 1
        else:
            errors[f"format : {adv.error}"] += 1

    n = len(idx)
    out(f"Modèle {args.model} : {valid}/{n} réponses au format exact ({valid / n:.0%})")
    if times:
        out(f"Vitesse : {sum(times) / len(times):.1f} s par appel en moyenne"
            + (f", {out_tokens / sum(times):.1f} tokens/s" if out_tokens else ""))
    if dirs:
        out("Directions : " + ", ".join(f"{d} {c}" for d, c in dirs.most_common()))
    for msg, count in errors.most_common(3):
        out(f"Échec x{count} : {msg}")
    usable = valid / n >= MIN_VALID_RATE
    if usable and valid >= 4 and len(dirs) == 1:
        out("ATTENTION : toujours la même direction. Ce modèle n'analyse probablement pas le contexte.")
        usable = False
    out("Verdict : " + ("utilisable" if usable else "NON FIABLE pour ce rôle, essayer un autre modèle."))
    return OK if usable else NOT_USABLE
