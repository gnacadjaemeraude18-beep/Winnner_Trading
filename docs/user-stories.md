# User stories : IA de trading complète (LLM)

Backlog pour passer du squelette actuel à un système de trading assisté par LLM, jusqu'au réel.

**Principe directeur :** le système est **hybride** (bot à règles + IA). Le LLM est un **analyste** qui produit un avis structuré. Il ne passe **jamais** d'ordre lui-même. Toute décision traverse un moteur de risque déterministe, indépendant du LLM, qui peut la refuser.

**Priorités (MoSCoW) :** M = indispensable · S = important · C = souhaitable
**Phases :** P0 fondations · P1 backtest · P2 paper trading · P3 réel limité · P4 amélioration continue

**Issues GitHub :** générées depuis ce fichier par le workflow « Créer les issues » (onglet Actions). Ce document reste la source ; en cas de changement de format des titres, adapter `scripts/create_issues.py`.

Format : *En tant que [rôle], je veux [action] afin de [bénéfice].* Les critères d'acceptation (CA) définissent « terminé ».

---

## Epic 0 : Fondations

**US-0.1 · Intégration continue** (M · P0, fait)
En tant que développeur, je veux que les tests et le linter tournent à chaque push afin de ne jamais casser `main`.
CA : workflow GitHub Actions avec `pytest` + `ruff` ; échec bloquant ; badge dans le README.

**US-0.2 · Gestion des secrets** (M · P0, fait)
En tant que propriétaire, je veux que les secrets (clé LLM, données, secret du Bridge, base de données) soient hors du code ; les identifiants du compte broker restent dans MT5 afin d'éviter toute fuite.
CA : lecture depuis variables d'environnement / gestionnaire de secrets ; `.env` ignoré ; scan de secrets en CI ; aucune clé dans l'historique git.

**US-0.3 · Configuration par environnement** (M · P0, fait)
En tant que développeur, je veux des configs séparées `backtest`, `paper`, `live` afin d'éviter d'envoyer un ordre réel par erreur.
CA : le mode `live` exige un drapeau explicite et une confirmation ; valeur par défaut = `paper`.

**US-0.4 · Journalisation structurée** (M · P0, fait)
En tant qu'exploitant, je veux des logs JSON horodatés (décision, prix, ordre, erreur) afin de pouvoir tout reconstituer.
CA : un identifiant de décision relie signal, validation du risque, ordre et exécution.

**US-0.5 · Environnement reproductible** (S · P0, fait)
En tant que développeur, je veux un `Dockerfile` et des dépendances verrouillées afin que le projet tourne à l'identique partout (y compris dans le cloud).
CA : `docker build && docker run` lance les tests.

---

## Epic 1 : Données de marché

**US-1.1 · Historique OHLCV** (M · P1, chargeur CSV fait)
En tant que quant, je veux télécharger des bougies historiques du broker (via MT5) afin de backtester sur des données réelles.
CA : source MT5 (via le Bridge) ou fichiers exportés ; paramètres symbole (ex. XAUUSD) / timeframe / période ; pagination et reprise sur erreur ; stockage hors dépôt.

**US-1.2 · Qualité des données** (M · P1, fait)
En tant que quant, je veux détecter trous, doublons et valeurs aberrantes afin de ne pas entraîner ni tester sur des données fausses.
CA : rapport de qualité ; comblement ou rejet documenté ; tests sur jeux défectueux.

**US-1.3 · Flux temps réel** (M · P2)
En tant que bot, je veux recevoir les prix en continu afin de réagir à la clôture de chaque bougie.
CA : flux fourni par le Bridge MT5 (US-13.1) ; alerte si aucune donnée depuis N secondes.

**US-1.4 · Horodatage sans fuite du futur** (M · P1, fait)
En tant que quant, je veux que chaque donnée porte son heure de **disponibilité** afin que le backtest n'utilise jamais une information pas encore publiée.
CA : test automatique qui échoue si une donnée postérieure à l'instant simulé est lue.

---

## Epic 2 : Données alternatives (matière première du LLM)

**US-2.1 · Collecte d'actualités** (M · P1)
En tant qu'analyste LLM, je veux un flux d'actualités horodatées afin d'évaluer l'impact des événements.
CA : sources configurables (RSS / API) ; déduplication ; heure de publication conservée ; historique archivé pour le backtest.

**US-2.2 · Sentiment réseaux sociaux** (C · P4)
En tant qu'analyste LLM, je veux un échantillon de publications (X, Reddit) afin de mesurer le sentiment.
CA : respect des conditions d'utilisation des API ; filtrage spam et bots.

**US-2.3 · Calendrier macroéconomique** (S · P1)
En tant que bot, je veux connaître les événements à venir (taux, inflation, emploi) afin de réduire le risque autour de leur publication.
CA : liste d'événements avec niveau d'importance ; règle « ne pas ouvrir de position X minutes avant ».

**US-2.4 · Données de contexte de l'or** (C · P4)
En tant que quant, je veux les rendements réels américains, le dollar index (DXY) et le positionnement COT afin d'enrichir le contexte.
CA : champs ajoutés au contexte fourni au LLM, avec tests de non-fuite.

**US-2.5 · Archivage versionné des données** (S · P1)
En tant que quant, je veux des jeux de données figés et versionnés afin de reproduire un backtest à l'identique.
CA : identifiant de version stocké avec chaque résultat.

---

## Epic 3 : Indicateurs et signaux à règles

**US-3.1 · Bibliothèque d'indicateurs** (M · P1, fait)
En tant que quant, je veux SMA, EMA, RSI, ATR, bandes de Bollinger afin de construire des stratégies et du contexte.
CA : fonctions pures et testées ; pas de fuite du futur.

**US-3.2 · Plusieurs stratégies à règles** (S · P1, fait)
En tant que quant, je veux au moins trois stratégies (tendance, retour à la moyenne, cassure) afin de servir de référence.
CA : même interface `Strategy` que `SmaCross` ; chacune testée.

**US-3.3 · Détection de régime de marché** (S · P1)
En tant que bot, je veux identifier tendance / range / forte volatilité afin d'adapter ou suspendre les stratégies.
CA : régime exposé au LLM et au moteur de risque.

---

## Epic 4 : Couche LLM (l'analyste)

**US-4.1 · Interface fournisseur LLM** (M · P1, fait)
En tant que développeur, je veux une abstraction autour du fournisseur LLM afin de changer de modèle sans réécrire le code.
CA : paramètres modèle, température, délai maximal ; mode « simulé » pour les tests ; clé via secrets.

**US-4.2 · Construction du contexte** (M · P1, base faite, régime et vraies actualités à venir)
En tant qu'analyste LLM, je veux recevoir un contexte compact et daté (prix récents, indicateurs, régime, actualités, position ouverte) afin de raisonner sans halluciner.
CA : le contexte contient uniquement des données disponibles à l'instant T ; taille bornée ; format stable.

**US-4.3 · Sortie structurée obligatoire** (M · P1, fait)
En tant que système, je veux que le LLM réponde en JSON validé par un schéma afin de rejeter toute sortie ambiguë.
CA : champs `direction` (long / short / neutre), `confiance` (0 à 1), `horizon`, `raisonnement_court`, `facteurs_cles`, `risques` ; sortie invalide → signal neutre + log.

**US-4.4 · Prompts versionnés** (M · P1, fait)
En tant que développeur, je veux des prompts versionnés dans le dépôt afin de relier chaque décision à la version qui l'a produite.
CA : version du prompt enregistrée avec chaque signal ; changement de prompt = nouvelle évaluation obligatoire.

**US-4.5 · Robustesse aux pannes** (M · P2, avis neutre en cas de panne fait)
En tant qu'exploitant, je veux délais d'attente, relances et repli afin qu'une panne du LLM ne bloque ni ne dérègle le bot.
CA : en cas d'échec → pas de nouvelle position (jamais de décision par défaut risquée) ; positions ouvertes : garde-fou de l'US-5.5.

**US-4.6 · Maîtrise des coûts et de la latence** (S · P2, budget, réserve et cache faits)
En tant que propriétaire, je veux un budget quotidien d'appels et un cache afin de contrôler la dépense.
CA : plafond configurable ; compteur de tokens et de coût ; appel uniquement à la clôture de bougie ou sur événement ; budget **réservé en priorité** à la surveillance des positions ouvertes (US-4.9).

**US-4.7 · Défense contre l'injection de prompt** (M · P2, fait)
En tant que propriétaire, je veux que le texte externe (actualités, réseaux) soit traité comme de la donnée afin qu'un article piégé ne puisse pas dicter un ordre.
CA : contenu externe isolé et balisé ; le LLM n'a accès à aucun outil d'exécution ; tests avec textes malveillants.

**US-4.8 · Explicabilité** (S · P2)
En tant qu'utilisateur, je veux lire pourquoi une décision a été prise afin de la contester ou l'améliorer.
CA : raisonnement et facteurs stockés avec chaque signal et visibles dans le tableau de bord.

**US-4.9 · Surveillance continue des positions ouvertes** (M · P2, fait en backtest, rejeu sur données réelles à venir)
En tant que propriétaire, je veux que l'IA analyse chaque position ouverte en continu, tant qu'elle existe, afin qu'aucun trade ne reste sans surveillance.
CA : réexamen à chaque nouvelle bougie, à chaque événement (actualité, volatilité anormale, publication macro) et au moins toutes les N minutes ; chaque examen produit un avis daté (garder, resserrer le stop, réduire, clôturer) enregistré avec la position ; l'IA ne peut jamais élargir un stop ni exécuter ; le backtest rejoue ces examens à chaque bougie (cache, US-7.5) ; dernier examen visible dans le dashboard ; les sorties qui en découlent suivent l'Epic 14.

---

## Epic 5 : Décision hybride (bot à règles + IA)

**US-5.1 · Agrégation des signaux** (M · P1, moteur et comparaison faits, mesure sur données réelles à venir)
En tant que bot, je veux combiner signaux à règles et avis du LLM afin de décider plus finement qu'avec l'un seul.
CA : règle explicite et configurable (ex. le LLM ne peut que confirmer, réduire ou bloquer un signal à règles) ; comparée en backtest à chaque composant seul.

**US-5.2 · Seuil de confiance** (M · P1, seuil configurable fait, optimisation hors échantillon à venir)
En tant que bot, je veux n'agir que si la confiance dépasse un seuil afin d'éviter le bruit.
CA : seuil optimisé hors échantillon, pas sur les données de test.

**US-5.4 · Règles de cohabitation bot + IA** (M · P1, table de décision faite)
En tant que propriétaire, je veux que le bot et l'IA tournent ensemble en permanence, avec des règles claires de qui l'emporte, afin de profiter des deux sans qu'aucun ne décide seul.
CA : table de décision implémentée (accord = taille normale, doute = taille réduite, désaccord = pas de trade, événement majeur = pause) ; seuils configurés côté serveur, jamais depuis le dashboard ; l'IA ne peut jamais exécuter ni élargir un stop ; chaque décision journalise l'avis du bot, celui de l'IA et le résultat.

**US-5.5 · Garde-fou : jamais de trade sans surveillance IA** (M · P2, fait, testé par panne simulée)
En tant que propriétaire, je veux qu'une position ne reste jamais sans surveillance de l'IA afin de limiter le risque si l'IA tombe en panne.
CA : un chien de garde détecte l'absence d'examen au-delà du délai maximal (configurable) ; alerte immédiate et aucune nouvelle entrée ; le bot passe en gestion prudente (stop resserré, réduction partielle) ; si l'IA ne revient pas avant la limite finale, la politique de repli s'applique (par défaut : clôture) ; reprise automatique après un examen IA valide ; testé en simulant une panne du LLM.

**US-5.3 · Arbitrage multi-actifs** (C · P4)
En tant que bot, je veux gérer plusieurs instruments avec un capital partagé afin de diversifier.
CA : limites d'exposition globales et par actif.

---

## Epic 6 : Gestion du risque (indépendante du LLM)

**US-6.1 · Taille de position** (M · P0, fait)
En tant que bot, je veux dimensionner chaque position selon le risque par trade.
CA : `risk.position_size` testé (déjà en place).

**US-6.2 · Stop-loss obligatoire** (M · P1, moteur fait)
En tant que propriétaire, je veux qu'aucune position n'existe sans stop afin de plafonner la perte.
CA : ordre refusé si le stop est absent ; stop placé côté broker en réel.

**US-6.3 · Limites de perte** (M · P1, moteur fait)
En tant que propriétaire, je veux des limites de perte journalière, hebdomadaire et de drawdown maximal afin de stopper le bot en cas de dérive.
CA : dépassement → arrêt des nouvelles positions ; reprise uniquement manuelle.

**US-6.4 · Limites d'exposition** (M · P1, moteur fait)
En tant que propriétaire, je veux un plafond d'exposition totale, de levier et de taille d'ordre afin d'éviter l'erreur fatale.
CA : levier par défaut = 1 ; plafonds vérifiés avant chaque ordre.

**US-6.5 · Coupe-circuit (kill switch)** (M · P2)
En tant que propriétaire, je veux un arrêt d'urgence qui annule les ordres et ferme les positions afin de reprendre la main en une action.
CA : déclenchable à la main (commande, bouton) et automatiquement (anomalie de prix, perte de données, erreurs répétées) ; testé régulièrement.

**US-6.6 · Garde-fou de prix aberrant** (S · P2)
En tant que bot, je veux refuser un ordre dont le prix s'écarte fortement du marché afin d'éviter les erreurs de données.
CA : écart maximal configurable ; alerte.

---

## Epic 7 : Backtest et évaluation

**US-7.1 · Réalisme des coûts** (M · P1, fait)
En tant que quant, je veux frais, spread et glissement dans le backtest afin de ne pas surestimer les gains.
CA : paramètres par broker et par instrument (spread, commission, glissement) ; résultats « bruts » et « nets » affichés.

**US-7.2 · Validation walk-forward** (M · P1, fait)
En tant que quant, je veux entraîner / régler sur une période et tester sur la suivante afin de détecter le surapprentissage.
CA : fenêtres glissantes ; jeu de test final jamais utilisé pour régler.

**US-7.3 · Métriques complètes** (M · P1, fait)
En tant que quant, je veux rendement, Sharpe, Sortino, drawdown max, taux de réussite, profit factor et nombre de trades afin de juger sérieusement.
CA : rapport exportable ; intervalle de confiance ou test de robustesse.

**US-7.4 · Fuite d'information propre au LLM** (M · P1)
En tant que quant, je veux m'assurer que le LLM ne « connaît » pas déjà l'issue des périodes testées afin que le backtest ne soit pas truqué.
CA : évaluation sur des périodes **postérieures** à la date de connaissance du modèle ; ou données anonymisées ; comparaison avant / après cette date ; limite documentée.

**US-7.5 · Rejouer le LLM de façon déterministe** (S · P1, fait)
En tant que quant, je veux enregistrer les réponses du LLM afin de rejouer un backtest sans réappeler (ni repayer) le modèle.
CA : cache clé = (modèle, version du prompt, contexte) ; mode « replay ».

**US-7.6 · Valeur ajoutée du LLM** (M · P1, tableau comparatif fait, décision sur données réelles à venir)
En tant que propriétaire, je veux comparer, comme points de référence : bot seul, IA seule, bot + IA, et simple « acheter et garder » afin de prouver que le LLM apporte quelque chose.
CA : tableau comparatif net de frais ; décision « on garde le LLM » fondée sur ces chiffres.

**US-7.7 · Évaluation de la qualité des avis** (S · P1)
En tant que quant, je veux mesurer la justesse directionnelle et la calibration de la confiance afin de savoir si « 70 % » veut dire 70 %.
CA : courbe de calibration ; score de Brier.

**US-7.8 · Tests de résistance** (S · P1)
En tant que propriétaire, je veux rejouer des crises (krach, flash crash, forte volatilité) afin de vérifier les limites de risque.
CA : scénarios documentés ; drawdown maximal acceptable défini à l'avance.

---

## Epic 8 : Paper trading

**US-8.1 · Paper trading en continu** (M · P2)
En tant que propriétaire, je veux que le bot tourne en simulation sur données réelles afin de valider le comportement en conditions vivantes.
CA : mêmes composants qu'en réel, seul le broker diffère ; tourne en continu dans le cloud.

**US-8.2 · Journal des ordres** (M · P2)
En tant que propriétaire, je veux un journal complet (signal, raisonnement, ordre, résultat) afin d'auditer chaque trade.
CA : stockage persistant interrogeable.

**US-8.3 · Comparaison backtest / paper** (S · P2)
En tant que quant, je veux comparer les résultats simulés et le backtest afin de détecter les écarts (glissement, latence).
CA : écart expliqué avant toute mise en réel.

**US-8.4 · Critères de sortie du paper** (M · P2)
En tant que propriétaire, je veux des critères chiffrés fixés à l'avance afin de ne pas passer au réel sur une impression.
CA : durée minimale (ex. 4 à 8 semaines), nombre minimal de trades, drawdown max respecté, aucun incident non résolu.

---

## Epic 9 : Exécution réelle

**US-9.1 · Broker réel** (M · P3)
En tant que bot, je veux passer des ordres sur le compte broker, via le MT5 Bridge, afin de trader pour de vrai.
CA : même interface que `PaperBroker` ; ordres limite par défaut ; gestion des rejets et des exécutions partielles.

**US-9.2 · Identifiants broker isolés** (M · P3)
En tant que propriétaire, je veux que les identifiants du compte broker restent dans MT5 sur le VPS, jamais dans la plateforme ni le dashboard, afin de limiter les dégâts en cas de fuite.
CA : mot de passe investisseur (lecture seule) pour tout outil qui n'a pas à trader ; accès au VPS restreint par IP et 2FA ; vérifié à la mise en service ; rotation documentée.

**US-9.3 · Réconciliation** (M · P3)
En tant que bot, je veux comparer régulièrement mes positions et soldes internes à ceux du broker afin de détecter toute divergence.
CA : écart → alerte et arrêt des nouvelles positions.

**US-9.4 · Idempotence des ordres** (M · P3)
En tant que bot, je veux qu'un ordre ne soit jamais envoyé deux fois après une erreur réseau.
CA : identifiant client unique par ordre ; test de reprise.

**US-9.5 · Mise en réel progressive** (M · P3)
En tant que propriétaire, je veux démarrer avec un très petit capital puis l'augmenter par paliers afin de limiter le coût des surprises.
CA : paliers et conditions de passage écrits à l'avance ; capital initial défini comme une somme dont la perte est acceptable.

---

## Epic 10 : Surveillance et alertes

**US-10.1 · Canaux d'alerte externes** (M · P2)
En tant que propriétaire, je veux être prévenu (Telegram, e-mail, SMS) en cas d'ordre, d'erreur, de limite atteinte ou de flux figé, en complément de l'affichage dans le dashboard (US-13.11).
CA : niveaux d'alerte ; accusé de réception pour les alertes critiques.

**US-10.2 · Contenu du dashboard** (S · P2)
En tant que propriétaire, je veux, en plus du contenu de base (US-13.8), voir les décisions du LLM avec leur raisonnement et les coûts d'API afin de suivre le système d'un coup d'œil.
CA : accessible en ligne, authentification forte ; lecture seule (US-13.8).

**US-10.3 · Supervision de la santé** (M · P2)
En tant qu'exploitant, je veux des contrôles de vie (heartbeat) et un redémarrage automatique afin que le bot ne reste jamais muet sans qu'on le sache.
CA : alerte si aucune activité attendue depuis N minutes.

**US-10.4 · Détection de dérive** (S · P4)
En tant que propriétaire, je veux détecter qu'une stratégie ou un prompt se dégrade afin de la suspendre avant de grosses pertes.
CA : comparaison glissante performance réelle vs attendue ; seuil d'alerte.

---

## Epic 11 : Sécurité, conformité, gouvernance

**US-11.1 · Sécurité de l'accès** (M · P3)
En tant que propriétaire, je veux une authentification forte (2FA) sur le compte broker, GitHub et l'hébergement afin de protéger les fonds.

**US-11.2 · Journal d'audit immuable** (S · P3)
En tant que propriétaire, je veux conserver la trace de chaque décision et modification de configuration afin de pouvoir rendre des comptes.

**US-11.3 · Fiscalité et comptabilité** (S · P3)
En tant que propriétaire, je veux exporter l'historique des opérations afin de faire ma déclaration (à vérifier avec un professionnel selon mon pays).
CA : export CSV de tous les trades avec dates, prix, frais.

**US-11.4 · Cadre réglementaire** (S · P3)
En tant que propriétaire, je veux vérifier les règles applicables à mon broker et à mon pays afin de trader en conformité.
CA : note documentée dans `docs/`.

**US-11.5 · Revue humaine des changements** (S · P3)
En tant que propriétaire, je veux que tout changement de stratégie, de prompt ou de limite de risque passe par une revue afin d'éviter une modification risquée en production.

---

## Epic 12 : Amélioration continue (LLMOps)

**US-12.1 · Jeu d'évaluation de référence** (S · P4)
En tant que développeur, je veux un jeu de cas figés pour tester chaque nouvelle version de prompt ou de modèle afin de mesurer les régressions.

**US-12.2 · Test A/B en paper** (C · P4)
En tant que quant, je veux faire tourner deux variantes en parallèle en simulation afin de choisir sur preuves.

**US-12.3 · Revue post-trade par le LLM** (C · P4)
En tant que quant, je veux une analyse automatique des pertes marquantes afin d'identifier des motifs récurrents.
CA : suggestions soumises à validation humaine, jamais appliquées automatiquement.

---

## Epic 13 : MT5 Bridge, plateforme et dashboard

Voir le schéma dans [architecture.md](architecture.md).

**US-13.1 · Bridge : remontée des prix** (M · P2)
En tant que plateforme, je veux recevoir les prix de MT5 en continu afin d'analyser le marché.
CA : ticks et bougies envoyés avec leur heure ; reconnexion automatique ; détection de flux figé.

**US-13.2 · Bridge : exécution des ordres** (M · P3)
En tant que plateforme, je veux envoyer un ordre au Bridge et recevoir sa confirmation afin de savoir s'il est exécuté, partiel ou rejeté.
CA : identifiant unique par ordre (idempotence) ; stop-loss joint à l'ordre ; accusé de réception obligatoire ; refus explicite remonté.

**US-13.3 · Bridge : envoi des logs** (M · P2)
En tant qu'exploitant, je veux que le Bridge envoie ses logs (connexion MT5, ordres, erreurs) afin de tout voir au même endroit.

**US-13.4 · Canal Bridge ↔ plateforme sécurisé** (M · P2)
En tant que propriétaire, je veux un canal chiffré et authentifié afin que personne ne puisse envoyer un faux ordre.
CA : TLS + secret ou clé par appareil ; connexion initiée **depuis** le Bridge (aucun port ouvert côté MT5) ; ordres signés ou numérotés pour empêcher le rejeu.

**US-13.5 · Hébergement de MT5 sur VPS Windows** (M · P2)
En tant que propriétaire, je veux faire tourner MT5 et le Bridge sur un VPS Windows afin que le bot trade 24h/24 sans dépendre de mon PC.
CA : démarrage automatique de MT5 et du Bridge ; supervision ; accès distant protégé.

**US-13.6 · Historique dans PostgreSQL** (M · P2)
En tant que propriétaire, je veux que signaux, décisions, ordres, positions et logs soient sauvegardés afin de ne rien perdre.
CA : schéma versionné (migrations) ; sauvegardes automatiques testées par restauration.

**US-13.7 · État temps réel dans Redis** (S · P2)
En tant que plateforme, je veux un état rapide (dernier prix, position, statut Start/Stop, % de risque) afin de décider sans latence.
CA : l'état fait foi dans PostgreSQL ; Redis se reconstruit après un redémarrage.

**US-13.8 · Dashboard en lecture seule** (M · P2)
En tant que propriétaire, je veux voir solde, ordres et positions, décisions de l'IA, performances, logs et notifications afin de suivre le système.
CA : aucune connexion au broker ; aucune action d'ordre disponible ; heure du dernier examen IA affichée pour chaque position ; authentification forte (2FA).

**US-13.9 · Start / Stop de l'IA** (M · P2)
En tant que propriétaire, je veux démarrer et arrêter l'IA depuis le dashboard afin de garder la main.
CA : « Stop » = plus aucune nouvelle position, les stops existants restent actifs ; la fermeture d'urgence des positions est un bouton distinct (coupe-circuit, US-6.5) ; chaque action est journalisée.

**US-13.10 · Réglage du % de risque avec plafond serveur** (M · P2)
En tant que propriétaire, je veux régler le % de capital risqué par trade afin d'adapter ma prudence.
CA : **l'utilisateur choisit librement son risque** (curseur et saisie) entre un minimum et un maximum ; ce maximum est codé côté plateforme, non modifiable depuis le dashboard ; changement journalisé et appliqué aux **prochains** trades ; valeur invalide refusée.

**US-13.11 · Alertes et notifications** (S · P2)
En tant que propriétaire, je veux voir et recevoir les alertes (Bridge muet, limite atteinte, rejet d'ordre) afin de réagir vite.

**US-13.12 · Taille de lot depuis le % de risque** (M · P2, fait)
En tant que plateforme, je veux convertir le % de risque en lots selon l'instrument afin de respecter le risque voulu.
CA : prend en compte taille de contrat, valeur du point, lot minimum et pas de lot du broker (ex. XAUUSD) ; arrondi vers le bas ; ordre refusé si le lot minimum dépasse le risque autorisé.

**US-13.13 · Heartbeat et mode dégradé** (M · P2)
En tant que plateforme, je veux détecter l'absence de nouvelles du Bridge afin de ne plus envoyer d'ordre et d'alerter.
CA : délai configurable ; reprise uniquement après confirmation de la réconciliation (US-9.3).

---

### Dashboard : maquette de référence

Le propriétaire a fourni une maquette : [docs/maquettes/dashboard.html](maquettes/dashboard.html) (prototype statique, données fictives, à ouvrir dans un navigateur). Elle sert de référence pour US-13.8 à US-13.10 : thème sombre, trois onglets (Vue d'ensemble, Journal, Paramètres), solde en en-tête, quatre indicateurs du jour, trades du jour, journal filtrable par période, date et actif, réglage du risque, tiroir « raison de l'IA ». Première version locale construite : [tableau-de-bord.md](tableau-de-bord.md) (sur le PC, sans 2FA car non accessible depuis le réseau). Écarts relevés avec la maquette :

- **Mode visible** : la maquette affiche « Live » et « Compte MT5 réel » en dur. Le vrai écran doit afficher le mode (paper par défaut, réel seulement avec confirmation explicite, US-0.3).
- **Surveillance IA** : afficher pour chaque position l'heure du dernier examen et l'état du chien de garde (critère de US-13.8, absent de la maquette).
- **Arrêt** : ajouter « Stop IA » (plus de nouvelle position, stops conservés) et le bouton distinct de fermeture d'urgence (US-13.9, US-6.5).
- **Tiroir de détail** : ajouter le stop-loss, la décision du bot, l'avis de l'IA, la décision finale et la raison de sortie (table de cohabitation, US-5.x).
- **Risque** : la maquette borne le réglage à 5 % et le garde dans le navigateur. Le vrai plafond est codé côté plateforme, non modifiable depuis l'écran, journalisé, appliqué aux prochains trades (US-13.10). L'utilisateur choisit son risque dans cette limite ; valeur du plafond à décider ; « Agressif » commence à 2 % dans la maquette.
- **Actifs** : la maquette montre XAU/USD, EUR/USD, GBP/USD et US30 ; le projet vise XAUUSD d'abord. **Décision : 3 actifs maximum** (XAUUSD en premier ; les deux autres restent à choisir). La maquette doit donc afficher au plus 3 actifs, et la configuration refuse d'en activer davantage.
- **Lecture seule** : retirer le bouton « Simuler un tick » (prototype seulement). Aucune action d'ordre sur cet écran.
- **Sécurité** : authentification forte (2FA) et accès par réseau privé ou jeton, jamais exposé tel quel sur Internet (US-13.8, US-15.x).

## Epic 14 : Sorties de trade

Un trade n'a pas besoin d'atteindre son stop-loss ou son take-profit pour se fermer : il peut aussi se fermer sur une règle du bot ou sur un avis de l'IA. Le **stop-loss reste obligatoire** ; seul le take-profit est optionnel. L'IA recommande, le bot exécute, le moteur de risque garde le veto.

**US-14.1 · Catalogue et priorité des sorties** (M · P1, fait)
En tant que propriétaire, je veux une liste fermée des causes de sortie et un ordre de priorité afin que deux causes simultanées ne produisent jamais de conflit.
CA : causes prises en charge : coupe-circuit ou limite de perte, stop-loss, chien de garde (US-5.5), événement majeur (US-14.11), règle du bot, avis de l'IA, take-profit, durée maximale ; priorité testée (la plus haute l'emporte) ; l'avis de l'IA ne peut jamais retarder ni annuler une sortie plus prioritaire.

**US-14.2 · Stop-loss obligatoire, jamais élargi** (M · P1, règle faite, confirmation par le broker à venir)
En tant que propriétaire, je veux que chaque position ait un stop-loss posé chez le broker, qui ne puisse que se resserrer, afin de plafonner la perte quoi qu'il arrive.
CA : stop confirmé par le broker à l'ouverture, sinon la position est fermée aussitôt ; seuls déplacements autorisés : resserrer, point mort, stop suiveur ; toute tentative d'élargir est refusée et journalisée, qu'elle vienne du bot ou de l'IA.

**US-14.3 · Take-profit optionnel et sorties partielles** (S · P1, fait en backtest)
En tant que quant, je veux un take-profit configurable (fixe, multiple du risque, aucun) et des sorties partielles afin de sécuriser des gains.
CA : après une sortie partielle, le stop passe au point mort ; paramètres testés en backtest.

**US-14.4 · Sortie sur avis de l'IA avec seuil de confiance** (M · P1, fait)
En tant que propriétaire, je veux qu'un avis « clôturer » ou « réduire » de l'IA ne soit appliqué qu'au-dessus d'un seuil de confiance élevé afin d'éviter les sorties sur un doute.
CA : seuil de sortie supérieur au seuil d'entrée ; avis confirmé sur N examens consécutifs, sauf alerte d'événement critique ; l'ordre passe par le bot et le moteur de risque ; l'IA ne ferme jamais elle-même.

**US-14.5 · Anti-bascule** (M · P1, fait)
En tant que propriétaire, je veux limiter les changements d'avis afin que l'IA ne coupe pas un trade à chaque bougie.
CA : nombre minimal de bougies entre deux changements d'avis ; pas de réouverture en sens inverse avant un délai ; nombre de sorties IA par trade mesuré et plafonné.

**US-14.6 · Sortie par durée maximale** (S · P1, fait)
En tant que quant, je veux fermer un trade qui dure trop longtemps sans progresser afin de libérer le capital.
CA : durée maximale et seuil de progression configurables ; cause « durée » journalisée.

**US-14.7 · Fermeture du marché, week-end et gaps** (M · P2)
En tant que propriétaire, je veux une règle claire avant la fermeture du marché (pause quotidienne, week-end, selon les horaires du broker) afin de maîtriser le risque de gap.
CA : par défaut, réduction ou clôture avant la fermeture ; sinon taille réduite et risque de gap assumé ; gaps rejoués dans le backtest et les tests de résistance (US-7.8) ; frais de maintien de position (swap) pris en compte ; l'IA surveille aussi à la réouverture.

**US-14.8 · Fiabilité de la clôture** (M · P3)
En tant que propriétaire, je veux qu'un ordre de clôture soit confirmé, relancé en cas de rejet ou d'exécution partielle, et signalé en cas d'échec afin de ne jamais laisser une position orpheline.
CA : confirmation obligatoire ; relances limitées puis alerte critique ; réconciliation avec le broker (US-9.3) ; testé en simulant des rejets.

**US-14.9 · Raison de sortie journalisée** (M · P2)
En tant que propriétaire, je veux, pour chaque sortie, la cause, l'avis du bot, l'avis de l'IA, le résultat et la durée afin de comprendre et d'améliorer le système.
CA : enregistré dans PostgreSQL ; visible dans le dashboard ; exploitable par la revue post-trade (US-12.3).

**US-14.10 · Valeur des sorties de l'IA** (M · P1, mesure faite, résultat sur données réelles à venir)
En tant que propriétaire, je veux comparer les sorties par règles seules et les sorties avec l'IA afin de ne garder que celles qui apportent un gain net.
CA : mesure des sorties qui ont évité une perte et de celles qui ont coupé un gain ; résultat net de frais, intégré à la comparaison de l'US-7.6 ; si les sorties IA dégradent le résultat, retour aux sorties par règles.

**US-14.11 · Sortie avant un événement majeur** (S · P2)
En tant que propriétaire, je veux réduire, resserrer le stop ou fermer avant une publication importante afin d'éviter un mouvement brutal.
CA : action choisie selon l'importance de l'événement (US-2.3) ; paramètres validés en backtest.

---

## Epic 15 : Déploiement et hébergement (cloud / VPS)

Le projet se termine en production sur un **serveur cloud ou VPS**. L'on-premise n'est pas retenu pour l'instant. Principe : la plateforme reste **portable** (conteneurs, configuration par variables d'environnement, aucun service propre à un fournisseur), pour pouvoir changer d'hébergeur sans réécrire.

**US-15.1 · Choix de l'hébergement** (M · P2)
En tant que propriétaire, je veux comparer et choisir les hébergeurs afin de décider sur des critères écrits.
CA : décision documentée dans `docs/` ; critères : latence vers le broker, coût mensuel, fiabilité, région, sauvegardes, support de Windows pour MT5 ; deux machines envisagées : un serveur Linux (plateforme, bases, dashboard) et un VPS Windows (MT5 et Bridge).

**US-15.2 · Conteneurisation de la plateforme** (M · P2)
En tant que développeur, je veux que la plateforme, PostgreSQL et Redis tournent en conteneurs afin de reproduire l'environnement partout.
CA : images construites en CI ; `docker compose` pour démarrer l'ensemble ; configuration uniquement par variables d'environnement ; complète l'US-0.5.

**US-15.3 · Déploiement automatisé depuis GitHub** (M · P2)
En tant que développeur, je veux déployer depuis GitHub Actions afin d'éviter les manipulations à la main.
CA : déploiement en dev et paper automatique ; déploiement en live **uniquement après approbation manuelle** ; retour à la version précédente en une action.

**US-15.4 · Environnements séparés dev, paper, live** (M · P2)
En tant que propriétaire, je veux des environnements étanches (serveurs, bases, secrets) afin qu'un test ne puisse jamais toucher le compte réel.
CA : identifiants du compte réel présents uniquement en live ; mode `live` activable seulement sur l'environnement live (US-0.3).

**US-15.5 · Infrastructure décrite en code** (S · P3)
En tant que développeur, je veux décrire les serveurs et le réseau en code afin de les recréer à l'identique après un incident.
CA : scripts versionnés ; recréation complète testée au moins une fois.

**US-15.6 · Sauvegardes et restauration testée** (M · P2)
En tant que propriétaire, je veux des sauvegardes automatiques de PostgreSQL, copiées hors du serveur, afin de ne rien perdre en cas de panne.
CA : fréquence et durée de conservation définies ; restauration testée régulièrement ; complète l'US-13.6.

**US-15.7 · Sécurité réseau et accès** (M · P2)
En tant que propriétaire, je veux fermer tout ce qui n'est pas nécessaire afin de réduire la surface d'attaque.
CA : pare-feu avec seulement les ports utiles ; accès SSH par clé, sans mot de passe ; **bureau à distance Windows non exposé publiquement** (VPN ou liste d'adresses autorisées) ; bases non accessibles depuis Internet ; dashboard en HTTPS avec 2FA ; Bridge en connexion sortante uniquement (US-13.4) ; mises à jour de sécurité appliquées.

**US-15.8 · Supervision des serveurs** (M · P2)
En tant qu'exploitant, je veux surveiller processeur, mémoire, disque et disponibilité afin d'agir avant la panne.
CA : alertes sur seuils ; logs centralisés avec rotation ; complète l'US-10.3.

**US-15.9 · Reprise après incident** (M · P3)
En tant que propriétaire, je veux savoir exactement ce qui se passe quand un serveur tombe ou redémarre afin de ne jamais perdre le contrôle d'une position.
CA : redémarrage automatique des services et de MT5 ; au redémarrage, réconciliation avec le broker avant toute décision (US-9.3) ; stops déjà posés chez le broker (US-14.2) ; objectifs de reprise écrits et testés par une panne simulée.

**US-15.10 · Emplacement et latence** (S · P3)
En tant que quant, je veux mesurer la latence entre le serveur et le broker afin de placer le VPS au bon endroit.
CA : mesure documentée ; seuil d'alerte si la latence se dégrade.

**US-15.11 · Maîtrise des coûts d'hébergement** (S · P3)
En tant que propriétaire, je veux un budget mensuel et une alerte de dépassement afin de ne pas être surpris.
CA : coût mensuel des serveurs suivi ; alerte au-delà du budget.

**US-15.12 · Guide d'exploitation et mise en réel** (M · P3)
En tant que propriétaire, je veux un guide écrit (démarrage, arrêt, mise à jour, incident, retour arrière) et une liste de contrôle de mise en réel afin de ne rien oublier.
CA : liste de contrôle validée avant le premier ordre réel ; accessible hors du serveur.

---

## Ordre de réalisation conseillé

1. **P0** : US-0.1 à 0.5 (CI, secrets, config, logs).
2. **P1** : données (Epic 1 et 2.1), indicateurs, couche LLM (Epic 4), décision hybride (Epic 5), risque (Epic 6), règles de sortie (US-14.1 à 14.6, 14.10), puis backtest rigoureux (Epic 7). **Pas de passage à P2 tant que US-7.6 ne montre pas un gain net de frais.**
3. **P2** : paper trading, alertes, coupe-circuit, critères de sortie (US-8.4), puis chaîne d'architecture : Bridge MT5 sur VPS, plateforme, PostgreSQL / Redis, dashboard (Epic 13) ; sorties : US-14.7, 14.9, 14.11 ; hébergement : US-15.1 à 15.4, 15.6 à 15.8.
4. **P3** : exécution réelle via le Bridge (US-13.2), fiabilité de clôture (US-14.8), reprise et guide d'exploitation (US-15.9, 15.12), identifiants broker isolés (US-9.2), réconciliation, capital minimal, montée par paliers.
5. **P4** : amélioration continue.

> Aucun résultat de backtest ne garantit un gain futur. Le critère de passage au réel est le comportement en paper trading, pas la beauté d'une courbe historique.
