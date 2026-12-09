"""Lecture des secrets depuis l'environnement, sans jamais les afficher.

Ordre de lecture pour un secret `NOM` :
1. la variable d'environnement `NOM` ;
2. sinon le fichier désigné par `NOM_FILE` (convention des secrets Docker et Kubernetes).

Aucun secret n'est stocké dans le code ni dans le dépôt (voir `.env.example`).
"""
import os
from pathlib import Path


class MissingSecretError(RuntimeError):
    """Secret requis introuvable. Le message ne contient jamais de valeur."""


class Secret:
    """Enveloppe qui masque la valeur dans `str`, `repr` et les logs."""

    __slots__ = ("_name", "_value")

    def __init__(self, name: str, value: str):
        self._name = name
        self._value = value

    def reveal(self) -> str:
        """Seul moyen d'obtenir la valeur : à appeler au dernier moment."""
        return self._value

    def __repr__(self) -> str:
        return f"Secret({self._name}=***)"

    __str__ = __repr__

    def __bool__(self) -> bool:
        return bool(self._value)


def get_secret(name: str, required: bool = True) -> Secret | None:
    value = os.environ.get(name)
    if not value:
        file_path = os.environ.get(f"{name}_FILE")
        if file_path:
            try:
                value = Path(file_path).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise MissingSecretError(f"{name}_FILE illisible : {file_path}") from exc
    if not value:
        if required:
            raise MissingSecretError(f"Secret requis absent : définir {name} (ou {name}_FILE)")
        return None
    return Secret(name, value)
