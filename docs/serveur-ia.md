# Serveur d'IA open source

Le projet n'utilise pas d'IA payante à l'appel. Le « noyau » est un modèle open source servi par
[Ollama](https://ollama.com) sur **notre** serveur. Il se branche à la place de n'importe quel autre
fournisseur grâce à l'interface de `src/winner_trading/llm/provider.py` : changer de modèle ne change
que le nom dans la configuration.

## Ce que le modèle doit savoir faire

Lire un contexte (bougies, indicateurs, position, actualités) et répondre **uniquement** avec le JSON
demandé. Le format est vérifié deux fois : Ollama contraint la sortie au schéma, puis notre code la
revalide. Toute réponse hors format devient un avis neutre : aucune position n'est ouverte sur une
réponse douteuse.

## Choisir le modèle : la limite, c'est la machine

Les meilleurs modèles ouverts du moment sont énormes et ne tournent pas sur un petit serveur. Les
classements consultés en décembre 2026 (blogs et tableaux de comparaison, aux noms de versions parfois
incohérents, **à vérifier** avant de s'y fier) citent en tête Kimi K3.1 Pro, DeepSeek V4.1 Flash et
Tencent Hy4. Ce sont des modèles de centre de données (plusieurs cartes graphiques).

| Machine | Ce qui tient en pratique | Remarque |
|---|---|---|
| Serveur Oracle gratuit (processeur ARM, environ 2 cœurs et 12 Go de mémoire, sans carte graphique ; source : [page officielle Oracle](https://www.oracle.com/cloud/free/)) | `qwen3:8b` en premier. `qwen3:14b` tient à peine et sera très lent | lent : plusieurs secondes à plusieurs minutes par avis (à mesurer). Acceptable en bougies d'une heure, long pour un backtest |
| Une carte graphique de 24 Go | modèles de 27 à 32 milliards, par exemple `qwen3:32b` | bien plus rapide et plus fiable |
| Plusieurs cartes graphiques | les plus gros modèles ouverts | location chère : hors du budget zéro |

Les noms exacts se vérifient dans la bibliothèque d'Ollama (<https://ollama.com/library>), qui change
souvent. **Ne pas choisir un modèle sur un classement : le mesurer** avec `llm-check`.

> Correction : une première version de ce guide annonçait 24 Go. L'offre gratuite lue sur la page d'Oracle donne
> environ 12 Go pour la machine ARM (1 500 heures de processeur et 9 000 Go-heures par mois). Les 300 $ de crédit
> d'essai (30 jours) permettent peut-être de tester plus gros ; non vérifié.

## Installer sur le serveur Linux (non testé sur ton serveur : à adapter)

Suivre la page d'installation officielle d'Ollama pour Linux (<https://ollama.com/download>), qui
installe Ollama comme un service. Puis, sur le serveur :

```bash
ollama pull qwen3:8b                  # télécharge le modèle (plusieurs Go)
curl http://localhost:11434/api/tags   # le serveur répond
```

- Ollama écoute par défaut sur `localhost` uniquement : **ne pas l'exposer sur Internet** (aucune
  authentification). La plateforme tourne sur la même machine, elle n'en a pas besoin.
- Les modèles à « réflexion » sont très lents : utiliser `--no-think` pour la couper.

## Vérifier avant de s'en servir

```bash
# 1. Le modèle respecte-t-il le format, à quelle vitesse, avec quel biais ?
python -m winner_trading llm-check --model qwen3:8b --csv xauusd_h1.csv --no-think
# 2. Combien d'appels et combien de temps pour une comparaison complète ?
python -m winner_trading compare --csv xauusd_h1.csv --provider ollama --dry-run --seconds-per-call 60
# 3. La comparaison (gratuite, les avis sont enregistrés pour ne jamais être recalculés)
python -m winner_trading compare --csv xauusd_h1.csv --provider ollama --record avis.json --out resultat.json
```

`llm-check` déclare un modèle **non fiable** s'il casse le format plus d'une fois sur dix, ou s'il
répond toujours la même direction (il n'analyse alors rien). Il ne dit **rien de la rentabilité** :
seule la commande `compare` sur un historique réel répond à « l'IA apporte-t-elle quelque chose ? ».

## Notre propre modèle

Un modèle de machine learning entraîné sur notre historique reste possible plus tard, à côté : il se
branche par la même interface, et le backtest décide s'il fait mieux ou pire que le modèle ouvert.
