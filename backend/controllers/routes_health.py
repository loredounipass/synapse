"""Health check routes — /api/health and /api/health/ready.

`/api/health` is a fast liveness probe for load balancers/orchestrators.
`/api/health/ready` validates PostgreSQL, Redis, feeder heartbeat freshness,
and exchange circuit breaker states.
"""

import logging
import os
import time

from flask import Blueprint, jsonify
from auth.guards import public
from common import market_store
from common.redis_client import get_redis, market_backend
from database import chat_store
from services.data_fetchers.http_client import get_circuit_breaker_status

logger = logging.getLogger(__name__)
health_bp = Blueprint("health", __name__)


@health_bp.route("/api/health")
@public
def health_check():
    """Return 200 OK if the service is running.

    This endpoint is excluded from JWT authentication via the ``@public``
    decorator so that external health checkers can call it without a token.
    """
    return jsonify({"status": "ok"}), 200


@health_bp.route("/api/health/ready")
@public
def readiness_check():
    """Verify PostgreSQL, Redis (when enabled), feeder heartbeat, and circuit breakers."""
    started = time.monotonic()
    checks = {}
    critical_ok = True

    # 1. PostgreSQL
    pg_start = time.monotonic()
    try:
        with chat_store.get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        checks["postgres"] = {
            "ok": True,
            "latency_ms": round((time.monotonic() - pg_start) * 1000.0, 1),
        }
    except Exception as exc:
        critical_ok = False
        logger.warning("[HealthReady] PostgreSQL check failed: %s", exc)
        checks["postgres"] = {
            "ok": False,
            "error": str(exc),
            "latency_ms": round((time.monotonic() - pg_start) * 1000.0, 1),
        }

    # 2. Redis & Feeder (when MARKET_BACKEND=redis)
    backend_mode = market_backend()
    if backend_mode == "redis":
        redis_start = time.monotonic()
        client = get_redis()
        if client is None:
            critical_ok = False
            checks["redis"] = {
                "ok": False,
                "error": "Redis client unavailable",
                "latency_ms": round((time.monotonic() - redis_start) * 1000.0, 1),
            }
            checks["feeder"] = {"ok": False, "alive": False, "reason": "redis_unavailable"}
        else:
            try:
                client.ping()
                checks["redis"] = {
                    "ok": True,
                    "latency_ms": round((time.monotonic() - redis_start) * 1000.0, 1),
                }
                hb_interval = float(os.getenv("FEEDER_HEARTBEAT_SECONDS", "60"))
                hb = market_store.read_feeder_heartbeat(max_age_seconds=max(180.0, hb_interval * 3.0))
                checks["feeder"] = {
                    "ok": bool(hb.get("alive")),
                    **hb,
                }
            except Exception as exc:
                critical_ok = False
                logger.warning("[HealthReady] Redis ping failed: %s", exc)
                checks["redis"] = {
                    "ok": False,
                    "error": str(exc),
                    "latency_ms": round((time.monotonic() - redis_start) * 1000.0, 1),
                }
                checks["feeder"] = {"ok": False, "alive": False, "reason": "redis_error"}
    else:
        checks["redis"] = {"ok": True, "mode": "memory"}

    # 3. Exchange circuit breakers
    breakers = get_circuit_breaker_status()
    open_breakers = [p for p, info in breakers.items() if info.get("state") == "OPEN"]

    degraded = critical_ok and (
        (backend_mode == "redis" and not checks.get("feeder", {}).get("ok"))
        or bool(open_breakers)
    )
    status_label = "unhealthy" if not critical_ok else ("degraded" if degraded else "ready")
    http_status = 200 if critical_ok else 503

    return jsonify({
        "status": status_label,
        "market_backend": backend_mode,
        "checks": checks,
        "circuit_breakers": breakers,
        "latency_ms": round((time.monotonic() - started) * 1000.0, 1),
    }), http_status
