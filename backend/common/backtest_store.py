"""Almacén Redis dedicado exclusivamente a datasets históricos de backtesting.

Completamente separado de `ta:snap:*` y `ta:hist:*` (datos en vivo).
Sigue el mismo patrón de arquitectura del feeder:
  - Clave de dataset comprimido: `ta:bt:{provider}:{symbol}:{interval}:{days}d`
  - Clave de estado de descarga: `ta:bt:job:{dataset_id}`
  - Comandos al feeder vía canal `ta:commands` con `action='backtest_seed'`
"""

import gzip
import json
import logging
import os
import time
from typing import Any, Dict, Optional

from common.market_store import CHANNEL_COMMANDS, normalize_provider_symbol
from common.redis_client import get_redis

logger = logging.getLogger(__name__)

BACKTEST_PREFIX = "ta:bt"
BACKTEST_JOB_PREFIX = "ta:bt:job"
BACKTEST_TTL = int(os.getenv("BACKTEST_DATASET_TTL_SECONDS", "21600"))  # 6 horas
BACKTEST_JOB_TTL = 600  # 10 minutos
BACKTEST_STAMP_FIELD = "_bt_stored_ts"


def make_backtest_dataset_id(
    provider: str,
    symbol: str,
    interval: str,
    days: int,
) -> str:
    """Construye un identificador determinista para un dataset de backtest."""
    prov, sym, _ = normalize_provider_symbol(provider, symbol)
    return f"{prov}:{sym}:{interval}:{int(days)}d"


def backtest_data_key(dataset_id: str) -> str:
    return f"{BACKTEST_PREFIX}:{dataset_id}"


def backtest_job_key(dataset_id: str) -> str:
    return f"{BACKTEST_JOB_PREFIX}:{dataset_id}"


def _dump_gzip(obj: Dict[str, Any]) -> bytes:
    return gzip.compress(
        json.dumps(obj, default=str, separators=(",", ":")).encode("utf-8")
    )


def _load_gzip(raw: Optional[bytes]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        return json.loads(gzip.decompress(raw).decode("utf-8"))
    except Exception as e:
        logger.warning(f"[BacktestStore] Dataset corrupto en Redis: {e}")
        return None


def write_backtest_dataset(dataset_id: str, dataset: Dict[str, Any]) -> bool:
    """Guarda el dataset histórico + indicadores comprimido en Redis."""
    client = get_redis()
    if client is None or not isinstance(dataset, dict):
        return False
    payload = dict(dataset)
    payload[BACKTEST_STAMP_FIELD] = time.time()
    try:
        client.set(backtest_data_key(dataset_id), _dump_gzip(payload), ex=BACKTEST_TTL)
        return True
    except Exception as e:
        logger.warning(f"[BacktestStore] Error escribiendo {dataset_id} en Redis: {e}")
        return False


def read_backtest_dataset(dataset_id: str) -> Optional[Dict[str, Any]]:
    """Lee un dataset histórico de backtesting desde Redis."""
    client = get_redis()
    if client is None:
        return None
    try:
        data = _load_gzip(client.get(backtest_data_key(dataset_id)))
        if isinstance(data, dict):
            data.pop(BACKTEST_STAMP_FIELD, None)
        return data
    except Exception as e:
        logger.warning(f"[BacktestStore] Error leyendo {dataset_id} desde Redis: {e}")
        return None


def write_backtest_job_status(
    dataset_id: str,
    status: str,
    *,
    error: Optional[str] = None,
    detail: Optional[str] = None,
) -> bool:
    """Registra el estado de un job de descarga (`running`, `ready`, `error`)."""
    client = get_redis()
    if client is None:
        return False
    doc = {
        "dataset_id": dataset_id,
        "status": status,
        "error": error,
        "detail": detail,
        "ts": time.time(),
    }
    try:
        client.set(
            backtest_job_key(dataset_id),
            json.dumps(doc, ensure_ascii=False),
            ex=BACKTEST_JOB_TTL,
        )
        return True
    except Exception as e:
        logger.warning(f"[BacktestStore] Error escribiendo estado job {dataset_id}: {e}")
        return False


def read_backtest_job_status(dataset_id: str) -> Optional[Dict[str, Any]]:
    """Consulta el estado actual de descarga en el feeder."""
    client = get_redis()
    if client is None:
        return None
    try:
        raw = client.get(backtest_job_key(dataset_id))
        if not raw:
            return None
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", "replace")
        return json.loads(raw)
    except Exception:
        return None


def publish_backtest_seed(
    provider: str,
    symbol: str,
    interval: str,
    market: str,
    days: int,
    dataset_id: str,
    *,
    force: bool = False,
) -> bool:
    """Solicita al feeder worker descargar/construir el dataset histórico de backtesting."""
    client = get_redis()
    if client is None:
        return False
    try:
        client.publish(
            CHANNEL_COMMANDS,
            json.dumps(
                {
                    "action": "backtest_seed",
                    "provider": provider,
                    "symbol": symbol,
                    "interval": interval,
                    "market": market,
                    "days": int(days),
                    "dataset_id": dataset_id,
                    "force": bool(force),
                    "ts": time.time(),
                }
            ),
        )
        return True
    except Exception as e:
        logger.warning(f"[BacktestStore] Error publicando backtest_seed {dataset_id}: {e}")
        return False
