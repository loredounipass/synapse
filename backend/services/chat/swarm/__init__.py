"""Módulo del Enjambre Multiagente Asimétrico de Woody (Swarm Architecture)."""

from services.chat.swarm.protocols import (
    TimeframeReport,
    AsymmetricHypothesis,
    WebIntelReport,
    SwarmSynthesis,
)
from services.chat.swarm.timeframe_agent import (
    analyze_timeframe,
    TIMEFRAME_MODEL_ROUTING,
    TIMEFRAME_WEIGHT_HIERARCHY,
)
from services.chat.swarm.web_intelligence import (
    run_web_intelligence,
    formulate_targeted_queries,
)
from services.chat.swarm.orchestrator import (
    run_asymmetric_swarm,
    SWARM_TIMEFRAMES,
)

__all__ = [
    "TimeframeReport",
    "AsymmetricHypothesis",
    "WebIntelReport",
    "SwarmSynthesis",
    "analyze_timeframe",
    "TIMEFRAME_MODEL_ROUTING",
    "TIMEFRAME_WEIGHT_HIERARCHY",
    "run_web_intelligence",
    "formulate_targeted_queries",
    "run_asymmetric_swarm",
    "SWARM_TIMEFRAMES",
]
