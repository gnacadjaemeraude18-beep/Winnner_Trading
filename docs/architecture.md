# Architecture

Schéma de référence : ![Architecture](architecture.png)

## Les 4 blocs

| # | Bloc | Rôle |
|---|------|------|
| 1 | **Broker** | Le marché réel (ex. XAUUSD). Envoie les prix et exécute les ordres. |
| 2 | **MetaTrader 5 + MT5 Bridge** | MT5 reçoit les prix du broker et passe les ordres. Le **Bridge** fait le lien entre MT5 et la plateforme IA : il envoie prix et logs, il reçoit les ordres. |
| 3 | **Plateforme IA** (serveur cloud / VPS) | Le cerveau, actif 24h/24 : analyse, décision, calcul du risque, mémoire, notifications. |
| 4 | **Dashboard** | Un miroir en **lecture seule**. Jamais relié au broker, n'envoie jamais d'ordre. |

## Les 4 flux

1. **Prix du marché** : Broker → MT5 → Bridge → Plateforme.
2. **Ordres d'achat / vente** : Plateforme → Bridge → MT5 → Broker.
3. **Logs** : Bridge et Plateforme → Dashboard.
4. **Affichage, Start/Stop et % de risque** : Plateforme ↔ Dashboard.

```mermaid
flowchart LR
    B[1. Broker] -- prix --> M[MT5]
    M -- ordres --> B
    M <--> BR[MT5 Bridge]
    BR -- prix --> P
    P -- ordres IA --> BR
    BR -- logs --> P
    subgraph P[3. Plateforme IA - Cloud / VPS]
        A[Analyse marché et stratégie] --> D[Décision, risque % max, ordres]
        D --> MEM[(PostgreSQL / Redis / alertes)]
    end
    P -- affichage, alertes, logs --> DASH[4. Dashboard lecture seule]
    DASH -. Start/Stop et % risque .-> P
```

## Dans la plateforme IA

- **Analyse du marché et stratégie** : lit les prix, détecte les opportunités (règles + avis du LLM), tire des enseignements de ses résultats passés.
- **Décision, risque et ordres** : calcule la taille de lot selon le **% de risque** choisi. Si l'IA est active, envoie l'ordre au Bridge.
- **Mémoire et notifications** : **PostgreSQL** (historique complet), **Redis** (état temps réel), alertes et logs préparés pour l'écran.

## Règles de conception

- **Le dashboard n'a que deux réglages** : Start/Stop de l'IA et % de risque par trade. Il ne peut pas envoyer d'ordre ni parler au broker.
- **Le % de risque est borné côté plateforme** : le dashboard peut choisir une valeur, jamais dépasser le plafond codé côté serveur (voir US-13.10).
- **Le LLM ne passe jamais d'ordre.** Il rend un avis structuré ; le moteur de risque, déterministe, décide et peut refuser.
- **Le Bridge ne décide rien** : il transporte prix, ordres et logs.
- **Perte de liaison = prudence** : si le Bridge ne répond plus, la plateforme n'envoie plus d'ordre et alerte. Les stop-loss sont posés côté broker.
- **Une stratégie est pure** : mêmes prix en entrée, même signal en sortie, ce qui la rend testable.
- **Le backtest n'utilise que les prix jusqu'à la bougie courante** (pas de fuite du futur).

## Où tourne MT5 ?

Le schéma place MT5 sur « ton ordinateur ». **MetaTrader 5 ne fonctionne que sous Windows** et doit rester ouvert pour que le bot trade. Deux options :

- **PC personnel** : simple, mais le bot s'arrête si le PC s'éteint ou perd Internet.
- **VPS Windows** (recommandé pour du 24h/24 et « tout dans le cloud ») : MT5 et le Bridge y tournent en permanence.

La plateforme IA reste, elle, sur un serveur cloud.

## Correspondance avec le code actuel

| Cible | État |
|---|---|
| Stratégie, risque, backtest | en place : `strategies/`, `risk.py`, `backtest.py` |
| Broker simulé | en place : `broker/paper.py` |
| MT5 Bridge, plateforme 24h/24 | à faire (Epic 13) |
| PostgreSQL / Redis | à faire (US-13.6, US-13.7) |
| Dashboard | à faire (US-13.8 à 13.11) |
| Couche LLM | à faire (Epic 4) |

## Limites actuelles du code (à lever avant le réel)

- **Achat seulement** : un signal de vente ferme la position, il n'ouvre pas de vente à découvert. Or le LLM et XAUUSD permettent le long et le short.
- **Quantités en unités**, pas en lots : la conversion dépend de l'instrument (US-13.12).
- **Frais en pourcentage** : un broker MT5 facture un spread et souvent une commission par lot.
- **Aucune couche LLM, Bridge, base de données ni dashboard** pour l'instant.
