# ============================================================
# BACKEND - Flask + Socket.IO (Trading Analysis API)
# ============================================================
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Runtime stage ──
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd -r appuser && useradd -r -g appuser -d /app -s /sbin/nologin appuser

WORKDIR /app

COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY . .

RUN chown -R appuser:appuser /app
USER appuser

ENV PORT=5000
EXPOSE 5000

# Gunicorn con eventlet worker para Flask-SocketIO en producción.
# - workers=1: Flask-SocketIO requiere un solo worker con async
# - timeout=120: evita que Render mate requests largos (SSE de chat)
# - PORT dinámico: Render inyecta $PORT (por defecto 10000); si no está definido usa 5000.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-5000} --worker-class eventlet --workers 1 --timeout 120 --access-logfile - app:app"]
