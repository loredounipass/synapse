"""Protocolos y tipos de datos para el Enjambre Multiagente Asimétrico.

Define los contratos de datos intercambiados entre:
- Woody Prime (Orquestador Principal)
- Especialistas de Temporalidad (1m, 15m, 1h, 4h, 1D)
- Agente de Inteligencia Web (Búsqueda Contextual Asimétrica)
"""

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class TimeframeReport:
    """Reporte cuantitativo y táctico emitido por un Agente de Temporalidad."""
    timeframe: str
    bias: str  # "BULLISH" | "BEARISH" | "NEUTRAL"
    score: float  # -20.0 a +20.0
    symbol: str = "BTC/USDT"
    provider: str = "coinbase"
    market: str = "crypto"
    price: Optional[float] = None
    key_levels: Dict[str, Any] = field(default_factory=dict)
    momentum: Dict[str, Any] = field(default_factory=dict)
    indicator_matrix: Dict[str, Any] = field(default_factory=dict)
    notes: str = ""
    model_used: str = "nvidia-nemotron"
    llm_analysis: str = ""
    execution_mode: str = "quant"
    timestamp: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AsymmetricHypothesis:
    """Hipótesis técnica preliminar generada por los especialistas de temporalidad.

    Esta hipótesis sirve como entrada asimétrica para el Agente Web,
    permitiéndole generar búsquedas dirigidas en lugar de consultas genéricas.
    """
    symbol: str
    primary_timeframe: str
    dominant_bias: str  # "BULLISH" | "BEARISH" | "NEUTRAL"
    confluence_score: float  # -100.0 a +100.0
    provider: str = "coinbase"
    market: str = "crypto"
    timeframe_alignments: Dict[str, str] = field(default_factory=dict)
    coiled_squeezes: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)
    preliminary_thesis: str = ""
    search_parameters: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WebIntelReport:
    """Reporte contextual y noticioso generado por el Agente de Inteligencia Web."""
    queries_executed: List[str] = field(default_factory=list)
    findings: List[Dict[str, Any]] = field(default_factory=list)
    macro_catalysts: List[str] = field(default_factory=list)
    sentiment_bias: str = "NEUTRAL"  # "POSITIVE" | "NEGATIVE" | "NEUTRAL"
    model_used: str = "nvidia-nemotron-super-vl"
    summary: str = ""
    llm_synthesis: str = ""
    execution_mode: str = "heuristic"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SwarmSynthesis:
    """Síntesis final del enjambre coordinado por Woody Prime."""
    symbol: str
    orchestrator_model: str
    hypothesis: AsymmetricHypothesis
    timeframe_reports: Dict[str, TimeframeReport]
    provider: str = "coinbase"
    market: str = "crypto"
    current_interval: str = "15m"
    web_report: Optional[WebIntelReport] = None
    recommended_action: str = "WAIT"  # "BUY" | "SELL" | "WAIT"
    final_confluence: float = 0.0
    suggested_backtest_code: Optional[str] = None
    summary_markdown: str = ""
    handoff_manifest: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.hypothesis:
            data["hypothesis"] = self.hypothesis.to_dict()
        if self.timeframe_reports:
            data["timeframe_reports"] = {
                tf: r.to_dict() if hasattr(r, "to_dict") else r
                for tf, r in self.timeframe_reports.items()
            }
        if self.web_report:
            data["web_report"] = self.web_report.to_dict()
        return data
