# Architecture

> **Répartition des machines modifiée (30 déc. 2026)** : seul le cerveau de l'IA va dans le cloud ; la règle, le risque, MT5 et le
> tableau de bord restent sur le PC de l'utilisateur. Voir [cloud-et-pc.md](cloud-et-pc.md), qui prévaut sur ce document.

Le système est **hybride** : un **bot à règles** et une **IA maison** travaillent ensemble. *Mise à jour déc. 2026 : l'IA est notre propre modèle entraîné sur nos données, sans aucune IA externe ; les mentions « LLM » ci-dessous et dans les schémas désignent ce rôle d'avis.* Le bot apporte la discipline, l'IA apporte la lecture du contexte. Un moteur de risque indépendant a toujours le dernier mot.

![Architecture hybride bot + IA](architecture.png)

*Version vectorielle : [architecture.svg](architecture.svg). Le schéma initial, avant l'approche hybride, est conservé dans [architecture-v1.png](architecture-v1.png).*

## Les 4 blocs

| # | Bloc | Rôle |
|---|------|------|
| 1 | **Broker** | Le marché réel (ex. XAUUSD). Envoie les prix et exécute les ordres. |
| 2 | **MetaTrader 5 + MT5 Bridge** | MT5 reçoit les prix du broker et passe les ordres. Le **Bridge** fait le lien avec la plateforme : il envoie prix et logs, il reçoit les ordres. Il ne décide rien. |
| 3 | **Plateforme (bot + IA)** (serveur cloud / VPS) | Le cerveau, actif 24h/24 : bot à règles, agent IA, décideur hybride, moteur de risque, exécution, mémoire. |
| 4 | **Dashboard** | Un miroir en **lecture seule**. Jamais relié au broker, n'envoie jamais d'ordre. |

## Schéma

```mermaid
flowchart LR
    B["1. Broker"] -- prix --> M["MT5"]
    M -- ordres --> B
    M <--> BR["MT5 Bridge"]
    BR -- prix --> F
    X -- ordres --> BR
    BR -- logs --> DB

    subgraph P["3. Plateforme bot + IA (Cloud / VPS)"]
        F["Données et indicateurs"] --> BOT["Bot à règles<br/>signal déterministe"]
        F --> IA["Agent IA / LLM<br/>avis structuré"]
        N["Actualités et calendrier macro"] --> IA
        BOT --> H["Décideur hybride<br/>règles de cohabitation"]
        IA --> H
        H --> R["Moteur de risque<br/>veto, lots, stops, limites"]
        R --> X["Exécution"]
    DB -- "positions, historique" --> IA
        X --> DB[("PostgreSQL / Redis<br/>historique, état, alertes")]
    end

    DB -- affichage, alertes, logs --> DASH["4. Dashboard lecture seule"]
    DASH -. "Start/Stop et % risque" .-> R
```

## Les 4 flux

1. **Prix du marché** : Broker → MT5 → Bridge → Plateforme.
2. **Ordres d'achat / vente** : Plateforme → Bridge → MT5 → Broker.
3. **Logs** : Bridge et Plateforme → Dashboard.
4. **Affichage, Start/Stop et % de risque** : Plateforme ↔ Dashboard.

## Dans la plateforme

1. **Données et indicateurs** : prix, indicateurs, régime de marché. Tout est daté, sans fuite du futur.
2. **Bot à règles** : produit un signal déterministe (mêmes prix, même signal). Il gère aussi les sorties des positions ouvertes.
3. **Agent IA (LLM)** : lit prix récents, indicateurs, actualités et calendrier, puis rend un **avis structuré** (direction, confiance, raisons). Il n'a accès à aucun outil d'exécution.
4. **Décideur hybride** : combine le signal du bot et l'avis de l'IA selon les **règles de cohabitation** ci-dessous, configurées côté serveur.
5. **Moteur de risque** : calcule la taille de lot selon le % de risque, impose le stop-loss et les limites de perte. Il peut **refuser** toute décision.
6. **Exécution** : envoie l'ordre au Bridge, attend la confirmation.
7. **Mémoire et notifications** : PostgreSQL (historique complet), Redis (état temps réel), alertes.

## Cohabitation du bot et de l'IA

**Les deux tournent en permanence.** Aucun des deux n'est un « mode » que l'on active ou coupe : chacun a un rôle fixe.

| | Bot à règles | Agent IA (LLM) |
|---|---|---|
| **Rôle** | Exécutant et gardien : entrées par règles, sorties, stops, discipline | Analyste : contexte, actualités, événements, avis motivé |
| **Nature** | Déterministe, prévisible | Probabiliste, explicable en texte |
| **Peut** | Proposer et gérer des trades | Confirmer, réduire, bloquer, signaler un risque, proposer un setup, **surveiller chaque trade ouvert en continu** |
| **Ne peut pas** | Comprendre une actualité | Exécuter un ordre, élargir un stop |

### Qui l'emporte, selon la situation

| Situation | Résultat |
|---|---|
| Bot signale un achat, IA d'accord (confiance au-dessus du seuil) | Trade à taille normale |
| Bot signale un achat, IA incertaine ou neutre | Trade à **taille réduite** |
| Bot signale un achat, IA contre (confiance au-dessus du seuil) | **Pas de trade** |
| Bot neutre, IA propose un setup | Entrée seulement si les **conditions de validation du bot** sont remplies (tendance, volatilité, spread), à taille réduite |
| Position ouverte | L'**IA analyse la position en continu**, du premier au dernier instant du trade. Le **bot** gère sorties et stops. L'IA peut recommander de resserrer, réduire ou clôturer, jamais d'élargir un stop |
| Événement majeur annoncé (banque centrale, emploi) | **Pause** des nouvelles entrées, décidée par le calendrier ou l'IA |
| IA indisponible ou sortie invalide | Pas de nouvelle entrée ; **alerte immédiate** ; le bot passe en gestion prudente des positions ouvertes ; si l'IA ne revient pas avant le délai maximal, la politique de repli s'applique (voir ci-dessous) |
| Bot en erreur | Arrêt des nouvelles entrées et alerte ; l'IA seule ne peut jamais trader |
| Dans tous les cas | Le **moteur de risque** peut refuser (veto) |

Les seuils (confiance, réduction de taille) sont configurés côté serveur, pas depuis le dashboard.

### Aucun trade sans surveillance

Tant qu'une position est ouverte, l'IA est **en pleine analyse** : elle réexamine la position à chaque nouvelle bougie, à chaque événement (actualité, volatilité anormale, publication macro) et au moins toutes les N minutes. Chaque examen produit un avis daté (garder, resserrer le stop, réduire, clôturer), enregistré avec la position et visible dans le dashboard.

Un **chien de garde** vérifie que cette surveillance continue :

1. Pas d'examen IA depuis plus que le délai maximal → **alerte immédiate** et plus aucune nouvelle entrée.
2. Le bot passe en **gestion prudente** : stop resserré, réduction partielle.
3. Si l'IA ne revient pas avant la limite finale → **politique de repli** configurée (par défaut : clôture de la position).
4. La surveillance reprend dès qu'un examen IA valide est de nouveau produit.

Le budget d'appels au LLM réserve d'abord la surveillance des positions ouvertes : elle n'est jamais coupée en premier.

### Comment on vérifie que la cohabitation est utile
En backtest, on compare quatre variantes : **bot seul**, **IA seule**, **bot + IA** et simple « acheter et garder » (US-7.6). Ce ne sont pas des modes de production, ce sont des points de comparaison. La cohabitation n'est conservée que si elle fait mieux, nette de frais.

## Règles de sortie d'un trade

Un trade n'a pas besoin d'atteindre son stop-loss ou son take-profit pour se fermer. Le **stop-loss est obligatoire** (posé chez le broker, jamais élargi) ; le take-profit est optionnel.

| Priorité | Cause de sortie | Qui décide |
|---|---|---|
| 1 | Coupe-circuit, limite de perte | Moteur de risque |
| 2 | Stop-loss touché | Broker |
| 3 | IA muette trop longtemps (repli) | Chien de garde |
| 4 | Événement majeur imminent | Règle du calendrier |
| 5 | Règle du bot (signal inverse, stop suiveur) | Bot |
| 6 | Avis de l'IA (clôturer, réduire, resserrer) | L'IA recommande, le bot exécute |
| 7 | Take-profit, durée maximale | Broker / bot |

Quand deux causes se présentent, la plus haute l'emporte. Pour limiter les sorties « nerveuses » de l'IA :

- seuil de confiance **plus élevé** pour sortir que pour entrer ;
- avis confirmé sur plusieurs examens consécutifs (sauf événement critique) ;
- nombre minimal de bougies entre deux changements d'avis (anti-bascule) ;
- sorties IA conservées **uniquement si le backtest prouve un gain net** face aux sorties par règles seules.

L'IA ne ferme jamais elle-même et ne peut jamais élargir un stop. Détails : Epic 14 du [backlog](user-stories.md).

## Règles de conception

- **L'IA conseille, le bot exécute, le risque a le dernier mot.** Aucune voie directe de l'IA vers le Bridge.
- **Jamais de trade sans surveillance IA** : tant qu'une position est ouverte, l'IA l'analyse en continu. Si elle ne le peut plus, alerte, gestion prudente par le bot, puis politique de repli.
- **Le dashboard n'a que deux réglages** : Start/Stop de l'IA et % de risque par trade. Il ne peut pas envoyer d'ordre ni parler au broker.
- **Le % de risque est borné côté plateforme** : le dashboard peut choisir une valeur, jamais dépasser le plafond codé côté serveur (US-13.10).
- **Le Bridge ne décide rien** : il transporte prix, ordres et logs.
- **Perte de liaison = prudence** : si le Bridge ne répond plus, la plateforme n'envoie plus d'ordre et alerte. Les stop-loss sont posés côté broker.
- **Une stratégie est pure** : mêmes prix en entrée, même signal en sortie, ce qui la rend testable.
- **Le backtest n'utilise que les prix jusqu'à la bougie courante** (pas de fuite du futur).

## Où tourne MT5 ?

Le schéma place MT5 sur « ton ordinateur ». **MetaTrader 5 ne fonctionne que sous Windows** et doit rester ouvert pour que le bot trade. Deux options :

- **PC personnel** : simple, mais le bot s'arrête si le PC s'éteint ou perd Internet.
- **VPS Windows** (recommandé pour du 24h/24 et « tout dans le cloud ») : MT5 et le Bridge y tournent en permanence.

La plateforme (bot + IA) reste, elle, sur un serveur cloud.

## Hébergement : cloud / VPS

La production tourne sur **deux machines** (l'on-premise n'est pas retenu pour l'instant) :

| Machine | Contenu | Pourquoi |
|---|---|---|
| **Serveur Linux** (cloud / VPS) | Plateforme bot + IA, PostgreSQL, Redis, dashboard | Conteneurs, 24h/24, sauvegardes |
| **VPS Windows** | MetaTrader 5 et MT5 Bridge | MT5 ne tourne que sous Windows |

- **Portable** : conteneurs et configuration par variables d'environnement, aucun service propre à un fournisseur, pour changer d'hébergeur sans réécrire.
- **Réseau** : le Bridge se connecte en sortie vers la plateforme (aucun port ouvert côté MT5) ; les bases ne sont pas exposées ; le bureau à distance Windows n'est pas public ; le dashboard est en HTTPS avec 2FA.
- **Environnements étanches** : dev, paper et live ont chacun leurs serveurs, bases et secrets. Les identifiants du compte réel n'existent qu'en live.
- **Panne d'un serveur** : les stop-loss sont déjà posés chez le broker ; au redémarrage, réconciliation avec le broker avant toute décision.

Détails : Epic 15 du [backlog](user-stories.md).

## Correspondance avec le code actuel

| Cible | État |
|---|---|
| Bot à règles, risque, backtest | en place : `strategies/`, `risk.py`, `backtest.py` |
| Broker simulé | en place : `broker/paper.py` |
| MT5 Bridge, plateforme 24h/24 | à faire (Epic 13) |
| PostgreSQL / Redis | à faire (US-13.6, US-13.7) |
| Dashboard | à faire (US-13.8 à 13.11) |
| Agent IA (LLM) | à faire (Epic 4) |
| Décideur hybride et règles de cohabitation | à faire (Epic 5) |

## Limites actuelles du code (à lever avant le réel)

- **Achat seulement** : un signal de vente ferme la position, il n'ouvre pas de vente à découvert. Or le LLM et XAUUSD permettent le long et le short.
- **Quantités en unités**, pas en lots : la conversion dépend de l'instrument (US-13.12).
- **Frais en pourcentage** : un broker MT5 facture un spread et souvent une commission par lot.
- **Aucun agent IA, décideur hybride, Bridge, base de données ni dashboard** pour l'instant : seul le bot à règles existe.
