# Winnner_Trading

Plateforme de trading algorithmique en **Python** : un moteur de **backtest**, un **paper trading** (argent fictif) et un cadre pour tester des stratégies à règles, et plus tard des signaux issus de modèles d'IA.

> ⚠️ **Projet éducatif.** Aucun ordre réel n'est envoyé : seul le mode simulation est implémenté.
> Rien ici n'est un conseil financier, et aucun gain n'est garanti. Le trading comporte un risque de perte en capital.

## Objectifs

1. Construire un **bot à règles** simple et auditable (croisement de moyennes mobiles pour commencer).
2. Le valider avec un **backtest honnête** (frais, pas de fuite de données, séparation entraînement/test).
3. Le faire tourner en **paper trading** pendant plusieurs semaines.
4. Ajouter ensuite une **couche IA** qui produit un signal, tandis que le bot garde la main sur l'exécution et le risque (approche hybride).

## Architecture

```
src/winner_trading/
├── config.py           # Chargement de la configuration (YAML + variables d'environnement)
├── risk.py             # Taille de position, stop-loss, limites de risque
├── backtest.py         # Moteur de backtest et métriques
├── strategies/
│   ├── base.py         # Interface Strategy et type Signal
│   └── sma_cross.py    # Stratégie : croisement de moyennes mobiles
└── broker/
    └── paper.py        # Broker simulé (argent fictif)
tests/                  # Tests unitaires (pytest)
docs/                   # Architecture et feuille de route
config/                 # Exemple de configuration
```

Détails dans [docs/architecture.md](docs/architecture.md) et [docs/roadmap.md](docs/roadmap.md).

## Démarrage

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

Copier `config/config.example.yaml` en `config/config.yaml` et `.env.example` en `.env` pour personnaliser. Ces deux fichiers sont ignorés par git.

## Principes

- **Paper trading d'abord.** Aucun mode « réel » tant que la stratégie n'a pas tenu des semaines en simulation.
- **Les secrets restent hors du dépôt** : clés d'API dans `.env`, jamais commitées.
- **Le risque avant le signal** : chaque ordre passe par `risk.py`.
- **Tout est testé** : une règle de stratégie sans test n'est pas fiable.

## Licence

À définir.
