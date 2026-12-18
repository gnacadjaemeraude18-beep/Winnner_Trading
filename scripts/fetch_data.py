"""Télécharge l'historique horaire de l'or (source publique Yahoo Finance) vers un CSV.

Usage :
    python scripts/fetch_data.py [--symbol GC=F] [--range 730d] [--out data/xauusd_h1.csv]

Attention : GC=F est le contrat à terme sur l'or (COMEX), pas le XAUUSD spot du courtier. Les prix
et les horaires diffèrent un peu. Cette source sert à démarrer l'entraînement ; pour le trading réel,
exporter l'historique du courtier depuis MT5 (Affichage > Symboles > Barres > Exporter).
Yahoo ne donne qu'environ 730 jours en 1 heure.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1h&range={rng}"


def fetch(symbol: str, rng: str, timeout: float = 30.0) -> list[tuple[str, float, float, float, float, float]]:
    url = URL.format(symbol=urllib.parse.quote(symbol), rng=urllib.parse.quote(rng))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https fixe)
            payload = json.load(resp)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Téléchargement impossible : {exc}") from exc
    result = (payload.get("chart") or {}).get("result")
    if not result:
        raise SystemExit(f"Aucune donnée pour {symbol} : {(payload.get('chart') or {}).get('error')}")
    res = result[0]
    quote = res["indicators"]["quote"][0]
    rows = []
    for i, ts in enumerate(res.get("timestamp") or []):
        if ts % 3600:  # dernière bougie en cours (hors de l'heure pile) : ignorée
            continue
        o, h, lo, c = (quote[k][i] for k in ("open", "high", "low", "close"))
        if None in (o, h, lo, c):  # bougie vide : ignorée
            continue
        v = quote["volume"][i] or 0
        rows.append((datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M:%S"), o, h, lo, c, float(v)))
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--symbol", default="GC=F")
    p.add_argument("--range", dest="rng", default="730d")
    p.add_argument("--out", default="data/xauusd_h1.csv")
    a = p.parse_args(argv)
    rows = fetch(a.symbol, a.rng)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("time,open,high,low,close,volume\n")
        for t, o, h, lo, c, v in rows:
            f.write(f"{t},{o:.2f},{h:.2f},{lo:.2f},{c:.2f},{v:.0f}\n")
    print(f"{len(rows)} bougies H1 ({rows[0][0]} -> {rows[-1][0]} UTC) écrites dans {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
