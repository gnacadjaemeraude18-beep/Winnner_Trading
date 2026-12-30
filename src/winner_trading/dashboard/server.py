"""`python -m winner_trading dashboard` : serveur web local du tableau de bord.

Il n'écoute que sur ce PC (127.0.0.1). Une page web ouverte ailleurs dans le navigateur ne peut pas lui
donner de commande : l'adresse demandée est vérifiée et chaque commande exige un en-tête particulier.
"""

from __future__ import annotations

import argparse
import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .donnees import Donnees

PAGE = Path(__file__).with_name("index.html")
MAX_BODY = 1000


def creer_serveur(donnees: Donnees, port: int) -> ThreadingHTTPServer:
    commandes = {
        "/api/risque": lambda b: donnees.regler_risque(b.get("risque")),
        "/api/nouvelles-positions": lambda b: donnees.autoriser(b.get("actif")),
        "/api/urgence": lambda b: donnees.urgence(b.get("actif")),
    }

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode())

        def _local(self) -> bool:
            p = self.server.server_address[1]
            if self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}"):
                return True
            self._json(403, {"erreur": "adresse refusée"})
            return False

        def do_GET(self) -> None:
            if not self._local():
                return
            if self.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html")
            elif self.path == "/api/etat":
                try:
                    self._json(200, donnees.lire())
                except Exception as exc:  # noqa: BLE001 - l'écran affiche l'erreur
                    self._json(500, {"erreur": f"{type(exc).__name__}: {exc}"})
            else:
                self._json(404, {"erreur": "introuvable"})

        def do_POST(self) -> None:
            if not self._local():
                return
            commande = commandes.get(self.path)
            if commande is None:
                return self._json(404, {"erreur": "introuvable"})
            if self.headers.get("X-Winner-T") != "1":
                return self._json(403, {"erreur": "commande refusée"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 < size <= MAX_BODY:
                    raise ValueError("Demande invalide.")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise TypeError("Demande invalide.")
                commande(body)
            except (ValueError, TypeError) as exc:
                return self._json(400, {"erreur": str(exc)})
            except OSError as exc:
                return self._json(500, {"erreur": f"Écriture impossible : {exc}"})
            self._json(200, {"ok": True})

        def log_message(self, *_args) -> None:
            pass

    class Serveur(ThreadingHTTPServer):
        allow_reuse_address = os.name != "nt"  # sous Windows, deux serveurs partageraient le même port

    return Serveur(("127.0.0.1", port), Handler)


def run(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="winner_trading dashboard", description="Tableau de bord local")
    p.add_argument("--journal", default="journal/live.jsonl", help="même valeur que pour la commande live")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="ne pas ouvrir le navigateur")
    a = p.parse_args(argv)
    try:
        server = creer_serveur(Donnees(Path(a.journal).parent), a.port)
    except OSError as exc:
        print(f"Port {a.port} indisponible ({exc}). Le tableau de bord est peut-être déjà ouvert, sinon : --port {a.port + 1}")
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Tableau de bord : {url} (Ctrl+C pour le fermer, le moteur continue)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
