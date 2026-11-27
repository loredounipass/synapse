"""Servicios de extracción y almacenamiento histórico (hasta 1 año) para backtesting."""

from services.backtest_data.dataset_builder import (
    build_backtest_dataset,
    summarize_backtest_dataset,
)
from services.backtest_data.fetchers import (
    DEFAULT_BACKTEST_DAYS,
    MAX_BACKTEST_DAYS,
    fetch_historical_candles_range,
)
from services.backtest_data.service import (
    SUPPORTED_BACKTEST_INTERVALS,
    compute_and_store_backtest_dataset,
    get_backtest_dataset_by_id,
    get_or_fetch_backtest_dataset,
    normalize_backtest_request,
)

__all__ = [
    "DEFAULT_BACKTEST_DAYS",
    "MAX_BACKTEST_DAYS",
    "SUPPORTED_BACKTEST_INTERVALS",
    "build_backtest_dataset",
    "summarize_backtest_dataset",
    "fetch_historical_candles_range",
    "normalize_backtest_request",
    "compute_and_store_backtest_dataset",
    "get_backtest_dataset_by_id",
    "get_or_fetch_backtest_dataset",
]
