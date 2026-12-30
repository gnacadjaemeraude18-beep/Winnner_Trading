# Tableau de bord local

L'écran s'ouvre dans le navigateur, sur le PC où tournent MT5 et le moteur. Il n'est pas accessible depuis
le réseau. Son design vient de la [maquette](maquettes/dashboard.html).

> **État de la validation :** testé avec un faux MT5, pas encore avec un vrai terminal.

## Lancer (Windows, PowerShell)

Deux fenêtres, dans le même dossier du projet :

```powershell
.\.venv\Scripts\python.exe -m winner_trading live --broker mt5
.\.venv\Scripts\python.exe -m winner_trading dashboard
```

La page s'ouvre sur http://127.0.0.1:8765/. Fermer le tableau de bord n'arrête pas le moteur.

## Ce qu'il montre

- Le compte connecté dans MT5 (démo ou réel, dans sa devise), mis à jour toutes les 2 secondes.
- Les positions du moteur et ses trades fermés, lus dans l'historique de MT5 : les sorties par stop-loss y sont.
  Les trades ouverts à la main ne sont pas listés, mais ils comptent dans le solde et l'équité.
- La raison de chaque trade et l'avis de l'IA, d'après le journal du moteur.
- Un bandeau si le moteur est arrêté, ne répond plus, ou si MT5 est déconnecté.

Les heures sont celles du PC. Tant qu'aucun prix n'a bougé depuis le lancement (marché fermé), le décalage du
courtier est inconnu et l'écran indique « trades à l'heure du courtier ».

## Ce qu'il commande

| Réglage | Effet |
|---|---|
| Risque par trade | De 0,25 % au plafond du moteur (3 %). Appliqué aux prochains trades. Un `--risk` donné au lancement remplace la valeur enregistrée. |
| Pause | Plus de nouvelle position. Stops et surveillance continuent. Conservée au redémarrage. |
| Tout fermer | Crée le fichier `KILL`. Le moteur ferme ses positions puis s'arrête. Si le courtier refuse (marché fermé), il réessaie. Il faut lever l'arrêt avant de relancer. |

Le tableau de bord n'envoie aucun ordre et ne parle pas à MT5.

## Pour une autre interface (Flutter, par exemple)

Le moteur écrit `journal/etat.json` et lit `journal/reglages.json`. Le serveur local expose les mêmes données :

- `GET /api/etat`
- `POST /api/risque` `{"risque": 0.01}`
- `POST /api/nouvelles-positions` `{"actif": false}`
- `POST /api/urgence` `{"actif": true}`

Les `POST` exigent l'en-tête `X-Winner-T: 1`, et l'adresse doit être `127.0.0.1` ou `localhost`.
