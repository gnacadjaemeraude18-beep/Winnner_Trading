# Winnner_Trading

[![CI](https://github.com/gnacadjaemeraude18-beep/Winnner_Trading/actions/workflows/ci.yml/badge.svg)](https://github.com/gnacadjaemeraude18-beep/Winnner_Trading/actions/workflows/ci.yml)

Plateforme de trading algorithmique en **Python** : moteur de **backtest**, **paper trading** (argent fictif) puis **trading réel**, en **approche hybride** : un **bot à règles** (discipline) et une **IA maison** (modèle entraîné sur nos propres données) travaillent ensemble, sous le contrôle d'un moteur de risque indépendant.

> ⚠️ **Projet personnel.** Le trading comporte un risque de perte en capital et aucun gain n'est garanti.
> Pour l'instant seul le mode simulation (`paper`) est implémenté : aucun ordre réel n'est envoyé.

## Objectifs

1. Construire un **bot à règles** simple et auditable (croisement de moyennes mobiles pour commencer).
2. Le valider avec un **backtest honnête** (frais, pas de fuite de données, séparation entraînement/test).
3. Le faire tourner en **paper trading** pendant plusieurs semaines.
4. Passer au **trading réel** avec un petit capital et des limites de risque strictes.
5. Ajouter une **IA maison** (aucun service d'IA externe) qui donne un avis, tandis que le bot garde la main sur l'exécution et le risque (approche hybride).

## Architecture

![Architecture](docs/architecture.png)

Broker → MetaTrader 5 + Bridge → plateforme bot + IA (cloud / VPS) → dashboard en lecture seule. Le code ci-dessous est la partie déjà en place (stratégies, risque, backtest, paper).

```
src/winner_trading/
├── config.py           # Configuration par environnement (backtest / paper / live) et garde-fous
├── logs.py             # Logs JSON, identifiant de décision, masquage des secrets
├── secrets.py          # Lecture des secrets (variable ou fichier), valeur jamais affichée
├── risk.py             # Taille de position et moteur de risque (stop, pertes, exposition)
├── data.py             # Bougies datées, chargeur CSV, règle anti-fuite du futur
├── quality.py          # Contrôle qualité des données
├── indicators.py       # SMA, EMA, RSI, ATR, Bollinger
├── llm/                # Contrat d'avis : contexte, avis structuré, budget et rejeu (aucun fournisseur externe)
├── ml/                 # Modèle maison : indicateurs, entraînement walk-forward, prévision de volatilité
├── brain/              # Cerveau séparé : service cloud de l'IA et liaison signée avec le PC
├── live/               # Moteur en direct : règle, risque, avis de l'IA (facultatif), supervision, journal, broker simulé et MT5 (démo)
├── hybrid_backtest.py  # Backtest bot / IA / hybride avec sorties et surveillance
├── compare.py          # Comparaison des modes et valeur des sorties de l'IA
├── exits.py            # Règles de sortie : priorité, stop jamais élargi, avis IA filtré, anti-bascule
├── supervision.py      # Surveillance IA des positions ouvertes et chien de garde
├── decider.py          # Décideur hybride : règles + avis de l'IA
├── validation.py       # Test automatique de non-lecture du futur
├── backtest.py         # Backtest simple (historique, conservé pour les tests)
├── backtester.py       # Backtest réaliste : spread, slippage, stop, lots, moteur de risque
├── costs.py            # Instrument (lots) et coûts du broker
├── metrics.py          # Sharpe, Sortino, drawdown, profit factor, intervalle de confiance
├── walkforward.py      # Validation walk-forward et jeu de test final
├── strategies/
│   ├── base.py         # Interface Strategy et type Signal
│   ├── sma_cross.py    # Tendance : croisement de moyennes mobiles
│   ├── mean_reversion.py # Retour à la moyenne (RSI)
│   └── breakout.py     # Cassure (Donchian)
└── broker/
    └── paper.py        # Broker simulé (argent fictif)
tests/                  # Tests unitaires (pytest)
docs/                   # Architecture et feuille de route
config/                 # Exemple de configuration
```

Schéma et flux dans [docs/architecture.md](docs/architecture.md) et [docs/roadmap.md](docs/roadmap.md) ; backlog complet dans [docs/user-stories.md](docs/user-stories.md).

## Démarrage

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

### Docker

Dépendances verrouillées dans `requirements.lock` (exécution) et `requirements-dev.lock` (tests). Regénérer avec `pip-compile` après un changement dans `pyproject.toml`.

```bash
docker build --target test -t winner-trading-test . && docker run --rm winner-trading-test   # tests
docker build -t winner-trading . && docker run --rm -v ./config:/app/config winner-trading     # exécution
```

La configuration et les secrets sont fournis à l'exécution (volume, variables, fichiers `*_FILE`), jamais copiés dans l'image.

Trois environnements : `backtest`, `paper` (défaut) et `live`. Copier `config/config.paper.example.yaml` en `config/config.paper.yaml` (idem pour les autres) et `.env.example` en `.env`. Ces fichiers sont ignorés par git. L'environnement se choisit avec `WT_ENV` (défaut : `paper`). Le mode `live` exige en plus `live_confirmation` dans le fichier et `WT_ALLOW_LIVE=1`.

## Principes

- **Paper trading d'abord.** Le mode réel n'est activé qu'après des semaines de simulation concluantes, avec un petit capital au départ.
- **Les secrets restent hors du dépôt** : secret du Bridge et base de données dans `.env`, jamais commités. Les identifiants du compte broker restent dans MetaTrader 5, sur le VPS.
- **Le risque avant le signal** : chaque ordre passe par `risk.py`.
- **Tout est testé** : une règle de stratégie sans test n'est pas fiable.

## Licence

À définir.

## Modèle maison (entraînement sur nos données)

Aucune IA externe : le modèle s'entraîne sur l'historique XAUUSD de l'utilisateur (LightGBM). Installer :
`pip install -r requirements-ml.txt`, puis :

```
python -m winner_trading train --data XAUUSD_H1.csv --target direction   # prédire la direction
python -m winner_trading train --data XAUUSD_H1.csv --target vol         # prédire l'amplitude
```

Validation en walk-forward (apprendre sur le passé, tester sur une année jamais vue), entrée à
l'ouverture suivante, coûts réalistes, comparaison au bot et à « acheter toujours ». Résultats
mesurés (7 ans de H1, 2020-2026) : la direction à 4 h ne bat pas le hasard après coûts (AUC autour de
0,50) ; l'amplitude est en partie prévisible, surtout grâce à l'heure de la journée.

### L'IA dans le moteur en direct

Le modèle d'amplitude peut donner un avis à chaque entrée : laisser la taille prévue, la réduire de moitié ou
bloquer l'entrée. Il ne choisit ni le sens ni le stop, passe après le moteur de risque et ne peut pas
augmenter une taille. Il est **désactivé par défaut** ; sans modèle, ou en cas d'erreur, la règle décide seule.

```
python -m winner_trading compare-ai --data XAUUSD_H1.csv --save models/amplitude.json
python -m winner_trading live --broker replay --data XAUUSD_H1.csv --ai-model models/amplitude.json
```

`compare-ai` rejoue le moteur avec et sans IA, frais inclus (spread, glissement, commission ; pas les frais de
nuit). Pour chaque année de test, le modèle apprend sur les années antérieures et se règle sur la précédente.
Seul `compare-ai` mesure l'IA : un replay avec un modèle qui a appris sur les mêmes bougies est trop optimiste.
Les heures du fichier d'entraînement doivent être celles du serveur MT5, comme en direct.

### L'IA dans le cloud, MT5 sur le PC

`python -m winner_trading brain --model models/amplitude.json` sert le modèle ; sur le PC, `live --ai-url https://...`
l'utilise à distance. Si le cloud ne répond pas, la règle décide seule. Voir [docs/cloud-et-pc.md](docs/cloud-et-pc.md).

## Tester sur un compte démo MT5

```
python -m winner_trading live --broker replay --data XAUUSD_H1.csv      # rejouer l'historique
python -m winner_trading live --broker mt5 --symbol XAUUSD --risk 0.01  # compte DÉMO seulement
```

Le moteur refuse de démarrer sur un compte réel. Guide complet : [docs/test-demo.md](docs/test-demo.md).
