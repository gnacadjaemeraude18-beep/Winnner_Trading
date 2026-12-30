# Cerveau dans le cloud, MT5 et tableau de bord sur le PC

Architecture cible du 30 décembre 2026 : l'IA dans le cloud, MT5 et le tableau de bord sur le PC. Garder aussi la règle et
le risque sur le PC est un choix de conception, encore à confirmer. Elle remplace la répartition des machines décrite dans
[architecture.md](architecture.md), où le bot, le risque et le tableau de bord étaient aussi dans le cloud.

```mermaid
flowchart LR
    subgraph C["Cloud"]
        IA["Cerveau : modèle maison"]
    end
    subgraph PC["PC de l'utilisateur (Windows)"]
        M["MT5"] <--> E["Moteur : règle, risque, stops, journal"]
        E --> D["Tableau de bord (à faire)"]
    end
    E -- "bougies" --> IA
    IA -- "réduire, bloquer ou laisser" --> E
```

| | Cloud | PC |
|---|---|---|
| Contient | le modèle de l'IA | MT5, la règle, le moteur de risque, les stops, le journal |
| Reçoit | des bougies, rien d'autre | un avis, jamais un ordre |
| Ne connaît pas | le compte, le capital, les positions | le contenu du modèle |

La règle et le risque restent sur le PC pour qu'une position ouverte soit toujours gérée sans Internet vers le cloud.

## Si le cloud ne répond pas

- À l'entrée, le moteur attend au plus 5 secondes (`--ai-timeout`), puis suit la règle seule et écrit
  `ia_indisponible` dans le journal. Il rappelle le cloud à l'entrée suivante.
- Une position ouverte n'est pas concernée : stops et sorties ne dépendent jamais du cloud.
- Si le PC lui-même s'éteint, le dernier stop reste chez le courtier, mais plus rien ne le remonte.

`architecture.md` prévoit une autre conduite quand l'IA est muette (aucune nouvelle entrée). Le moteur en direct
suit aujourd'hui la règle seule ; ce choix est à revoir si l'IA devient indispensable à l'entrée.

## Sécurité de la liaison

- HTTPS obligatoire, sauf entre deux programmes de la même machine. Redirections refusées.
- Demandes et réponses signées avec un secret partagé, `BRIDGE_SHARED_SECRET` (32 caractères minimum). Une réponse
  falsifiée ou rejouée est refusée. L'horloge du PC doit être juste à 5 minutes près.
- Le PC appelle le cloud ; aucun port n'est ouvert sur le PC.
- Un seul secret pour l'instant : avant plusieurs utilisateurs, il en faudra un par personne, révocable.

## Essayer sur une seule machine

Il faut un modèle, créé avec `compare-ai --save` (voir le [README](../README.md)). Dans PowerShell :

```powershell
# fenêtre 1 : le cerveau
$env:BRIDGE_SHARED_SECRET = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:BRIDGE_SHARED_SECRET      # à recopier dans la fenêtre 2
python -m winner_trading brain --model models/amplitude.json

# fenêtre 2 : le moteur, sur l'historique
$env:BRIDGE_SHARED_SECRET = "<le même secret>"
python -m winner_trading live --broker replay --data XAUUSD_H1.csv --ai-url http://127.0.0.1:8080
```

Avec MT5 (démo), remplacer `--broker replay --data ...` par `--broker mt5`.

## Mettre en ligne

`docker build --target brain -t winner-trading-brain .` donne l'image. À l'exécution, monter le modèle dans
`/app/models` et fournir le secret (`BRIDGE_SHARED_SECRET` ou `BRIDGE_SHARED_SECRET_FILE`). Le service écoute en HTTP sur
`PORT` (8080) : le HTTPS vient de l'hébergeur ou d'un reverse proxy. Contrôle de vie : `GET /health`.

## Reste à faire

1. Choisir l'hébergeur et mettre le cerveau en ligne.
2. Tableau de bord local, alimenté par le journal du PC.
3. Envoyer au cloud le résultat des trades pour réentraîner le modèle. Préalable : le moteur doit
   journaliser les sorties par stop, ce qu'il ne fait pas encore.
