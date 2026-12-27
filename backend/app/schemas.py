"""
PranaMesh 2070 — Strict Pydantic v2 Schemas.

All inter-component contracts (telemetry, PyTorch forecasts, Nemotron 3 Ultra
ActionPlan outputs, FSM transitions, and SHA-256 audit logs) are strictly typed
and validated with extra='forbid' where boundary control matters.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class FSMState(str, Enum):
    NORMAL = "NORMAL"
    ADVISORY = "ADVISORY"
    CURTAILMENT = "CURTAILMENT"
    THERMAL_GUARD = "THERMAL_GUARD"
    EMERGENCY_FALLBACK = "EMERGENCY_FALLBACK"


class OrchestratorAction(str, Enum):
    HOLD = "HOLD"
    THROTTLE = "THROTTLE"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    MIGRATE = "MIGRATE"


class NodeTelemetry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    node_id: Literal["chennai", "namakkal", "london"]
    region_label: str
    latitude: float
    longitude: float
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Live external weather / solar (Open-Meteo)
    temperature_c: float
    wind_speed_kmh: float = Field(..., ge=0.0)
    shortwave_radiation_wm2: float = Field(..., ge=0.0)
    weather_source: str = "open-meteo"

    # Live external air quality (Open-Meteo Air Quality API)
    us_aqi: Optional[float] = Field(default=None, ge=0.0)
    pm2_5: Optional[float] = Field(default=None, ge=0.0)
    pm10: Optional[float] = Field(default=None, ge=0.0)
    aqi_source: str = "open-meteo-aqi"

    # Live geolocation distance & fiber RTT from operator (Haversine)
    distance_km: Optional[float] = Field(default=None, ge=0.0)
    est_fiber_rtt_ms: Optional[float] = Field(default=None, ge=0.0)

    # Live grid carbon (UK National Grid API for London; physics-derived otherwise)
    carbon_intensity_gco2: Optional[float] = Field(default=None, ge=0.0)
    carbon_index: Optional[str] = None
    carbon_source: str = "grid-derived"

    # Synthetic grid voltage proxy derived from thermal load & solar surplus (per-unit)
    estimated_voltage_pu: float = Field(default=1.0, ge=0.80, le=1.20)

    # Real container / system metrics (psutil + worker /status)
    cpu_percent: float = Field(..., ge=0.0, le=100.0)
    ram_percent: float = Field(..., ge=0.0, le=100.0)
    ram_used_mb: float = Field(default=0.0, ge=0.0)
    worker_status: Literal["running", "throttled", "paused", "unreachable"] = "running"
    throttle_percent: int = Field(default=100, ge=0, le=100)
    active_jobs: int = Field(default=0, ge=0)
    total_iterations: int = Field(default=0, ge=0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)

    # Active shock flag (e.g. /api/simulate-shock)
    shock_active: bool = False
    shock_delta_c: float = 0.0
    shock_type: Optional[str] = None


class RiskForecast(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: Literal["chennai", "namakkal", "london"]
    horizon_hours: int = Field(default=6, ge=1, le=24)
    thermal_risk_6h: float = Field(..., ge=0.0, le=1.0)
    curtailment_risk_6h: float = Field(..., ge=0.0, le=1.0)
    composite_risk_6h: float = Field(..., ge=0.0, le=1.0)
    recommended_max_power_cap_pct: int = Field(..., ge=0, le=100)
    trajectory_6h: List[float] = Field(..., min_length=6, max_length=6)
    model_name: str = "PranaRiskLSTM-v1"


class ActionPlan(BaseModel):
    """
    Strictly bounded JSON decision object emitted by Nemotron 3 Ultra or the
    deterministic fallback. Free-form text is forbidden from controlling state.
    """

    model_config = ConfigDict(extra="forbid")

    action: OrchestratorAction
    source_node: Literal["chennai", "namakkal", "london"]
    target_node: Literal["chennai", "namakkal", "london"]
    job_id: Optional[str] = Field(default=None, max_length=64)
    power_cap_percent: int = Field(..., ge=0, le=100)
    expected_sla_latency_ms: float = Field(default=180.0, gt=0.0, le=5000.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=4, max_length=280)


class VerifierOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool
    status_label: Literal["APPROVED", "REJECTED -> FALLBACK"]
    reason: str
    violations: List[str] = Field(default_factory=list)
    fallback_triggered: bool
    verifier_latency_ms: float = Field(..., ge=0.0)
    next_fsm_state: FSMState


class AuditLog(BaseModel):
    model_config = ConfigDict(extra="ignore")

    audit_id: str
    created_at: datetime
    fsm_state: FSMState
    next_fsm_state: FSMState
    decision_source: Literal["nemotron-3-ultra", "rule-fallback"]
    action_plan: ActionPlan
    verifier: VerifierOutcome
    llm_latency_ms: float = Field(default=0.0, ge=0.0)
    prompt_chars: int = Field(default=0, ge=0)
    prev_hash: str
    sha256_hash: str
    snapshot_summary: Dict[str, Any] = Field(default_factory=dict)


class WorkerJob(BaseModel):
    model_config = ConfigDict(extra="ignore")

    job_id: str
    name: str
    workload_type: str
    priority: Literal["critical", "standard", "deferrable"]
    current_node: Literal["chennai", "namakkal", "london"]
    status: Literal["running", "throttled", "paused", "migrating", "queued"]
    throttle_percent: int = Field(default=100, ge=0, le=100)
    matrix_size: int = Field(default=256, ge=64, le=1024)
    sla_latency_ms: float = Field(default=250.0, gt=0.0)
    observed_latency_ms: float = Field(default=0.0, ge=0.0)
    iterations_completed: int = Field(default=0, ge=0)
    migrations_count: int = Field(default=0, ge=0)
    last_migration_reason: Optional[str] = None
    updated_at: Optional[datetime] = None


class ShockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: Literal["chennai", "namakkal", "london"] = "chennai"
    shock_type: Literal["heatwave", "curtailment", "voltage_sag", "clear"] = "heatwave"
    temperature_delta_c: float = Field(default=14.0, ge=0.0, le=35.0)
    duration_seconds: int = Field(default=90, ge=10, le=600)


class ManualJobActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "pause", "resume", "throttle", "migrate"]
    target_node: Optional[Literal["chennai", "namakkal", "london"]] = None
    throttle_percent: Optional[int] = Field(default=None, ge=0, le=100)


class LocationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    label: str = Field(default="Operator GPS", max_length=64)


class MeshSnapshot(BaseModel):
    timestamp: datetime
    tick: int = 0
    loop_tier: Literal["fast", "medium", "slow", "shock"] = "fast"
    fast_loop_ms: float = 0.0
    llm_in_flight: bool = False
    fsm_state: FSMState
    llm_enabled: bool
    nemotron_model: str
    host_cpu_percent: float
    host_ram_percent: float
    nodes: List[NodeTelemetry]
    forecasts: List[RiskForecast]
    jobs: List[WorkerJob]
    latest_audit: Optional[AuditLog] = None
    recent_audits: List[AuditLog] = Field(default_factory=list)
    active_shocks: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    local_gps: Optional[Dict[str, Any]] = None
    feed_status: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    totals: Dict[str, Any] = Field(default_factory=dict)
