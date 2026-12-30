# Image reproductible : dépendances verrouillées (requirements*.lock).
#   docker build --target test -t winner-trading-test . && docker run --rm winner-trading-test
#   docker build -t winner-trading . && docker run --rm -v ./config:/app/config winner-trading
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install -r requirements.lock
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps .

FROM base AS test
COPY requirements-dev.lock ./
RUN pip install -r requirements-dev.lock
COPY tests ./tests
CMD ["pytest", "-q"]

# Cerveau de l'IA (cloud) : docker build --target brain -t winner-trading-brain .
# Le modèle est monté dans /app/models et le secret fourni à l'exécution, jamais copiés dans l'image.
FROM base AS brain
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-ml.txt ./
RUN pip install -r requirements-ml.txt
RUN useradd --create-home --uid 10001 brain
USER brain
EXPOSE 8080
CMD ["python", "-m", "winner_trading", "brain", "--model", "models/amplitude.json", "--host", "0.0.0.0"]

FROM base AS runtime
# Pas de root dans le conteneur ; la configuration est montée à l'exécution, jamais copiée dans l'image.
RUN useradd --create-home --uid 10001 trader
USER trader
CMD ["python", "-m", "winner_trading"]
