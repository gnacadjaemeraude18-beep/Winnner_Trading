"""`python -m winner_trading bilan` : ce que disent les trades fermés, et surtout les pertes.

Lit le journal du moteur (événements `trade_ferme`). Ne change aucun réglage : il signale des pistes à tester.
Deux protections contre les fausses leçons : pas de verdict avant 100 trades, et un groupe de trades n'est
signalé que si son écart reste net une fois compté le nombre de groupes regardés (correction de Bonferroni).
Les résultats sont en R : 1 R = la somme risquée au départ (distance entre l'entrée et le stop).
Winrate pondéré : gains / (gains + pertes). Au-dessus de 50 %, la règle gagne de l'argent (voir `winrate.py`).
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import NormalDist, mean, median, stdev

from .winrate import winrate

TRADES_MIN = 100
GROUPE_MIN = 30


def _nb(x: float, digits: int = 2) -> str:
    return f"{x:+.{digits}f}".replace(".", ",")


def _pct(x: float) -> str:
    return f"{x:.0%}".replace("%", " %")


def pire_serie(rs: list[float]) -> int:
    pire = serie = 0
    for r in rs:
        serie = serie + 1 if r <= 0 else 0
        pire = max(pire, serie)
    return pire


def resume(trades: list[dict]) -> dict:
    rs = [t["resultat_r"] for t in trades]
    w = winrate(rs)
    return {"n": len(rs), "pondere": w.pondere, "prudent": w.prudent, "argent": winrate([t["pnl"] for t in trades]).pondere,
            "reussite": sum(r > 0 for r in rs) / len(rs), "moyenne": mean(rs), "total": sum(rs),
            "serie": pire_serie(rs), "ecart_type": stdev(rs) if len(rs) > 1 else 0.0}  # fmt: skip


def type_de_perte(t: dict) -> str:
    """Jusqu'où le trade était allé dans le bon sens avant de perdre."""
    if t["gain_max_r"] < 0.5:
        return "jamais parti dans le bon sens (moins de 0,5 R) : regarder l'entrée"
    if t["gain_max_r"] < 1.5:
        return "parti puis revenu (0,5 à 1,5 R)"
    return "gros gain rendu (1,5 R ou plus) : regarder la sortie"


def groupes(trades: list[dict]) -> dict[str, list[dict]]:
    """Peu de découpages, choisis d'avance : plus on découpe, plus on trouve de fausses leçons."""
    out: dict[str, list[dict]] = defaultdict(list)
    milieu = median(t["contexte"]["stop_atr"] for t in trades)
    for t in trades:
        ctx = t["contexte"]
        debut = ctx["heure"] // 6 * 6
        out[f"signal entre {debut} h et {debut + 6} h (heure des bougies)"].append(t)
        out["stop plus large que d'habitude" if ctx["stop_atr"] > milieu else "stop plus serré que d'habitude"].append(t)
        if "impacts" in ctx:
            out["résistance touchée 2 fois" if ctx["impacts"] == 2 else "résistance touchée 3 fois ou plus"].append(t)
    return dict(out)


def pistes(trades: list[dict]) -> list[str]:
    """Groupes qui font nettement moins bien que le reste, avec assez de trades des deux côtés."""
    tous = groupes(trades)
    seuil = NormalDist().inv_cdf(1 - 0.05 / (2 * len(tous)))
    out = []
    for nom, g in tous.items():
        ids = {id(t) for t in g}
        reste = [t["resultat_r"] for t in trades if id(t) not in ids]
        rs = [t["resultat_r"] for t in g]
        if len(rs) < GROUPE_MIN or len(reste) < GROUPE_MIN:
            continue
        erreur = (stdev(rs) ** 2 / len(rs) + stdev(reste) ** 2 / len(reste)) ** 0.5
        if erreur > 0 and (mean(rs) - mean(reste)) / erreur < -seuil:
            out.append(f"{nom} : {_nb(mean(rs))} R par trade sur {len(rs)} trades, contre {_nb(mean(reste))} R ailleurs")
    return out


def verdict(s: dict, ref: dict | None) -> str:
    if s["n"] < TRADES_MIN:
        return f"Trop tôt pour juger : {s['n']} trades fermés, il en faut au moins {TRADES_MIN}."
    erreur = s["ecart_type"] / s["n"] ** 0.5
    if ref and s["moyenne"] < ref["moyenne"] - 2 * erreur:
        return "Nettement sous la référence : chercher la cause avant de continuer (frais, exécution, marché changé)."
    if s["moyenne"] > 2 * erreur:
        return "Gain moyen positif et peu probablement dû au hasard. À confirmer sur d'autres trades (moins solide si la règle a été choisie après beaucoup d'essais)."
    if s["moyenne"] < -2 * erreur:
        return "Perte moyenne nette : cette règle perd de l'argent."
    return "Gain moyen non distinguable du hasard pour l'instant."


def texte(strategie: str, trades: list[dict], ref_trades: list[dict]) -> str:
    s = resume(trades)
    ref = resume(ref_trades) if ref_trades else None
    lignes = [f"=== Stratégie « {strategie} » : {s['n']} trades fermés ===".replace(" 1 trades fermés", " 1 trade fermé"), ""]
    for nom, cle, fmt in (("Winrate simple", "reussite", _pct), ("Winrate pondéré (R)", "pondere", _pct),
                          ("  note prudente", "prudent", _pct), ("Winrate pondéré (argent)", "argent", _pct),
                          ("Résultat moyen par trade (R)", "moyenne", _nb),
                          ("Résultat total (R)", "total", lambda x: _nb(x, 1)),
                          ("Plus longue série de pertes", "serie", str)):  # fmt: skip
        lignes.append(f"{nom:<32}{fmt(s[cle]):>10}" + (f"   référence {fmt(ref[cle]):>8}" if ref else ""))
    lignes.append(f"{'Gain ou perte en argent':<32}{_nb(sum(t['pnl'] for t in trades)):>10}")
    lignes += ["", verdict(s, ref), "", "Sorties : " + ", ".join(
        f"{c} {n}" for c, n in Counter(t["cause"] for t in trades).most_common())]  # fmt: skip
    pertes = [t for t in trades if t["resultat_r"] <= 0]
    if pertes:
        lignes += ["", f"Pertes ({len(pertes)}) :"]
        ref_types = Counter(type_de_perte(t) for t in ref_trades if t["resultat_r"] <= 0)
        for nom, n in Counter(type_de_perte(t) for t in pertes).most_common():
            fin = f" [référence {_pct(ref_types[nom] / sum(ref_types.values()))}]" if ref_types else ""
            lignes.append(f"  {_pct(n / len(pertes)):>5}  {nom}{fin}")
        lignes += ["", "Les 5 pires :"]
        for t in sorted(pertes, key=lambda t: t["resultat_r"])[:5]:
            lignes.append(f"  {t['bougie'][:16].replace('T', ' ')}  {_nb(t['resultat_r'])} R  sortie : {t['cause']}"
                          f"{' (' + t['motif'] + ')' if t.get('motif') else ''}, meilleur moment {_nb(t['gain_max_r'])} R")  # fmt: skip
    lignes += ["", "Pistes à tester :"]
    trouvees = pistes(trades) if len(trades) >= TRADES_MIN else []
    if trouvees:
        lignes += [f"  {p}" for p in trouvees]
        lignes.append("  À vérifier sur l'historique avant de changer la règle.")
    else:
        lignes.append("  aucune faiblesse nette" if len(trades) >= TRADES_MIN else f"  à partir de {TRADES_MIN} trades")
    return "\n".join(lignes)


def charger(path: str | Path) -> dict[str, list[dict]]:
    from .live.suivi import lire_evenements

    out: dict[str, list[dict]] = defaultdict(list)
    for t in lire_evenements(path, ("trade_ferme",)):
        if t.get("resultat_r") is not None:
            out[t["strategie"]].append(t)
    return dict(out)


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading bilan", description="Bilan des trades fermés et des pertes.")
    p.add_argument("--journal", default="journal/live.jsonl")
    p.add_argument("--reference", help="journal d'un replay de la même stratégie, pour comparer")
    a = p.parse_args(argv)
    for path in filter(None, (a.journal, a.reference)):
        if not Path(path).is_file():
            print(f"Journal introuvable : {path}")
            return 2
    trades = charger(a.journal)
    ref = charger(a.reference) if a.reference else {}
    if not trades:
        print("Aucun trade fermé dans ce journal pour l'instant.")
        return 0
    print("\n\n".join(texte(s, ts, ref.get(s, [])) for s, ts in trades.items()))
    return 0
