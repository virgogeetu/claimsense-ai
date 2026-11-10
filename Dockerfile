# One image, two services (api, door), selected by the compose command. Built and pushed by CI
# only after the evaluation gate passes.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    CLAIMSENSE_DATA_DIR=/app/data/synthetic CLAIMSENSE_DB_PATH=/var/lib/claimsense/claimsense.db

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install . && useradd --system --uid 10001 claimsense && mkdir -p /var/lib/claimsense \
    && chown claimsense /var/lib/claimsense

COPY data/synthetic ./data/synthetic
COPY evals ./evals
COPY scripts ./scripts
RUN mkdir -p /app/evals/reports && chown claimsense /app/evals/reports

USER claimsense
EXPOSE 8000 8001
CMD ["uvicorn", "claimsense.api.app:app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
