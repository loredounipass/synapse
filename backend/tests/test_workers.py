"""Pruebas unitarias para los Workers Desacoplados (Sentinel Job y Backtest Job)."""

import pytest
from unittest.mock import MagicMock, patch

from workers.sentinel_job import process_sentinel_cycle
from workers.backtest_job import process_backtest_job


@patch("workers.sentinel_job.get_all_active_setups")
@patch("workers.sentinel_job.evaluate_setup_lifecycle")
def test_sentinel_job_activation_transition(mock_evaluate, mock_get_setups):
    mock_get_setups.return_value = [{
        "id": "setup-worker-1",
        "symbol": "ETH/USDT",
        "direction": "LONG",
        "status": "PENDING",
        "entry_price": 3000.0,
        "stop_loss": 2950.0,
        "take_profit": 3100.0,
        "timeframe": "15m",
        "market": "crypto",
        "provider": "coinbase",
        "owner_id": "test-owner",
    }]

    mock_evaluate.return_value = {
        "setup": {
            "id": "setup-worker-1",
            "symbol": "ETH/USDT",
            "status": "ACTIVATED",
            "outcome": "PENDING",
        },
        "state_changed": True,
        "alert_triggered": True,
    }

    mock_fetch = MagicMock(return_value={"precio": 3005.0})
    mock_emitter = MagicMock()

    stats = process_sentinel_cycle(fetch_fn=mock_fetch, socketio_emitter=mock_emitter)

    assert stats["evaluated_count"] == 1
    assert stats["activated_count"] == 1
    assert stats["errors_count"] == 0

    mock_evaluate.assert_called_once()
    mock_emitter.assert_called_once()


def test_backtest_job_execution():
    job_data = {
        "code": "print('[RESULT] Win Rate: 72.0%')",
        "symbol": "BTC/USDT",
        "interval": "1h",
        "timeout": 4.0,
    }
    result = process_backtest_job(job_data)
    assert result["success"] is True
    assert result["metrics"]["win_rate"] == 72.0
