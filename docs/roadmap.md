# Feuille de route

- [x] Squelette du projet, configuration, tests
- [x] Fondations : CI, configurations par environnement, logs structurés, secrets, Docker
- [x] Stratégie à règles : croisement de moyennes mobiles
- [x] Broker simulé et moteur de backtest
- [ ] Chargement de données historiques réelles (MT5 / fichiers)
- [ ] Adapter le moteur à XAUUSD : lots, spread et commission, ventes à découvert
- [ ] Frais, glissement (slippage) et stop-loss dans le backtest
- [ ] Validation walk-forward et séparation entraînement/test
- [ ] MT5 Bridge sur VPS Windows (prix, ordres, logs) et plateforme bot + IA 24h/24
- [ ] PostgreSQL, Redis et dashboard lecture seule (Start/Stop, % de risque borné)
- [ ] Hébergement cloud / VPS : conteneurs, déploiement automatisé, environnements étanches, sauvegardes
- [ ] Paper trading en continu avec journal des ordres
- [ ] Exécution réelle via le Bridge MT5 : droits limités, limites de perte journalière
- [ ] Passage au réel avec petit capital et coupe-circuit (kill switch)
- [ ] Agent IA (LLM) : avis structuré, évalué hors échantillon
- [ ] Règles de sortie : priorité, sorties IA avec seuil, anti-bascule, week-end et gaps
- [ ] Décideur hybride : bot et IA cohabitent selon des règles claires, comparé en backtest
