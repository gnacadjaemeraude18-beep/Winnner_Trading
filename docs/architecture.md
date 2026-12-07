# Architecture

Le système est **hybride** : un **bot à règles** et une **IA (LLM)** travaillent ensemble. Le bot apporte la discipline, l'IA apporte la lecture du contexte. Un moteur de risque indépendant a toujours le dernier mot.

> L'image [architecture.png](architecture.png) est le **schéma initial (v1)**, avant l'approche hybride. Le schéma de référence est le diagramme ci-dessous.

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
        BOT --> H["Décideur hybride<br/>mode configurable"]
        IA --> H
        H --> R["Moteur de risque<br/>veto, lots, stops, limites"]
        R --> X["Exécution"]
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
4. **Décideur hybride** : combine signal du bot et avis de l'IA selon un **mode** configuré côté serveur.
5. **Moteur de risque** : calcule la taille de lot selon le % de risque, impose le stop-loss et les limites de perte. Il peut **refuser** toute décision.
6. **Exécution** : envoie l'ordre au Bridge, attend la confirmation.
7. **Mémoire et notifications** : PostgreSQL (historique complet), Redis (état temps réel), alertes.

## Modes de décision

| Mode | Fonctionnement | Risque |
|---|---|---|
| **A. Bot seul** | Le bot décide, l'IA est ignorée. Sert de référence. | Faible |
| **B. IA en filtre** (par défaut) | Le bot propose, l'IA peut seulement **bloquer ou réduire** | Faible |
| **C. Confirmation** | On n'agit que si le bot et l'IA sont d'accord | Faible |
| **D. IA source de signal** | L'IA propose, le bot valide avec ses règles | Moyen |

Pas de mode « IA autonome » : l'IA ne décide jamais seule. Le mode se règle dans la configuration serveur, **pas depuis le dashboard** (qui n'a que Start/Stop et % de risque). Le mode retenu doit avoir fait ses preuves en backtest face aux autres (US-7.6).

## Règles de conception

- **L'IA conseille, le bot exécute, le risque a le dernier mot.** Aucune voie directe de l'IA vers le Bridge.
- **IA indisponible ou sortie invalide** : pas de nouvelle position. Le bot continue de gérer les positions ouvertes (sorties, stops).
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

## Correspondance avec le code actuel

| Cible | État |
|---|---|
| Bot à règles, risque, backtest | en place : `strategies/`, `risk.py`, `backtest.py` |
| Broker simulé | en place : `broker/paper.py` |
| MT5 Bridge, plateforme 24h/24 | à faire (Epic 13) |
| PostgreSQL / Redis | à faire (US-13.6, US-13.7) |
| Dashboard | à faire (US-13.8 à 13.11) |
| Agent IA (LLM) | à faire (Epic 4) |
| Décideur hybride et modes A à D | à faire (Epic 5) |

## Limites actuelles du code (à lever avant le réel)

- **Achat seulement** : un signal de vente ferme la position, il n'ouvre pas de vente à découvert. Or le LLM et XAUUSD permettent le long et le short.
- **Quantités en unités**, pas en lots : la conversion dépend de l'instrument (US-13.12).
- **Frais en pourcentage** : un broker MT5 facture un spread et souvent une commission par lot.
- **Aucun agent IA, décideur hybride, Bridge, base de données ni dashboard** pour l'instant : seul le bot à règles existe.
