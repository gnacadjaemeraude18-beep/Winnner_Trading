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
5. Lancer : `python -m winner_trading live --broker mt5 --symbol XAUUSD --risk 0.01`
6. Arrêt d'urgence : créer un fichier nommé `KILL` dans le dossier de lancement. Le moteur ferme
   tout et s'arrête. Ctrl+C arrête le moteur mais laisse les stops en place chez le courtier.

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

## Choisir la stratégie

`--strategie tendance` (défaut) est la règle décrite plus haut. `--strategie cassure` achète quand une bougie
H1 clôture au-dessus d'un niveau où le prix a buté au moins deux fois, prix au-dessus de ses moyennes de
50 et 75 bougies. Stop fixe sur la moyenne de 50, objectif à 3 fois le risque, les deux posés chez le courtier.

```powershell
python -m winner_trading live --broker mt5 --symbol XAUUSD --risk 0.01 --strategie cassure
```

Mesuré sur l'or H1, mai 2003 à décembre 2026, avec ce moteur (spread et glissement compris, **swap non
compris**, 100 000 de départ, 1 % de risque au plus, arrêts sur perte désactivés) :

| | Trades | Réussite | Moyenne par trade | Pire repli | Pertes de suite |
|---|---|---|---|---|---|
| cassure | 826 | 31 % | +0,17 R | 23,8 % | 27 |
| tendance | 2 580 | 22 % | +0,06 R | 25,8 % | 30 |

**Ce n'est pas une preuve.** Plusieurs dizaines de règles ont été essayées, et la cassure ne passe pas le
seuil fixé d'avance. Avec les arrêts sur perte normaux, ce même replay s'arrête dès 2004 : repli de 15 %.
En démo, le moteur cesse aussi d'ouvrir des positions à 15 % de repli, jusqu'au redémarrage.

Une seule position à la fois. Après un changement de stratégie, une position de cassure garde son stop et
son objectif. Les autres positions suivent la règle « tendance ».

## Bilan : apprendre des pertes

Chaque trade laisse deux lignes dans le journal, `trade_ouvert` et `trade_ferme`, y compris quand c'est le
courtier qui ferme (stop ou objectif). Elles gardent le contexte de l'entrée, l'écart avec le prix du signal,
la cause de sortie, le résultat et le meilleur moment du trade, en R (1 R = la somme risquée au départ).

```powershell
python -m winner_trading bilan
```

Pour comparer la démo à l'historique, créer une fois la référence, puis la donner au bilan :

```powershell
python -m winner_trading live --broker replay --data XAUUSD_H1.csv --strategie cassure --equity 100000 --sans-arret-pertes --journal journal/reference-cassure.jsonl
python -m winner_trading bilan --reference journal/reference-cassure.jsonl
```

Le bilan ne change aucun réglage et ne donne pas de verdict avant 100 trades. Les trades ouverts avant
cette version n'y figurent pas.

## Winrate pondéré et entraînement

Winrate pondéré = gains / (gains + pertes) : chaque trade compte pour ce qu'il a rapporté ou coûté. Au-dessus
de 50 %, on gagne de l'argent. La **note prudente** retire une marge d'erreur, grande avec peu de trades. Le
bilan affiche les deux.

```powershell
python -m winner_trading entrainer --data XAUUSD_H1.csv
```

La commande essaie 216 réglages de la cassure. Pour chaque année, elle choisit le meilleur sur les années
d'avant, puis joue l'année avec. Elle ne retient l'entraînement que s'il fait nettement mieux que la règle
d'origine sur ces années jamais vues. Elle ne change aucun réglage du moteur.

Or H1, 2009 à 2026, spread, glissement et frais de nuit estimés compris :

| | Trades | Winrate simple | Winrate pondéré | Note prudente | Total |
|---|---|---|---|---|---|
| règle d'origine | 606 | 30,2 % | 53,3 % | 50,4 % | +62,0 R |
| réglages entraînés | 233 | 24,9 % | 56,5 % | 51,6 % | +56,9 R |

Écart : +3,2 points, mais entre -2,6 et +8,4 avec 9 chances sur 10. **Non retenu.** Choisi et noté sur les mêmes
années, le meilleur réglage afficherait 62,9 % : ce chiffre est trompeur, il ne tient pas à l'aveugle.
La règle d'origine a été retenue en regardant toute la période : même son 53,3 % est sans doute optimiste.

## Évolution : des candidates jouent en parallèle

Quatre autres versions sont figées au 2 janvier 2027 et notées sur les seuls trades signalés depuis, à côté de
la cassure en place. Elles ne passent **aucun ordre**. À lancer quand on veut, MT5 ouvert :

```powershell
python -m winner_trading evolution --broker mt5
```

La commande relit les bougies depuis la date de départ : un PC éteint ne fait rien perdre. Elle propose une
candidate seulement avec 100 trades nouveaux, une note prudente au-dessus de 50 %, un total au moins égal à
celui de la règle en place, et un écart net (preuve plus forte exigée car quatre candidates sont essayées).
Elle ne change rien : le propriétaire décide.

Ordre de grandeur par an, d'après l'historique : tendance 110 trades, cassures 30 à 40, cassure entraînée 13.
Attendre donc au moins un an pour la tendance et environ trois ans pour les cassures. Rejouée sur 2004-2026 par
fenêtres de 3 et 6 ans (39, qui se chevauchent), la procédure aurait proposé un changement une seule fois.

## Informations extérieures essayées

Dollar, taux, VIX, argent, vote des quatre et modèle appris, pour trier les trades de la cassure sur 2003-2026.
Critère fixé d'avance, **aucun retenu**. Le moins mauvais, le vote, fait passer le winrate pondéré de 53,8 à
57,0 %, mais l'écart peut être du hasard (-3,6 à +9,7 points) et le total baisse de 99 à 61 R.

## Rejouer l'historique (sans MT5)

`python -m winner_trading live --broker replay --data XAUUSD_H1.csv`

Même moteur, broker simulé (spread et glissement inclus).

## Critères avant d'aller plus loin (US-8.4)

Au moins 4 semaines de démo, au moins 20 trades, repli maximal respecté, aucun incident non résolu,
et un écart expliqué avec le replay. Ce sont des repères : le propriétaire décide seul du passage en réel.
