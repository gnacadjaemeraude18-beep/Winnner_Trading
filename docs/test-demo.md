# Tester sur un compte démo MT5

Ce guide fait tourner le moteur sur un compte **démo** MT5 : vrais prix, faux argent. Le moteur
**ne filtre pas le type de compte** : il envoie ses ordres sur le compte connecté dans MT5, démo ou réel.
Vérifier ce compte avant de lancer. La première ligne affichée indique `Compte DÉMO` ou `Compte RÉEL`.

> **État de la validation :** la lecture du marché a fonctionné sur un compte démo. L'**envoi d'ordres
> n'a pas encore été essayé** sur un vrai terminal MT5 : il n'est testé qu'avec un broker simulé et un
> faux module MT5. Faire d'abord le [test unique](#test-unique-valider-lenvoi-dordres).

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
5. Lancer : `python -m winner_trading live --broker mt5 --symbol XAUUSD` (risque : celui du tableau de bord, sinon 1 %)
6. Suivre le moteur : [tableau de bord](tableau-de-bord.md), dans une deuxième fenêtre PowerShell.
7. Arrêt d'urgence : bouton « Tout fermer » du tableau de bord, ou fichier nommé `KILL` dans le dossier de
   lancement. Le moteur ferme tout en quelques secondes et s'arrête. Ctrl+C arrête le moteur mais laisse les stops en place chez le courtier.

## Test unique : valider l'envoi d'ordres

À faire une fois, avant de laisser tourner le moteur. La commande achète 0,01 lot avec un stop-loss
1 % sous le prix, remonte le stop, ferme la position, puis quitte. Elle affiche chaque réponse du courtier.

Avant de lancer :

- faire les étapes 1 à 4 ci-dessus et activer le bouton « Algo Trading » de MT5 ;
- choisir un moment où le marché est ouvert (pas le week-end ni un jour férié) ;
- n'avoir aucune position ouverte sur ce symbole, ni de fichier `KILL` dans le dossier.

Dans PowerShell, depuis le dossier du projet :

```powershell
python -m winner_trading live --broker mt5 --symbol XAUUSD --test-unique
```

Si le courtier utilise un autre nom, remplacer `XAUUSD` (par exemple `GOLD`).

La dernière ligne donne le résultat :

| Message | Que faire |
|---|---|
| `TEST RÉUSSI` | Rien : les trois étapes sont confirmées et la position est fermée. |
| `TEST REFUSÉ` | Aucun ordre n'est parti. Corriger la cause affichée et relancer. |
| `TEST ÉCHOUÉ` … plus de position ouverte | Noter le code affiché. Rien à fermer. |
| `TEST ÉCHOUÉ` … `ENCORE OUVERTE` | Fermer la position à la main dans MT5. Le message dit si son stop est en place. |
| `TEST ÉCHOUÉ` … `ÉTAT INCONNU` | La connexion est perdue : vérifier l'onglet Trading de MT5 et fermer la position. |

Une erreur, Ctrl+C ou un fichier `KILL` pendant le test déclenche la fermeture de la position. Si le
PC ou Python s'arrête brutalement, rien ne la ferme, mais son stop reste chez le courtier.
Si le terminal change de compte pendant que la commande tourne, plus aucun ordre ne part.
Tout est aussi écrit dans `journal/live.jsonl`.

## Rejouer l'historique (sans MT5)

`python -m winner_trading live --broker replay --data XAUUSD_H1.csv`

Même moteur, broker simulé (spread et glissement inclus).

## Critères avant d'aller plus loin (US-8.4)

Au moins 4 semaines de démo, au moins 20 trades, repli maximal respecté, aucun incident non résolu,
et un écart expliqué avec le replay. Ce sont des repères : le propriétaire décide seul du passage en réel.
