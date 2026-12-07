# Architecture

## Flux

```
données de prix → Strategy.signal() → risk.position_size() → Broker → métriques
```

1. **Données** : liste de prix de clôture (chargement depuis un exchange à ajouter).
2. **Strategy** : lit les prix et renvoie un `Signal` (`BUY`, `SELL`, `HOLD`). Elle ne connaît ni le capital ni le broker.
3. **Risque** : calcule la taille de position à partir du capital et du stop-loss.
4. **Broker** : exécute l'ordre. `PaperBroker` simule avec de l'argent fictif et des frais.
5. **Backtest** : rejoue l'historique pas à pas et calcule rendement et drawdown.

## Choix de conception

- Une stratégie est **pure** : mêmes prix en entrée, même signal en sortie. Cela facilite les tests.
- Le backtest n'utilise que les prix **jusqu'à la bougie courante** (pas de fuite du futur).
- Un futur modèle d'IA s'ajoutera comme une `Strategy` de plus, sans toucher au risque ni au broker.
