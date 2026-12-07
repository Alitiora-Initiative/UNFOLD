FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY app ./app
COPY config ./config
COPY static ./static
COPY migrations ./migrations
COPY scripts/migrate_database.py ./scripts/migrate_database.py

RUN addgroup --system --gid 10001 unfold \
    && adduser --system --uid 10001 --ingroup unfold --no-create-home --disabled-login --disabled-password unfold \
    && mkdir -p /app/data \
    && chown -R unfold:unfold /app

USER unfold

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8000') + '/api/ready', timeout=3).read()" || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
