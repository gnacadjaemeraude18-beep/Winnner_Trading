"""Séparation cloud / PC : le cerveau de l'IA derrière un service, le moteur et MT5 sur le PC.

- `wire`   : messages échangés et signature (commun aux deux côtés) ;
- `server` : service cloud, `python -m winner_trading brain` ;
- `client` : conseiller distant utilisé par le moteur sur le PC, `live --ai-url`.

`wire` et `client` n'utilisent que la bibliothèque standard : le PC n'a pas besoin des dépendances ML.
"""
