"""Servicios y motor de evaluación de Trading Setups."""

from services.setups.condition_evaluator import evaluate_conditions, evaluate_single_condition
from services.setups.setup_engine import evaluate_setup_lifecycle, evaluate_all_setups
from services.setups.setup_service import (
    create_trading_setup,
    get_user_setups,
    get_single_setup,
    modify_trading_setup,
    remove_trading_setup,
    evaluate_user_setup,
    calculate_setup_metrics,
    get_performance_summary,
)
from services.setups.sentinel_daemon import (
    SentinelDaemon,
    start_sentinel_daemon,
    stop_sentinel_daemon,
    get_sentinel_daemon,
)
from services.setups.parameters_service import (
    get_user_parameters_profile,
    get_user_parameters_profile_safe,
    update_user_parameters_profile,
    reset_user_parameters_profile,
    build_active_setup_policy,
    validate_setup_against_user_policy,
)

__all__ = [
    "evaluate_conditions",
    "evaluate_single_condition",
    "evaluate_setup_lifecycle",
    "evaluate_all_setups",
    "create_trading_setup",
    "get_user_setups",
    "get_single_setup",
    "modify_trading_setup",
    "remove_trading_setup",
    "evaluate_user_setup",
    "calculate_setup_metrics",
    "get_performance_summary",
    "SentinelDaemon",
    "start_sentinel_daemon",
    "stop_sentinel_daemon",
    "get_sentinel_daemon",
    "get_user_parameters_profile",
    "get_user_parameters_profile_safe",
    "update_user_parameters_profile",
    "reset_user_parameters_profile",
    "build_active_setup_policy",
    "validate_setup_against_user_policy",
]

