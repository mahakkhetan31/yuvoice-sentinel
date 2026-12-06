# SENTINEL Production Container Image (Python 3.11, non-root, single ML worker)
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TOKENIZERS_PARALLELISM=false \
    SENTINEL_ENV=production \
    SENTINEL_DATABASE_URL=sqlite:////app/data/sentinel.db \
    SENTINEL_MODELS_DIR=/app/models \
    SENTINEL_POLICIES_DIR=/app/policies \
    SENTINEL_ADVERSARIAL_PATH=/app/data/adversarial/adversarial_suite.jsonl

WORKDIR /app

# Create non-root runtime user
RUN groupadd -r sentinel && useradd -r -g sentinel -m -d /home/sentinel sentinel

# Install pinned Python dependencies first for layer caching
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy backend application, Policy-as-Code rules, frozen Phase 2 model, and adversarial suite
COPY src /app/src
COPY policies /app/policies
COPY models /app/models
COPY models_v1_1_rc1 /app/models_v1_1_rc1
COPY data/adversarial /app/data/adversarial

# Persistent storage directory for SQLite WAL database
RUN mkdir -p /app/data && chown -R sentinel:sentinel /app

USER sentinel

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
  CMD python -c "import urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=4); assert r.status == 200"

# Single uvicorn worker keeps one 1.15 GB NLP backbone instance in RAM and preserves in-process CallLockRegistry
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
