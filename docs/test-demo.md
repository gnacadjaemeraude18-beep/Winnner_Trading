# Tester sur un compte démo MT5

Ce guide fait tourner le moteur sur un compte **démo** MT5 : vrais prix, faux argent. Le moteur
**refuse de démarrer sur un compte réel** (vérifié dans le code, aucune option pour le contourner).

> L'adaptateur MT5 (`live/mt5.py`) a été écrit d'après la documentation du paquet Python
> `MetaTrader5` mais **n'a pas encore été exécuté contre un vrai terminal**. La première séance
> sert aussi à le valider. Surveiller les premiers ordres à l'écran.

## Ce que fait le moteur

- À chaque bougie H1 terminée : il achète si le prix est au-dessus de sa moyenne des 200 dernières
  bougies, et il ferme quand le prix repasse dessous. Achat seulement, une seule position.
- Chaque ordre porte un stop-loss (4 ATR). Le stop suit le prix à la hausse (6 ATR sous le plus haut), il ne
  recule jamais.
- Taille = risque choisi (1 % par défaut, plafond 3 %), sans effet de levier.
- Moteur de risque : limites de perte journalière, hebdomadaire et de repli.
- Journal de chaque décision dans `journal/live.jsonl`.

## Étapes (Windows)

1. Ouvrir MT5 et se connecter à un compte **démo** (Fichier > Ouvrir un compte > démo).
2. Outils > Options > Expert Advisors : cocher « Autoriser le trading algorithmique ».
3. Installer Python 3.10+ puis, dans le dossier du projet : `pip install -e . MetaTrader5`
4. Vérifier le nom exact du symbole chez le courtier (souvent `XAUUSD`, parfois `GOLD` ou `XAUUSD.m`).
5. Lancer : `python -m winner_trading live --broker mt5 --symbol XAUUSD --risk 0.01`
6. Arrêt d'urgence : créer un fichier nommé `KILL` dans le dossier de lancement. Le moteur ferme
   tout et s'arrête. Ctrl+C arrête le moteur mais laisse les stops en place chez le courtier.

## Rejouer l'historique (sans MT5)

`python -m winner_trading live --broker replay --data XAUUSD_H1.csv`

Même moteur, broker simulé (spread et glissement inclus).

## Activer l'IA maison (facultatif)

Par défaut, la règle décide seule. Pour ajouter l'avis du modèle d'amplitude :
`pip install -r requirements-ml.txt`, créer le modèle avec `compare-ai --save` (voir le README), puis ajouter
`--ai-model models/amplitude.json` à la commande. L'IA note alors son avis sans bloquer aucun ordre. Pour
qu'elle puisse réduire ou bloquer une entrée, ajouter aussi `--ai-apply` ; elle ne peut jamais toucher au stop
ni dépasser les limites de risque. Dans le journal : `ia_avis`, `entree_bloquee_ia` et `ia_indisponible`
(retour à la règle seule). N'utiliser `--ai-apply` que si `compare-ai` montre un gain.

## Critères avant d'aller plus loin (US-8.4)

Au moins 4 semaines de démo, au moins 20 trades, repli maximal respecté, aucun incident non résolu,
et un écart expliqué avec le replay. Pas de compte réel avant.
