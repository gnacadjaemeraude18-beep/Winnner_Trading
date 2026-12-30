# Moteur en direct avec et sans IA : résultat

**Conclusion : le modèle d'amplitude n'améliore pas le moteur.** Il reste désactivé par défaut, et sans effet sur
les ordres même quand il est chargé (sauf `--ai-apply`).

| Années de test 2006-2026 | Rendement cumulé | Repli maximal | Sharpe | Trades |
|---|---|---|---|---|
| Règle seule | +166,4 % | 24,0 % | 0,60 | 2 313 |
| Règle + IA réglée | +116,7 % | 28,0 % | 0,51 | 2 231 |
| Règle + IA fixe (non réglée) | +79,1 % | 20,3 % | 0,49 | 2 206 |

Écart de Sharpe de l'IA réglée face à la règle : intervalle à 95 % [-0,21 ; +0,02]. Le critère, fixé avant de voir
les résultats, demandait un intervalle au-dessus de 0 et un repli pas pire : aucun des deux n'est rempli.
L'IA fixe réduit le repli, mais surtout parce qu'elle prend moins de risque : son Sharpe est plus bas.

## Méthode

- Données : XAUUSD H1, 143 409 bougies du 5 mai 2003 au 29 décembre 2026, UTC, prix bid Dukascopy (décembre 2026 : autre
  source, corrigée). Le volume n'y est pas renseigné : le modèle ne s'en sert pas ici.
- Pour chaque année de test, le modèle apprend sur les années antérieures à la précédente, la politique est choisie sur
  l'année précédente, puis l'année de test est rejouée avec ce choix figé.
- Frais : spread 0,30 et glissement 0,05 USD par once. Risque de 1 %, 10 000 USD au départ de chaque année.
- « Neutre » : le réglage n'a trouvé aucune politique nettement meilleure que la règle seule.

## Limites

- Les frais de nuit (swap) ne sont pas comptés : les rendements des trois lignes sont trop optimistes.
- Le moteur est réarmé chaque année ; en réel, l'arrêt de novembre 2018 aurait exigé une reprise manuelle.
- Un modèle appris sur ce fichier (heures UTC) ne doit pas servir tel quel en direct : MT5 donne l'heure du serveur.

## Sortie complète

`python -m winner_trading compare-ai --data XAUUSD_H1.csv --jobs 4`

```
143409 bougies, 2003-05-05 -> 2026-12-29 | frais : CostModel(spread=0.3, commission_per_lot=0.0, slippage=0.05)
2006 | politique choisie sur 2005 : neutre (aucun effet)
   règle      rendement  +24.2% | repli  3.3% | Sharpe +2.57 | trades 63
   IA réglée  rendement  +24.2% | repli  3.3% | Sharpe +2.57 | trades 63
   IA fixe    rendement  +17.5% | repli  2.8% | Sharpe +2.65 | trades 61
2007 | politique choisie sur 2006 : (0.6, None)
   règle      rendement  +11.5% | repli  6.5% | Sharpe +1.19 | trades 111
   IA réglée  rendement   +7.2% | repli  5.0% | Sharpe +1.14 | trades 111
   IA fixe    rendement   +6.1% | repli  5.0% | Sharpe +0.98 | trades 102
2008 | politique choisie sur 2007 : (None, 0.8)
   règle      rendement  +11.0% | repli  6.6% | Sharpe +1.01 | trades 113
   IA réglée  rendement   +8.2% | repli  7.2% | Sharpe +0.81 | trades 98
   IA fixe    rendement   +6.5% | repli  6.3% | Sharpe +0.83 | trades 103
2009 | politique choisie sur 2008 : neutre (aucun effet)
   règle      rendement   +3.4% | repli  7.8% | Sharpe +0.39 | trades 111
   IA réglée  rendement   +3.4% | repli  7.8% | Sharpe +0.39 | trades 111
   IA fixe    rendement   +2.4% | repli  4.0% | Sharpe +0.40 | trades 104
2010 | politique choisie sur 2009 : (None, 0.8)
   règle      rendement   +8.0% | repli  6.7% | Sharpe +0.86 | trades 106
   IA réglée  rendement  +12.0% | repli  5.2% | Sharpe +1.29 | trades 90
   IA fixe    rendement   +6.6% | repli  4.0% | Sharpe +1.08 | trades 94
2011 | politique choisie sur 2010 : (0.8, 0.95)
   règle      rendement   +9.3% | repli  5.8% | Sharpe +1.04 | trades 110
   IA réglée  rendement   +0.5% | repli  5.2% | Sharpe +0.11 | trades 107
   IA fixe    rendement   +2.2% | repli  5.6% | Sharpe +0.40 | trades 104
2012 | politique choisie sur 2011 : (None, 0.9)
   règle      rendement   -3.2% | repli 11.4% | Sharpe -0.36 | trades 126
   IA réglée  rendement   -1.7% | repli 11.0% | Sharpe -0.18 | trades 119
   IA fixe    rendement   -3.5% | repli  8.0% | Sharpe -0.61 | trades 119
2013 | politique choisie sur 2012 : (None, 0.9)
   règle      rendement   -3.9% | repli  8.5% | Sharpe -0.51 | trades 99
   IA réglée  rendement   -6.3% | repli  9.2% | Sharpe -0.92 | trades 94
   IA fixe    rendement   -4.7% | repli  6.4% | Sharpe -0.96 | trades 94
2014 | politique choisie sur 2013 : neutre (aucun effet)
   règle      rendement   -5.4% | repli  8.9% | Sharpe -0.72 | trades 115
   IA réglée  rendement   -5.4% | repli  8.9% | Sharpe -0.72 | trades 115
   IA fixe    rendement   +0.4% | repli  4.9% | Sharpe +0.10 | trades 108
2015 | politique choisie sur 2014 : (0.6, 0.9)
   règle      rendement   -5.7% | repli 13.1% | Sharpe -0.70 | trades 107
   IA réglée  rendement   -8.1% | repli 10.5% | Sharpe -1.72 | trades 101
   IA fixe    rendement   -8.1% | repli 10.5% | Sharpe -1.72 | trades 101
2016 | politique choisie sur 2015 : neutre (aucun effet)
   règle      rendement   +5.0% | repli  7.7% | Sharpe +0.61 | trades 99
   IA réglée  rendement   +5.0% | repli  7.7% | Sharpe +0.61 | trades 99
   IA fixe    rendement   +4.0% | repli  5.1% | Sharpe +0.67 | trades 94
2017 | politique choisie sur 2016 : (None, 0.8)
   règle      rendement  +11.1% | repli  5.2% | Sharpe +1.49 | trades 96
   IA réglée  rendement   +9.4% | repli  3.9% | Sharpe +1.30 | trades 90
   IA fixe    rendement   +7.9% | repli  3.6% | Sharpe +1.28 | trades 91
2018 | politique choisie sur 2017 : neutre (aucun effet)
   règle      rendement  -12.5% | repli 15.1% | Sharpe -2.21 | trades 128 | ARRÊT 2018-11-29 (drawdown 15.1% >= 15.0%)
   IA réglée  rendement  -12.5% | repli 15.1% | Sharpe -2.21 | trades 128 | ARRÊT 2018-11-29 (drawdown 15.1% >= 15.0%)
   IA fixe    rendement   -6.5% | repli 11.7% | Sharpe -1.58 | trades 127
2019 | politique choisie sur 2018 : (0.8, None)
   règle      rendement   +2.8% | repli  9.5% | Sharpe +0.40 | trades 129
   IA réglée  rendement   -2.5% | repli  9.2% | Sharpe -0.37 | trades 129
   IA fixe    rendement   -0.7% | repli  7.2% | Sharpe -0.10 | trades 125
2020 | politique choisie sur 2019 : neutre (aucun effet)
   règle      rendement   +4.3% | repli  9.7% | Sharpe +0.52 | trades 130
   IA réglée  rendement   +4.3% | repli  9.7% | Sharpe +0.52 | trades 130
   IA fixe    rendement   -1.2% | repli  9.5% | Sharpe -0.15 | trades 130
2021 | politique choisie sur 2020 : neutre (aucun effet)
   règle      rendement   +0.0% | repli  6.6% | Sharpe +0.04 | trades 117
   IA réglée  rendement   +0.0% | repli  6.6% | Sharpe +0.04 | trades 117
   IA fixe    rendement   -1.7% | repli  5.0% | Sharpe -0.27 | trades 115
2022 | politique choisie sur 2021 : neutre (aucun effet)
   règle      rendement   +3.3% | repli  6.5% | Sharpe +0.46 | trades 110
   IA réglée  rendement   +3.3% | repli  6.5% | Sharpe +0.46 | trades 110
   IA fixe    rendement   +1.1% | repli  5.4% | Sharpe +0.23 | trades 107
2023 | politique choisie sur 2022 : neutre (aucun effet)
   règle      rendement   +6.0% | repli 10.8% | Sharpe +0.73 | trades 111
   IA réglée  rendement   +6.0% | repli 10.8% | Sharpe +0.73 | trades 111
   IA fixe    rendement   +4.9% | repli  6.5% | Sharpe +0.83 | trades 104
2024 | politique choisie sur 2023 : (None, 0.8)
   règle      rendement  +13.5% | repli  5.6% | Sharpe +1.60 | trades 127
   IA réglée  rendement  +14.2% | repli  4.8% | Sharpe +1.75 | trades 111
   IA fixe    rendement   +4.5% | repli  3.7% | Sharpe +0.84 | trades 121
2025 | politique choisie sur 2024 : (None, 0.8)
   règle      rendement  +21.4% | repli  8.2% | Sharpe +2.38 | trades 116
   IA réglée  rendement  +21.3% | repli  8.3% | Sharpe +2.40 | trades 109
   IA fixe    rendement  +21.8% | repli  6.1% | Sharpe +2.85 | trades 114
2026 | politique choisie sur 2025 : (0.6, 0.9)
   règle      rendement   +3.8% | repli  5.9% | Sharpe +0.59 | trades 89
   IA réglée  rendement   +4.3% | repli  5.5% | Sharpe +0.67 | trades 88
   IA fixe    rendement   +4.3% | repli  5.5% | Sharpe +0.67 | trades 88
Ensemble des années de test
   règle      rendement +166.4% | repli 24.0% | Sharpe +0.60 | trades 2313
   IA réglée  rendement +116.7% | repli 28.0% | Sharpe +0.51 | trades 2231 | écart de Sharpe, 95 % : [-0.21 ; +0.02]
   IA fixe    rendement  +79.1% | repli 20.3% | Sharpe +0.49 | trades 2206 | écart de Sharpe, 95 % : [-0.28 ; +0.07]
Verdict : gain non démontré, laisser l'IA désactivée.
```
