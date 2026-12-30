"""Assemble ce que l'écran affiche : l'état publié par le moteur et le journal des décisions."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..live.etat import RISQUE_MIN, ecrire_json, lire_json, risque_valide

MUET_S = 30  # le moteur publie toutes les 2 s : au-delà, il est arrêté ou figé
MAX_EVENEMENTS = 40


def _nombre(v, digits: int = 2) -> str:
    return f"{v:,.{digits}f}".replace(",", " ").replace(".", ",") if isinstance(v, (int, float)) else "?"


def _pct(v) -> str:
    return f"{_nombre(v * 100)} %" if isinstance(v, (int, float)) else str(v)


def _raison_refus(texte: str) -> str:
    found = re.search(r"reason=(['\"])(.*?)\1\)?$", texte)
    return found.group(2) if found else texte


def _analyse(e: dict) -> str:
    au_dessus = e.get("signal") == "achat"
    texte = (f"Clôture à {_nombre(e.get('cloture'))}, {'au-dessus' if au_dessus else 'sous'} "
             f"de la moyenne des 200 dernières heures ({_nombre(e.get('sma'))}).")  # fmt: skip
    if e.get("positions"):
        return texte + (" Position conservée." if au_dessus else " Signal de sortie.")
    return texte + (" Signal d'achat." if au_dessus else " Pas d'achat.")


def _ia(e: dict) -> str:
    raison = f" {e['raison']}" if e.get("raison") else ""
    if e.get("bloque"):
        avis = "bloquer l'entrée"
    elif isinstance(e.get("facteur"), (int, float)) and e["facteur"] < 1:
        avis = f"réduire la taille à {e['facteur']:.0%}".replace("%", " %")
    else:
        avis = "laisser passer"
    return f"Avis : {avis} ({'appliqué' if e.get('applique') else 'noté, sans effet sur les ordres'}).{raison}"


def _ordre(e: dict) -> str:
    res = str(e.get("resultat", ""))
    if "status='rejected'" in res:
        return f"Ordre refusé par le courtier : {_raison_refus(res)}"
    return "Achat envoyé et accepté par le courtier."


TEXTES = {
    "analyse": ("Analyse", _analyse),
    "ordre": ("Ordre", _ordre),
    "ordre_refuse": ("Pas d'ordre", lambda e: str(e.get("raison", ""))),
    "fermeture": ("Fermeture", lambda e: (
        f"Fermeture refusée par le courtier : {_raison_refus(str(e['resultat']))}"
        if "status='rejected'" in str(e.get("resultat", "")) else str(e.get("raison", "")))),
    "stop_resserre": ("Stop remonté", lambda e: f"De {_nombre(e.get('ancien'))} à {_nombre(e.get('nouveau'))}."),
    "historique_insuffisant": ("Attente", lambda e: f"Seulement {e.get('disponibles')} bougies disponibles."),
    "arret_urgence": ("Arrêt d'urgence", lambda e: f"{e.get('positions_fermees', 0)} position(s) fermée(s)."),
    "arret_urgence_incomplet": ("Arrêt d'urgence", lambda e: f"Fermeture incomplète, nouvel essai : {e.get('raison')}"),
    "ia_avis": ("IA", _ia),
    "ia_indisponible": ("IA", lambda e: f"Indisponible, règle seule. {e.get('raison', '')}"),
    "entree_bloquee_ia": ("IA", lambda e: f"Entrée bloquée. {e.get('raison', '')}"),
    "reglage_risque": ("Réglage", lambda e: f"Risque par trade : {_pct(e.get('ancien'))} → {_pct(e.get('nouveau'))}."),
    "reglage_refuse": ("Réglage", lambda e: f"Valeur refusée ({e.get('valeur')}), plafond {_pct(e.get('plafond'))}."),
    "pause": ("Pause", lambda e: "Plus aucune nouvelle position. Les stops restent actifs."),
    "reprise": ("Reprise", lambda e: "Les nouvelles positions sont de nouveau autorisées."),
    "test_unique": ("Ordre test", lambda e: str(e.get("message", "")).strip()),
}  # fmt: skip


class Donnees:
    def __init__(self, dossier: str | Path, kill_file: str | Path = "KILL"):
        self.dossier, self.kill_defaut = Path(dossier), Path(kill_file)
        self._cle, self._journal = None, []

    # --- lecture ------------------------------------------------------------------------------------
    def _lire_journal(self, path: Path) -> list[dict]:
        try:
            st = path.stat()
            if (cle := (path, st.st_mtime_ns, st.st_size)) == self._cle:
                return self._journal
            lignes = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        events = []
        for ligne in lignes:
            try:
                e = json.loads(ligne)
            except ValueError:
                continue  # ligne coupée par un arrêt brutal
            if isinstance(e, dict) and isinstance(e.get("evenement"), str):
                events.append(e)
        self._cle, self._journal = cle, events
        return events

    def _kill(self, etat: dict | None) -> Path:
        return Path((etat or {}).get("fichier_kill") or self.kill_defaut)

    @staticmethod
    def _expliquer(trade: dict, journal: list[dict]) -> dict:
        """Ajoute au trade ce que le journal sait de son entrée, de l'avis de l'IA et de sa sortie."""
        ident, ticket = str(trade.get("id") or ""), trade["ticket"]
        out = {"raison": None, "ia": None, "stop_initial": None, "sortie_raison": None, "examen": None,
               "test": ident.startswith("test-")}  # fmt: skip
        analyse = avis = None
        for e in journal:
            kind = e["evenement"]
            if kind == "analyse":
                analyse, avis = e, None
            elif kind in ("ia_avis", "ia_indisponible"):
                avis = e
            elif kind == "ordre":
                demande, resultat = str(e.get("demande", "")), str(e.get("resultat", ""))
                if f"ticket={ticket}," in resultat or (ident and f"client_id='{ident}" in demande):
                    out["raison"] = _analyse({**analyse, "positions": 0}) if analyse else None
                    out["ia"] = TEXTES[avis["evenement"]][1](avis) if avis else None
                    stop = re.search(r"stop=([\d.]+)", demande)
                    out["stop_initial"] = float(stop.group(1)) if stop else None
            elif e.get("ticket") == ticket and kind == "fermeture":
                out["sortie_raison"] = e.get("raison")
            elif e.get("ticket") == ticket and kind == "supervision":
                out["examen"] = e.get("t")
        return out

    def lire(self) -> dict:
        etat = lire_json(self.dossier / "etat.json")
        journal = self._lire_journal(Path((etat or {}).get("journal") or self.dossier / "live.jsonl"))
        evenements = [
            {"t": e.get("t"), "type": e["evenement"], "titre": TEXTES[e["evenement"]][0],
             "texte": TEXTES[e["evenement"]][1](e)}
            for e in journal[-400:] if e["evenement"] in TEXTES
        ][-MAX_EVENEMENTS:][::-1]  # fmt: skip
        reglages = lire_json(self.dossier / "reglages.json") or {}
        base = {"evenements": evenements, "risque_min": RISQUE_MIN, "reglages": reglages}
        if etat is None:
            return {**base, "statut": "jamais", "etat": None, "kill": self._kill(None).exists()}
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(etat["maj"])).total_seconds()
        if etat.get("arret"):
            statut = "arrete"
        elif age > MUET_S:
            statut = "muet"
        else:
            statut = "actif" if etat.get("nouvelles_positions") else "pause"
        for t in [*etat["positions"], *etat["trades"]]:
            t.update(self._expliquer(t, journal))
        return {**base, "statut": statut, "age_s": round(age), "etat": etat, "kill": self._kill(etat).exists()}

    # --- commandes ------------------------------------------------------------------------------------
    def _regler(self, **valeurs) -> None:
        path = self.dossier / "reglages.json"
        ecrire_json(path, {**(lire_json(path) or {}), **valeurs})

    def regler_risque(self, valeur) -> None:
        cap = (lire_json(self.dossier / "etat.json") or {}).get("risque_plafond", 0.03)
        if not risque_valide(valeur, cap):
            raise ValueError(f"Le risque doit être entre {_pct(RISQUE_MIN)} et {_pct(cap)}.")
        self._regler(risque=round(float(valeur), 6))

    def autoriser(self, actif) -> None:
        if not isinstance(actif, bool):
            raise TypeError("Valeur invalide.")
        self._regler(nouvelles_positions=actif)

    def urgence(self, actif) -> None:
        """Crée le fichier KILL : c'est le moteur qui ferme les positions, jamais le tableau de bord."""
        if not isinstance(actif, bool):
            raise TypeError("Valeur invalide.")
        if not actif:
            self._kill(lire_json(self.dossier / "etat.json")).unlink(missing_ok=True)
            return
        d = self.lire()
        if d["statut"] not in ("actif", "pause"):
            raise ValueError("Le moteur ne tourne pas : il ne peut rien fermer. Fermez les positions dans MT5.")
        self._kill(d["etat"]).write_text("arrêt d'urgence demandé depuis le tableau de bord\n", encoding="utf-8")
