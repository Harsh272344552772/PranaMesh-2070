"""
PranaMesh 2070 — Typed Configuration (Pydantic BaseSettings).
Supports both NEMOTRON_MODEL and legacy NVIDIA_MODEL environment variables,
and normalizes DATABASE_URL for asyncpg.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True)
class RegionSpec:
    node_id: str
    region_label: str
    country: str
    latitude: float
    longitude: float
    has_uk_carbon_api: bool
    env_url_field: str


REGIONS: Dict[str, RegionSpec] = {
    "chennai": RegionSpec(
        node_id="chennai",
        region_label="Chennai, IN",
        country="India",
        latitude=13.0827,
        longitude=80.2707,
        has_uk_carbon_api=False,
        env_url_field="worker_chennai_url",
    ),
    "namakkal": RegionSpec(
        node_id="namakkal",
        region_label="Namakkal, IN",
        country="India",
        latitude=11.2189,
        longitude=78.1674,
        has_uk_carbon_api=False,
        env_url_field="worker_namakkal_url",
    ),
    "london": RegionSpec(
        node_id="london",
        region_label="London, UK",
        country="United Kingdom",
        latitude=51.5074,
        longitude=-0.1278,
        has_uk_carbon_api=True,
        env_url_field="worker_london_url",
    ),
}

REGION_ORDER: List[str] = ["chennai", "namakkal", "london"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Nemotron 3 Ultra (OpenAI-compatible endpoint)
    nvidia_api_key: str = Field(default="")
    nemotron_model: str = Field(default="nvidia/nemotron-3-ultra-550b-a55b")
    nvidia_model: str = Field(default="")
    nvidia_base_url: str = Field(default="https://integrate.api.nvidia.com/v1")
    nemotron_timeout_seconds: float = Field(default=8.0, ge=1.0, le=30.0)

    # PostgreSQL (normalized to postgresql:// for asyncpg)
    database_url: str = Field(
        default="postgresql://pranamesh:pranamesh_pass@db:5432/pranamesh_db"
    )

    # Worker micro-services
    worker_chennai_url: str = Field(default="http://worker-chennai:8100")
    worker_namakkal_url: str = Field(default="http://worker-namakkal:8100")
    worker_london_url: str = Field(default="http://worker-london:8100")

    # Polling & orchestration intervals
    orchestration_interval_seconds: float = Field(default=6.0, ge=2.0, le=60.0)
    external_poll_interval_seconds: float = Field(default=30.0, ge=10.0, le=300.0)

    # Deterministic physics guardrails
    max_thermal_temp_c: float = Field(default=40.0)
    max_composite_risk: float = Field(default=0.72, ge=0.1, le=1.0)
    critical_composite_risk: float = Field(default=0.85, ge=0.2, le=1.0)
    max_sla_latency_ms: float = Field(default=300.0, ge=50.0, le=5000.0)
    min_voltage_pu: float = Field(default=0.94, ge=0.85, le=1.0)
    max_voltage_pu: float = Field(default=1.06, ge=1.0, le=1.15)
    fallback_deadline_ms: float = Field(default=50.0)

    # Shock simulator defaults
    heatwave_spike_c: float = Field(default=12.0, ge=1.0, le=30.0)

    # CORS allowed origins (comma-separated)
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")

    @computed_field
    @property
    def cors_origin_list(self) -> List[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["http://localhost:3000"]

    @computed_field
    @property
    def active_model(self) -> str:
        return (self.nvidia_model or self.nemotron_model).strip()

    @computed_field
    @property
    def asyncpg_dsn(self) -> str:
        dsn = self.database_url.strip()
        for prefix in ("postgresql+psycopg2://", "postgresql+asyncpg://", "postgres://"):
            if dsn.startswith(prefix):
                return "postgresql://" + dsn[len(prefix) :]
        return dsn

    @computed_field
    @property
    def llm_enabled(self) -> bool:
        key = self.nvidia_api_key.strip()
        return bool(key) and "your_nvidia_api_key" not in key.lower()

    def worker_url(self, node_id: str) -> str:
        spec = REGIONS.get(node_id)
        if spec is None:
            raise ValueError(f"Unknown node_id: {node_id}")
        return getattr(self, spec.env_url_field).rstrip("/")


settings = Settings()
