"""Décideur hybride : règles + avis de l'IA (US-5.1, 5.2, 5.4).

Table de décision pour une ENTRÉE (le bot propose, l'IA confirme, réduit ou bloque) :

| signal du bot | avis de l'IA                                   | résultat                     |
|---------------|------------------------------------------------|------------------------------|
| achat         | long, confiance >= seuil                       | accord : taille normale      |
| achat         | long sous le seuil, ou neutre                  | doute : taille réduite       |
| achat         | short, confiance >= seuil                      | désaccord : pas de trade     |
| achat         | short sous le seuil                            | doute : taille réduite       |
| achat         | avis invalide / panne / budget                 | pas de nouvelle position     |
| tout          | événement majeur                               | pause : pas de trade         |
| conserver     | quoi que dise l'IA                             | rien : l'IA ne crée pas un trade |

La fermeture sur signal de vente n'est jamais bloquée par l'IA. Les seuils viennent de la config
côté serveur, jamais du tableau de bord. L'IA ne peut ni exécuter ni élargir un stop : ce module
ne renvoie qu'une décision, le moteur de risque garde son droit de veto.
"""
import logging
from dataclasses import dataclass

from .llm.schema import Advice
from .strategies import Signal

log = logging.getLogger("winner_trading.decision")

OPEN, CLOSE, NONE = "ouvrir", "fermer", "rien"


@dataclass(frozen=True)
class DecisionConfig:
    confidence_threshold: float = 0.6
    reduced_size: float = 0.5  # fraction de la taille normale en cas de doute

    def __post_init__(self):
        if not 0.0 < self.confidence_threshold <= 1.0:
            raise ValueError("confidence_threshold doit être dans ]0, 1]")
        if not 0.0 < self.reduced_size < 1.0:
            raise ValueError("reduced_size doit être dans ]0, 1[")

    @classmethod
    def from_dict(cls, d: dict | None) -> "DecisionConfig":
        return cls(**(d or {}))


@dataclass(frozen=True)
class Decision:
    action: str  # OPEN | CLOSE | NONE
    size_factor: float  # 1.0 = taille normale, 0 si aucune ouverture
    case: str  # accord | doute | desaccord | pause | ia_indisponible | bot_neutre | fermeture
    bot_signal: str
    ai_direction: str
    ai_confidence: float
    reason: str


def decide(
    bot_signal: Signal,
    advice: Advice | None,
    config: DecisionConfig | None = None,
    *,
    has_position: bool = False,
    major_event: bool = False,
) -> Decision:
    cfg = config or DecisionConfig()
    ai_dir = advice.direction if advice else "n/a"
    ai_conf = advice.confidence if advice else 0.0

    def out(action, size, case, reason):
        d = Decision(action, size, case, bot_signal.name, ai_dir, ai_conf, reason)
        log.info("decision", extra={"action": action, "cas": case, "bot": bot_signal.name, "ia": ai_dir,
                                    "confiance": ai_conf, "taille": size})
        return d

    if bot_signal is Signal.SELL:
        if has_position:
            return out(CLOSE, 0.0, "fermeture", "signal de vente du bot : l'IA ne bloque jamais une fermeture")
        return out(NONE, 0.0, "bot_neutre", "vente sans position : long seulement")
    if bot_signal is Signal.HOLD:
        return out(NONE, 0.0, "bot_neutre", "le bot ne propose rien : l'IA ne crée pas de trade")
    # signal d'achat
    if has_position:
        return out(NONE, 0.0, "bot_neutre", "position déjà ouverte")
    if major_event:
        return out(NONE, 0.0, "pause", "événement majeur : pause")
    if advice is None or not advice.valid:
        why = advice.error if advice else "pas d'avis"
        return out(NONE, 0.0, "ia_indisponible", f"avis IA inutilisable ({why}) : pas de nouvelle position")
    strong = advice.confidence >= cfg.confidence_threshold
    if advice.direction == "long" and strong:
        return out(OPEN, 1.0, "accord", "bot et IA d'accord")
    if advice.direction == "short" and strong:
        return out(NONE, 0.0, "desaccord", "l'IA contredit le bot avec confiance : pas de trade")
    return out(OPEN, cfg.reduced_size, "doute", "IA neutre ou peu sûre : taille réduite")
