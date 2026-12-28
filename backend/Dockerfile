FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    FASTEMBED_CACHE_PATH=/models \
    NEMO_GUARDRAILS_NO_USAGE_STATS=1

# tesseract: OCR for scanned PDFs; build-essential: native wheels needed by nemoguardrails deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY config ./config
COPY alembic ./alembic
COPY alembic.ini .
COPY scripts ./scripts
RUN sed -i 's/\r$//' scripts/*.sh && chmod +x scripts/*.sh

# Bake models into the image so the stack runs fully offline (on-prem friendly).
RUN python scripts/prefetch_models.py

RUN useradd --create-home app \
    && mkdir -p /data/uploads \
    && chown -R app:app /models /data /app
USER app

EXPOSE 8000
CMD ["scripts/start-api.sh"]
