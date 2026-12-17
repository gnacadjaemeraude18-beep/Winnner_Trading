"""Commande `python -m winner_trading compare` : compare bot, hybride et IA sur un CSV d'historique.

Garde-fous (cet outil peut dépenser de l'argent réel avec le fournisseur Claude) :
- `--dry-run` estime le nombre d'appels et le coût SANS rien appeler (aucune clé nécessaire) ;
- avec Claude, `--max-calls` est obligatoire, `--yes` aussi, et l'estimation ne doit pas dépasser le plafond ;
- le plafond est dur : au-delà, le résultat est déclaré INVALIDE plutôt que silencieusement faussé ;
- `--record` mémorise chaque réponse : relancer ne repaie jamais un contexte déjà vu ;
- par défaut seul le jeu de développement est utilisé ; `--final-test` ouvre le jeu de test final,
  à ne faire qu'UNE fois, quand tout est réglé.
"""
import argparse
import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .compare import Comparison, compare_modes
from .costs import costs_from_dict, instrument_from_dict
from .data import CandleSeries, DataError, dedupe_sorted, load_csv
from .decider import DecisionConfig
from .exits import ExitConfig
from .llm import Analyst, AnthropicProvider, FakeProvider, LLMProvider, OllamaProvider
from .llm.advisor import Advisor
from .llm.prompts import PROMPT_VERSION
from .quality import check_quality
from .secrets import MissingSecretError, get_secret
from .strategies import DonchianBreakout, MeanReversionRsi, SmaCross, Strategy
from .walkforward import split_holdout

# Tarifs de référence en $ par million de tokens (entrée, sortie) : à vérifier chez le fournisseur.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
OUT_TOKENS_PER_CALL = 500  # avis JSON + réflexion courte (estimation)
CHARS_PER_TOKEN = 3.5

EXIT_OK, EXIT_ERROR, EXIT_REFUSED, EXIT_INVALID = 0, 1, 2, 3


class CliError(Exception):
    pass


def parse_strategy(spec: str) -> Strategy:
    name, _, params = spec.partition(":")
    try:
        nums = [int(p) for p in params.split(",") if p]
        if name == "sma_cross":
            return SmaCross(*nums) if nums else SmaCross()
        if name == "mean_reversion":
            return MeanReversionRsi(*nums) if nums else MeanReversionRsi()
        if name == "breakout":
            return DonchianBreakout(*nums) if nums else DonchianBreakout()
    except (TypeError, ValueError) as e:
        raise CliError(f"paramètres de stratégie invalides ({spec}) : {e}") from e
    raise CliError(f"stratégie inconnue : {name!r} (sma_cross, mean_reversion, breakout)")


def load_series(path: str, timeframe_seconds: int, utc_offset_hours: float, out: Callable[[str], None]) -> CandleSeries:
    try:
        raw = load_csv(path, timeframe_seconds, utc_offset_hours)
    except (OSError, DataError) as e:
        raise CliError(f"lecture du CSV impossible : {e}") from e
    report = check_quality(raw)
    out(f"Qualité des données : {report.summary()}")
    if report.invalid_ohlc or report.outliers:
        out("ATTENTION : bougies incohérentes ou aberrantes, vérifier le fichier avant de se fier aux résultats.")
    clean, removed = dedupe_sorted(raw)
    if removed:
        out(f"{removed} doublon(s) retiré(s).")
    return CandleSeries(clean)


def load_settings(path: str | None) -> dict:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError) as e:
        raise CliError(f"configuration illisible : {e}") from e


def backtest_kwargs(cfg: dict) -> dict:
    risk = cfg.get("risk", {})
    kw = {
        "instrument": instrument_from_dict(cfg.get("instrument")),
        "costs": costs_from_dict(cfg.get("costs")),
        "decision": DecisionConfig.from_dict(cfg.get("decision")),
        "exits": ExitConfig.from_dict(cfg.get("exits")),
        "watchdog_cfg": cfg.get("supervision"),
        "cash": float(cfg.get("initial_cash", 10_000)),
        "risk_per_trade": risk.get("risk_per_trade", 0.01),
        "stop_loss_pct": risk.get("stop_loss_pct", 0.02),
    }
    kw["exits"].check_against_entry(kw["decision"].confidence_threshold)
    return kw


def _estimate_answer(_system: str, user: str) -> str:
    """Réponse d'estimation : IA plutôt d'accord, ce qui maximise les contextes examinés (borne haute)."""
    held = json.loads(user)["position_ouverte"] is not None
    conf = 0.7 if held else 0.8
    return json.dumps({"direction": "long", "confiance": conf, "horizon": "court", "raisonnement_court": "estimation",
                       "facteurs_cles": [], "risques": []})


def estimate(series: CandleSeries, strategy: Strategy, kwargs: dict) -> tuple[int, int, int]:
    """(appels, tokens d'entrée, tokens de sortie) : exécute les quatre modes avec une fausse IA."""
    prov = FakeProvider(_estimate_answer)
    adv = Advisor(Analyst(prov), daily_budget=10**9, reserved_for_positions=0)
    compare_modes(series, strategy, adv, **kwargs)
    tokens_in = int(sum(len(s) + len(u) for s, u in prov.calls) / CHARS_PER_TOKEN)
    return len(prov.calls), tokens_in, len(prov.calls) * OUT_TOKENS_PER_CALL


def cost_of(tokens_in: int, tokens_out: int, price_in: float, price_out: float) -> float:
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m winner_trading compare", description=__doc__.split("\n")[0])
    p.add_argument("--csv", required=True, help="historique OHLC (export MT5 ou time,open,high,low,close,volume)")
    p.add_argument("--timeframe-seconds", type=int, default=3600)
    p.add_argument("--utc-offset-hours", type=float, default=0.0, help="décalage horaire du serveur du broker")
    p.add_argument("--strategy", default="sma_cross:20,50", help="sma_cross:20,50 | mean_reversion:14,30,70 | breakout:20")
    p.add_argument("--config", help="fichier YAML (instrument, costs, decision, exits, supervision, risk)")
    p.add_argument("--provider", choices=("ollama", "anthropic", "replay"), default="replay",
                   help="ollama = modèle open source sur notre serveur (gratuit) ; anthropic = payant, déconseillé")
    p.add_argument("--model", default=None)
    p.add_argument("--effort", default="low", help="profondeur de réflexion (anthropic seulement)")
    p.add_argument("--ollama-url", default="http://localhost:11434")
    p.add_argument("--timeout", type=float, default=600.0, help="délai par appel en secondes (ollama)")
    p.add_argument("--no-think", action="store_true", help="coupe la réflexion des modèles qui en ont (plus rapide)")
    p.add_argument("--seconds-per-call", type=float, default=30.0, help="durée estimée d'un appel, pour l'estimation du temps")
    p.add_argument("--max-calls", type=int, help="plafond dur d'appels réels (obligatoire avec anthropic)")
    p.add_argument("--record", help="fichier JSON des avis déjà obtenus (lu au départ, mis à jour à la fin)")
    p.add_argument("--price-in", type=float, help="$ par million de tokens en entrée")
    p.add_argument("--price-out", type=float, help="$ par million de tokens en sortie")
    p.add_argument("--holdout", type=float, default=0.2, help="part finale mise de côté (jeu de test final)")
    p.add_argument("--final-test", action="store_true", help="évalue le jeu de test final : UNE seule fois")
    p.add_argument("--warmup", type=int, default=60, help="bougies d'échauffement sans trade")
    p.add_argument("--dry-run", action="store_true", help="estime appels et coût, n'appelle rien")
    p.add_argument("--yes", action="store_true", help="confirme la dépense avec un fournisseur payant")
    p.add_argument("--out", help="écrit le résultat en JSON")
    return p


def run(argv: list[str], provider_factory: Callable[..., LLMProvider] | None = None,
        out: Callable[[str], None] = print) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args, provider_factory, out)
    except CliError as e:
        out(f"Erreur : {e}")
        return EXIT_ERROR


def _run(args, provider_factory, out) -> int:
    series = load_series(args.csv, args.timeframe_seconds, args.utc_offset_hours, out)
    dev, _hold = split_holdout(series, args.holdout)
    if len(dev) < args.warmup + 50:
        raise CliError(f"trop peu de bougies ({len(dev)}) pour l'échauffement de {args.warmup}")
    strategy = parse_strategy(args.strategy)
    kwargs = backtest_kwargs(load_settings(args.config))
    cfg = load_settings(args.config)
    default_model = "qwen3:14b" if args.provider == "ollama" else "claude-opus-5-5"
    model = args.model or cfg.get("llm", {}).get("model", default_model)

    if args.final_test:
        out("*** JEU DE TEST FINAL : à n'utiliser qu'une seule fois. Ne plus rien régler après l'avoir regardé. ***")
        run_series, kwargs["trade_from"] = series, len(dev)
    else:
        run_series, kwargs["trade_from"] = dev, args.warmup

    calls, t_in, t_out = estimate(run_series, strategy, kwargs)
    p_in, p_out = args.price_in, args.price_out
    if args.provider == "ollama":
        p_in = p_out = 0.0  # modèle sur notre serveur : aucun coût par appel
    elif p_in is None or p_out is None:
        p_in, p_out = PRICES.get(model, (None, None))
    cost = cost_of(t_in, t_out, p_in, p_out) if p_in is not None else None
    line = f"Estimation (borne haute) : {calls} appels, ~{t_in} tokens en entrée, ~{t_out} en sortie"
    if args.provider == "ollama":
        line += f", coût 0 $, durée ~{calls * args.seconds_per_call / 3600:.1f} h à {args.seconds_per_call:.0f} s par appel (à mesurer avec llm-check)"
    else:
        line += f", coût ~{cost:.2f} $ avec {model}" if cost is not None else ", coût inconnu (donner --price-in/--price-out)"
    out(line)
    if args.dry_run:
        return EXIT_OK

    record = Path(args.record) if args.record else None
    replay = args.provider == "replay"
    if replay:
        if record is None or not record.exists():
            raise CliError("le mode replay exige --record vers un fichier existant")
        provider: LLMProvider = FakeProvider([])  # jamais appelé en rejeu
    elif args.provider == "ollama":
        if args.max_calls is not None and calls > args.max_calls:
            out(f"Refusé : l'estimation ({calls}) dépasse --max-calls ({args.max_calls}).")
            return EXIT_REFUSED
        make = provider_factory or (lambda m, effort: OllamaProvider(
            m, base_url=args.ollama_url, timeout=args.timeout, think=False if args.no_think else None))
        provider = make(model, args.effort)
    else:
        if args.max_calls is None or not args.yes:
            out("Refusé : avec Claude, --max-calls et --yes sont obligatoires (cela dépense de l'argent réel).")
            return EXIT_REFUSED
        if calls > args.max_calls:
            out(f"Refusé : l'estimation ({calls}) dépasse --max-calls ({args.max_calls}). Réduire la période ou relever le plafond.")
            return EXIT_REFUSED
        try:
            get_secret("ANTHROPIC_API_KEY")
        except MissingSecretError:
            out("Refusé : ANTHROPIC_API_KEY est absente (variable d'environnement ou ANTHROPIC_API_KEY_FILE).")
            return EXIT_REFUSED
        make = provider_factory or (lambda m, effort: AnthropicProvider(m, effort=effort))
        provider = make(model, args.effort)

    advisor = Advisor(Analyst(provider), daily_budget=10**9, reserved_for_positions=0,
                      price_in_per_mtok=p_in or 0.0, price_out_per_mtok=p_out or 0.0,
                      replay_only=replay, total_budget=args.max_calls)
    if record is not None and record.exists():
        out(f"{advisor.load(record)} avis rechargés depuis {record}")
    try:
        comp = compare_modes(run_series, strategy, advisor, **kwargs)
    finally:
        if record is not None and not replay:
            advisor.save(record)
            out(f"Avis enregistrés dans {record}")

    return _report(args, comp, advisor, run_series, strategy, model, out)


def _report(args, comp: Comparison, advisor: Advisor, series: CandleSeries, strategy, model, out) -> int:
    out("")
    out(comp.report())
    a = advisor.analyst
    out("")
    out(f"Appels réels : {advisor.calls_made} | cache : {advisor.cache_hits} | échecs : {a.failures} | "
        f"coût estimé : {advisor.cost_estimate:.2f} $ | prompt : {PROMPT_VERSION}")
    status = "ok"
    if advisor.refused_budget > 0 or advisor.replay_misses > 0:
        status = "invalide"
        out("RÉSULTAT INVALIDE : des avis manquent (budget épuisé ou contexte absent du rejeu). Ne tirer aucune conclusion.")
    elif advisor.calls_made and a.failures / advisor.calls_made > 0.5:
        status = "invalide"
        out(f"RÉSULTAT INVALIDE : {a.failures} appel(s) sur {advisor.calls_made} en échec (réseau, refus ou sortie invalide).")
    elif advisor.calls_made and a.failures / advisor.calls_made > 0.05:
        status = "peu fiable"
        out(f"ATTENTION : {a.failures} appel(s) sur {advisor.calls_made} en échec : résultat peu fiable.")
    out("Rappel : un backtest décrit le passé et ne garantit rien. Regarder l'intervalle de confiance et le nombre de trades.")
    if args.out:
        payload = json.loads(comp.to_json())
        payload["meta"] = {
            "csv": Path(args.csv).name, "bougies": len(series), "du": series.candles[0].time.isoformat(),
            "au": series.candles[-1].time.isoformat(), "strategie": args.strategy, "fournisseur": args.provider,
            "modele": model, "prompt": PROMPT_VERSION, "appels_reels": advisor.calls_made,
            "cout_estime": advisor.cost_estimate, "jeu_de_test_final": args.final_test, "statut": status,
            "genere_le": datetime.now(timezone.utc).isoformat(),
        }
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        out(f"Résultat écrit dans {args.out}")
    return EXIT_INVALID if status == "invalide" else EXIT_OK
