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

# Gunicorn con gthread alineado con async_mode='threading' en Flask-SocketIO (app.py).
# - workers=1 + threads=32: evita conflictos de eventlet con threads nativos/psycopg/requests
#   y soporta múltiples streams SSE y salas Socket.IO concurrentes.
# - timeout=240: evita que Gunicorn mate streams SSE largos mientras mantienen keepalive.
# - PORT dinámico: Render inyecta $PORT (por defecto 10000); si no está definido usa 5000.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-5000} --worker-class gthread --workers 1 --threads 32 --timeout 240 --graceful-timeout 30 --access-logfile - app:app"]
