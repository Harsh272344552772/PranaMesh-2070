"""
PranaMesh 2070 — Async PostgreSQL Database Layer (asyncpg).

All SQL queries are strictly parameterized ($1, $2, ...), isolated via a shared
connection pool, and include chained SHA-256 audit hash verification.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import asyncpg

from app.config import settings
from app.schemas import ActionPlan, AuditLog, FSMState, NodeTelemetry, RiskForecast, VerifierOutcome, WorkerJob

logger = logging.getLogger("pranamesh.db")

DEFAULT_SEED_JOBS: List[Dict[str, Any]] = [
    {
        "job_id": "job-vit-coastal",
        "name": "Cyclone Vision Inference",
        "workload_type": "pytorch-matmul-vision",
        "priority": "critical",
        "current_node": "chennai",
        "status": "running",
        "throttle_percent": 100,
        "matrix_size": 320,
        "sla_latency_ms": 220.0,
    },
    {
        "job_id": "job-grid-forecast",
        "name": "Load-Flow Tensor Forecast",
        "workload_type": "pytorch-lstm-batch",
        "priority": "standard",
        "current_node": "chennai",
        "status": "running",
        "throttle_percent": 100,
        "matrix_size": 256,
        "sla_latency_ms": 260.0,
    },
    {
        "job_id": "job-solar-embed",
        "name": "Solar Irradiance Embeddings",
        "workload_type": "pytorch-transformer",
        "priority": "deferrable",
        "current_node": "namakkal",
        "status": "running",
        "throttle_percent": 100,
        "matrix_size": 256,
        "sla_latency_ms": 300.0,
    },
    {
        "job_id": "job-carbon-opt",
        "name": "Dispatch Carbon Optimizer",
        "workload_type": "pytorch-matmul-lp",
        "priority": "standard",
        "current_node": "london",
        "status": "running",
        "throttle_percent": 100,
        "matrix_size": 224,
        "sla_latency_ms": 240.0,
    },
]

SCHEMA_FALLBACK_SQL = """
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE IF NOT EXISTS telemetry_logs (
    id BIGSERIAL PRIMARY KEY,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    node_id VARCHAR(32) NOT NULL,
    region_label VARCHAR(64) NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    temperature_c DOUBLE PRECISION NOT NULL,
    wind_speed_kmh DOUBLE PRECISION NOT NULL,
    shortwave_radiation_wm2 DOUBLE PRECISION NOT NULL,
    carbon_intensity_gco2 DOUBLE PRECISION,
    carbon_index VARCHAR(32),
    cpu_percent DOUBLE PRECISION NOT NULL,
    ram_percent DOUBLE PRECISION NOT NULL,
    worker_status VARCHAR(32) NOT NULL,
    active_jobs INTEGER NOT NULL DEFAULT 0,
    throttle_percent INTEGER NOT NULL DEFAULT 100,
    thermal_risk_6h DOUBLE PRECISION NOT NULL,
    curtailment_risk_6h DOUBLE PRECISION NOT NULL,
    composite_risk_6h DOUBLE PRECISION NOT NULL,
    shock_active BOOLEAN NOT NULL DEFAULT FALSE,
    weather_source VARCHAR(64) NOT NULL DEFAULT 'open-meteo',
    carbon_source VARCHAR(64) NOT NULL DEFAULT 'grid-derived'
);
CREATE TABLE IF NOT EXISTS audit_decisions (
    id BIGSERIAL PRIMARY KEY,
    audit_id UUID NOT NULL DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fsm_state VARCHAR(32) NOT NULL,
    next_fsm_state VARCHAR(32) NOT NULL,
    action VARCHAR(24) NOT NULL,
    source_node VARCHAR(32) NOT NULL,
    target_node VARCHAR(32) NOT NULL,
    job_id VARCHAR(64),
    throttle_percent INTEGER NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    decision_source VARCHAR(32) NOT NULL,
    verifier_approved BOOLEAN NOT NULL,
    fallback_triggered BOOLEAN NOT NULL,
    verifier_reason TEXT NOT NULL,
    llm_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    verifier_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    prompt_chars INTEGER NOT NULL DEFAULT 0,
    rationale TEXT NOT NULL,
    snapshot_json JSONB NOT NULL,
    action_plan_json JSONB NOT NULL,
    prev_hash CHAR(64) NOT NULL,
    sha256_hash CHAR(64) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS worker_jobs (
    job_id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    workload_type VARCHAR(64) NOT NULL,
    priority VARCHAR(16) NOT NULL,
    current_node VARCHAR(32) NOT NULL,
    status VARCHAR(24) NOT NULL,
    throttle_percent INTEGER NOT NULL DEFAULT 100,
    matrix_size INTEGER NOT NULL DEFAULT 256,
    sla_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 250.0,
    observed_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    iterations_completed BIGINT NOT NULL DEFAULT 0,
    migrations_count INTEGER NOT NULL DEFAULT 0,
    last_migration_reason TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS blockchain_blocks (
    block_index BIGSERIAL PRIMARY KEY,
    block_hash CHAR(64) NOT NULL UNIQUE,
    prev_block_hash CHAR(64) NOT NULL,
    merkle_root CHAR(64) NOT NULL,
    audit_id UUID NOT NULL,
    action VARCHAR(24) NOT NULL,
    source_node VARCHAR(32) NOT NULL,
    target_node VARCHAR(32) NOT NULL,
    carbon_saved_gco2 DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sci_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    signer_pubkey TEXT NOT NULL,
    ed25519_signature TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS web3_attestations (
    attestation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    block_index BIGINT NOT NULL,
    block_hash CHAR(64) NOT NULL,
    wallet_address VARCHAR(64),
    chain_id VARCHAR(32) NOT NULL DEFAULT 'eip155:11155111',
    carbon_saved_gco2 DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sci_gco2_per_1k_iters DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    certificate_hash CHAR(64) NOT NULL UNIQUE,
    eip712_payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS security_events (
    id BIGSERIAL PRIMARY KEY,
    event_type VARCHAR(48) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    client_ip VARCHAR(64),
    endpoint VARCHAR(128),
    detail TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


class Database:
    def __init__(self) -> None:
        self.pool: Optional[asyncpg.Pool] = None

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(
            dsn=settings.asyncpg_dsn,
            min_size=2,
            max_size=10,
            command_timeout=15,
        )
        async with self.pool.acquire() as conn:
            await conn.execute(SCHEMA_FALLBACK_SQL)
            await self._seed_jobs_if_empty(conn)
        logger.info("Connected to PostgreSQL via asyncpg pool.")

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def _seed_jobs_if_empty(self, conn: asyncpg.Connection) -> None:
        count = await conn.fetchval("SELECT COUNT(*) FROM worker_jobs")
        if count and count > 0:
            return
        for job in DEFAULT_SEED_JOBS:
            await conn.execute(
                """
                INSERT INTO worker_jobs (
                    job_id, name, workload_type, priority, current_node,
                    status, throttle_percent, matrix_size, sla_latency_ms
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (job_id) DO NOTHING
                """,
                job["job_id"],
                job["name"],
                job["workload_type"],
                job["priority"],
                job["current_node"],
                job["status"],
                job["throttle_percent"],
                job["matrix_size"],
                job["sla_latency_ms"],
            )

    async def insert_telemetry(self, tel: NodeTelemetry, forecast: RiskForecast) -> None:
        if self.pool is None:
            return
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO telemetry_logs (
                    recorded_at, node_id, region_label, latitude, longitude,
                    temperature_c, wind_speed_kmh, shortwave_radiation_wm2,
                    carbon_intensity_gco2, carbon_index, cpu_percent, ram_percent,
                    worker_status, active_jobs, throttle_percent,
                    thermal_risk_6h, curtailment_risk_6h, composite_risk_6h,
                    shock_active, weather_source, carbon_source
                )
                VALUES (
                    $1, $2, $3, $4, $5,
                    $6, $7, $8,
                    $9, $10, $11, $12,
                    $13, $14, $15,
                    $16, $17, $18,
                    $19, $20, $21
                )
                """,
                tel.timestamp,
                tel.node_id,
                tel.region_label,
                tel.latitude,
                tel.longitude,
                tel.temperature_c,
                tel.wind_speed_kmh,
                tel.shortwave_radiation_wm2,
                tel.carbon_intensity_gco2,
                tel.carbon_index,
                tel.cpu_percent,
                tel.ram_percent,
                tel.worker_status,
                tel.active_jobs,
                tel.throttle_percent,
                forecast.thermal_risk_6h,
                forecast.curtailment_risk_6h,
                forecast.composite_risk_6h,
                tel.shock_active,
                tel.weather_source,
                tel.carbon_source,
            )

    async def get_latest_audit_hash(self) -> str:
        if self.pool is None:
            return "0" * 64
        async with self.pool.acquire() as conn:
            row = await conn.fetchval(
                "SELECT sha256_hash FROM audit_decisions ORDER BY id DESC LIMIT 1"
            )
            return str(row).strip() if row else "0" * 64

    async def insert_audit(self, audit: AuditLog) -> None:
        if self.pool is None:
            return
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO audit_decisions (
                    audit_id, created_at, fsm_state, next_fsm_state,
                    action, source_node, target_node, job_id,
                    throttle_percent, confidence, decision_source,
                    verifier_approved, fallback_triggered, verifier_reason,
                    llm_latency_ms, verifier_latency_ms, prompt_chars,
                    rationale, snapshot_json, action_plan_json,
                    prev_hash, sha256_hash
                )
                VALUES (
                    $1::uuid, $2, $3, $4,
                    $5, $6, $7, $8,
                    $9, $10, $11,
                    $12, $13, $14,
                    $15, $16, $17,
                    $18, $19::jsonb, $20::jsonb,
                    $21, $22
                )
                ON CONFLICT (sha256_hash) DO NOTHING
                """,
                audit.audit_id,
                audit.created_at,
                audit.fsm_state.value,
                audit.next_fsm_state.value,
                audit.action_plan.action.value,
                audit.action_plan.source_node,
                audit.action_plan.target_node,
                audit.action_plan.job_id,
                audit.action_plan.power_cap_percent,
                audit.action_plan.confidence,
                audit.decision_source,
                audit.verifier.approved,
                audit.verifier.fallback_triggered,
                audit.verifier.reason,
                audit.llm_latency_ms,
                audit.verifier.verifier_latency_ms,
                audit.prompt_chars,
                audit.action_plan.rationale,
                json.dumps(audit.snapshot_summary),
                audit.action_plan.model_dump_json(),
                audit.prev_hash,
                audit.sha256_hash,
            )

    async def list_recent_audits(self, limit: int = 25) -> List[AuditLog]:
        if self.pool is None:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    audit_id::text, created_at, fsm_state, next_fsm_state,
                    decision_source, verifier_approved, fallback_triggered,
                    verifier_reason, llm_latency_ms, verifier_latency_ms,
                    prompt_chars, prev_hash, sha256_hash,
                    snapshot_json, action_plan_json
                FROM audit_decisions
                ORDER BY id DESC
                LIMIT $1
                """,
                limit,
            )

        audits: List[AuditLog] = []
        for r in rows:
            plan_data = json.loads(r["action_plan_json"]) if isinstance(r["action_plan_json"], str) else dict(r["action_plan_json"])
            snap_data = json.loads(r["snapshot_json"]) if isinstance(r["snapshot_json"], str) else dict(r["snapshot_json"])
            audits.append(
                AuditLog(
                    audit_id=r["audit_id"],
                    created_at=r["created_at"],
                    fsm_state=FSMState(r["fsm_state"]),
                    next_fsm_state=FSMState(r["next_fsm_state"]),
                    decision_source=r["decision_source"],
                    action_plan=ActionPlan(**plan_data),
                    verifier=VerifierOutcome(
                        approved=r["verifier_approved"],
                        status_label="APPROVED" if r["verifier_approved"] else "REJECTED -> FALLBACK",
                        reason=r["verifier_reason"],
                        violations=[] if r["verifier_approved"] else [r["verifier_reason"]],
                        fallback_triggered=r["fallback_triggered"],
                        verifier_latency_ms=float(r["verifier_latency_ms"]),
                        next_fsm_state=FSMState(r["next_fsm_state"]),
                    ),
                    llm_latency_ms=float(r["llm_latency_ms"]),
                    prompt_chars=int(r["prompt_chars"]),
                    prev_hash=str(r["prev_hash"]).strip(),
                    sha256_hash=str(r["sha256_hash"]).strip(),
                    snapshot_summary=snap_data,
                )
            )
        return audits

    async def list_jobs(self) -> List[WorkerJob]:
        if self.pool is None:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    job_id, name, workload_type, priority, current_node,
                    status, throttle_percent, matrix_size, sla_latency_ms,
                    observed_latency_ms, iterations_completed, migrations_count,
                    last_migration_reason, updated_at
                FROM worker_jobs
                ORDER BY
                    CASE priority WHEN 'critical' THEN 0 WHEN 'standard' THEN 1 ELSE 2 END,
                    job_id
                """
            )
        return [WorkerJob(**dict(r)) for r in rows]

    async def update_job_state(
        self,
        job_id: str,
        *,
        current_node: Optional[str] = None,
        status: Optional[str] = None,
        throttle_percent: Optional[int] = None,
        observed_latency_ms: Optional[float] = None,
        iterations_completed: Optional[int] = None,
        increment_migrations: bool = False,
        migration_reason: Optional[str] = None,
    ) -> None:
        if self.pool is None:
            return
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE worker_jobs
                SET
                    current_node = COALESCE($2, current_node),
                    status = COALESCE($3, status),
                    throttle_percent = COALESCE($4, throttle_percent),
                    observed_latency_ms = COALESCE($5, observed_latency_ms),
                    iterations_completed = CASE
                        WHEN $6::bigint IS NOT NULL AND $6::bigint > iterations_completed
                        THEN $6::bigint
                        ELSE iterations_completed
                    END,
                    migrations_count = migrations_count + CASE WHEN $7 THEN 1 ELSE 0 END,
                    last_migration_reason = COALESCE($8, last_migration_reason),
                    updated_at = NOW()
                WHERE job_id = $1
                """,
                job_id,
                current_node,
                status,
                throttle_percent,
                observed_latency_ms,
                iterations_completed,
                increment_migrations,
                migration_reason,
            )

    async def get_telemetry_history(self, limit_per_node: int = 24) -> List[Dict[str, Any]]:
        if self.pool is None:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH ranked AS (
                    SELECT
                        recorded_at, node_id, temperature_c, shortwave_radiation_wm2,
                        carbon_intensity_gco2, cpu_percent, thermal_risk_6h,
                        curtailment_risk_6h, composite_risk_6h, shock_active,
                        ROW_NUMBER() OVER (PARTITION BY node_id ORDER BY recorded_at DESC) AS rn
                    FROM telemetry_logs
                )
                SELECT
                    recorded_at, node_id, temperature_c, shortwave_radiation_wm2,
                    carbon_intensity_gco2, cpu_percent, thermal_risk_6h,
                    curtailment_risk_6h, composite_risk_6h, shock_active
                FROM ranked
                WHERE rn <= $1
                ORDER BY recorded_at ASC
                """,
                limit_per_node,
            )
        return [
            {
                "recorded_at": r["recorded_at"].isoformat(),
                "node_id": r["node_id"],
                "temperature_c": round(float(r["temperature_c"]), 2),
                "shortwave_radiation_wm2": round(float(r["shortwave_radiation_wm2"]), 1),
                "carbon_intensity_gco2": round(float(r["carbon_intensity_gco2"]), 1)
                if r["carbon_intensity_gco2"] is not None
                else None,
                "cpu_percent": round(float(r["cpu_percent"]), 1),
                "thermal_risk_6h": round(float(r["thermal_risk_6h"]), 3),
                "curtailment_risk_6h": round(float(r["curtailment_risk_6h"]), 3),
                "composite_risk_6h": round(float(r["composite_risk_6h"]), 3),
                "shock_active": bool(r["shock_active"]),
            }
            for r in rows
        ]

    async def get_stats(self) -> Dict[str, Any]:
        if self.pool is None:
            return {"telemetry_rows": 0, "audit_rows": 0, "total_migrations": 0}
        async with self.pool.acquire() as conn:
            telemetry_rows = await conn.fetchval("SELECT COUNT(*) FROM telemetry_logs")
            audit_rows = await conn.fetchval("SELECT COUNT(*) FROM audit_decisions")
            fallbacks = await conn.fetchval(
                "SELECT COUNT(*) FROM audit_decisions WHERE fallback_triggered = TRUE"
            )
            total_migrations = await conn.fetchval(
                "SELECT COALESCE(SUM(migrations_count), 0) FROM worker_jobs"
            )
        return {
            "telemetry_rows": int(telemetry_rows or 0),
            "audit_rows": int(audit_rows or 0),
            "fallback_count": int(fallbacks or 0),
            "total_migrations": int(total_migrations or 0),
        }

    async def get_latest_block_hash(self) -> str:
        if self.pool is None:
            return "0" * 64
        async with self.pool.acquire() as conn:
            val = await conn.fetchval(
                "SELECT block_hash FROM blockchain_blocks ORDER BY block_index DESC LIMIT 1"
            )
            return str(val).strip() if val else "0" * 64

    async def insert_block(self, block: Dict[str, Any]) -> int:
        if self.pool is None:
            return 0
        async with self.pool.acquire() as conn:
            row_id = await conn.fetchval(
                """
                INSERT INTO blockchain_blocks (
                    block_hash, prev_block_hash, merkle_root, audit_id,
                    action, source_node, target_node, carbon_saved_gco2,
                    sci_score, signer_pubkey, ed25519_signature, payload_json, created_at
                )
                VALUES ($1, $2, $3, $4::uuid, $5, $6, $7, $8, $9, $10, $11, $12::jsonb, $13)
                ON CONFLICT (block_hash) DO NOTHING
                RETURNING block_index
                """,
                block["block_hash"],
                block["prev_block_hash"],
                block["merkle_root"],
                block["audit_id"],
                block["action"],
                block["source_node"],
                block["target_node"],
                block["carbon_saved_gco2"],
                block["sci_score"],
                block["signer_pubkey"],
                block["ed25519_signature"],
                json.dumps(block["payload_json"]),
                block["created_at"],
            )
            return int(row_id or 0)

    async def list_blocks(self, limit: int = 20, ascending: bool = False) -> List[Dict[str, Any]]:
        if self.pool is None:
            return []
        order = "ASC" if ascending else "DESC"
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT
                    block_index, block_hash, prev_block_hash, merkle_root,
                    audit_id::text, action, source_node, target_node,
                    carbon_saved_gco2, sci_score, signer_pubkey, ed25519_signature,
                    payload_json, created_at
                FROM blockchain_blocks
                ORDER BY block_index {order}
                LIMIT $1
                """,
                limit,
            )
        out: List[Dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "block_index": int(r["block_index"]),
                    "block_hash": str(r["block_hash"]).strip(),
                    "prev_block_hash": str(r["prev_block_hash"]).strip(),
                    "merkle_root": str(r["merkle_root"]).strip(),
                    "audit_id": r["audit_id"],
                    "action": r["action"],
                    "source_node": r["source_node"],
                    "target_node": r["target_node"],
                    "carbon_saved_gco2": round(float(r["carbon_saved_gco2"]), 3),
                    "sci_score": round(float(r["sci_score"]), 4),
                    "signer_pubkey": r["signer_pubkey"],
                    "ed25519_signature": r["ed25519_signature"],
                    "payload_json": json.loads(r["payload_json"])
                    if isinstance(r["payload_json"], str)
                    else dict(r["payload_json"]),
                    "created_at": r["created_at"].isoformat(),
                }
            )
        return out

    async def insert_attestation(self, att: Dict[str, Any]) -> Dict[str, Any]:
        if self.pool is None:
            return att
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO web3_attestations (
                    block_index, block_hash, wallet_address, chain_id,
                    carbon_saved_gco2, sci_gco2_per_1k_iters, certificate_hash, eip712_payload_json
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
                ON CONFLICT (certificate_hash) DO UPDATE SET wallet_address = EXCLUDED.wallet_address
                RETURNING attestation_id::text, created_at
                """,
                att["block_index"],
                att["block_hash"],
                att.get("wallet_address"),
                att["chain_id"],
                att["carbon_saved_gco2"],
                att["sci_gco2_per_1k_iters"],
                att["certificate_hash"],
                json.dumps(att["eip712_payload"]),
            )
            return {
                **att,
                "attestation_id": row["attestation_id"],
                "created_at": row["created_at"].isoformat(),
            }

    async def list_attestations(self, limit: int = 15) -> List[Dict[str, Any]]:
        if self.pool is None:
            return []
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    attestation_id::text, block_index, block_hash, wallet_address,
                    chain_id, carbon_saved_gco2, sci_gco2_per_1k_iters,
                    certificate_hash, eip712_payload_json, created_at
                FROM web3_attestations
                ORDER BY created_at DESC
                LIMIT $1
                """,
                limit,
            )
        return [
            {
                "attestation_id": r["attestation_id"],
                "block_index": int(r["block_index"]),
                "block_hash": str(r["block_hash"]).strip(),
                "wallet_address": r["wallet_address"],
                "chain_id": r["chain_id"],
                "carbon_saved_gco2": round(float(r["carbon_saved_gco2"]), 3),
                "sci_gco2_per_1k_iters": round(float(r["sci_gco2_per_1k_iters"]), 4),
                "certificate_hash": str(r["certificate_hash"]).strip(),
                "eip712_payload": json.loads(r["eip712_payload_json"])
                if isinstance(r["eip712_payload_json"], str)
                else dict(r["eip712_payload_json"]),
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]

    async def insert_security_event(
        self,
        *,
        event_type: str,
        severity: str,
        detail: str,
        client_ip: str = "internal",
        endpoint: str = "",
    ) -> None:
        if self.pool is None:
            return
        safe_sev = severity if severity in ("low", "medium", "high", "critical") else "medium"
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO security_events (event_type, severity, client_ip, endpoint, detail)
                VALUES ($1, $2, $3, $4, $5)
                """,
                event_type[:48],
                safe_sev,
                client_ip[:64],
                endpoint[:128],
                detail[:400],
            )

    async def acquire_chain_lock(self, conn: asyncpg.Connection) -> bool:
        """PostgreSQL session-level advisory lock preventing chain forks across replicas."""
        return bool(await conn.fetchval("SELECT pg_try_advisory_lock(20700101)"))

    async def release_chain_lock(self, conn: asyncpg.Connection) -> None:
        await conn.execute("SELECT pg_advisory_unlock(20700101)")

    async def get_streaming_windows(self) -> Dict[str, Any]:
        """Executes RisingWave-compatible tumbling-window SQL over telemetry_logs."""
        import time

        if self.pool is None:
            return {"engine": "postgresql-risingwave-sql", "latency_ms": 0.0, "windows": [], "arbitrage": []}
        t0 = time.perf_counter()
        async with self.pool.acquire() as conn:
            win_rows = await conn.fetch(
                """
                SELECT
                    node_id,
                    date_trunc('minute', recorded_at) AS window_start,
                    COUNT(*)::int AS sample_count,
                    ROUND(AVG(temperature_c)::numeric, 2)::float AS avg_temp_c,
                    ROUND(AVG(COALESCE(carbon_intensity_gco2, 0))::numeric, 1)::float AS avg_carbon_gco2,
                    ROUND(AVG(cpu_percent)::numeric, 1)::float AS avg_cpu_pct,
                    ROUND(AVG(composite_risk_6h)::numeric, 3)::float AS avg_risk_6h,
                    SUM(CASE WHEN shock_active THEN 1 ELSE 0 END)::int AS shock_hits
                FROM telemetry_logs
                WHERE recorded_at >= NOW() - INTERVAL '30 minutes'
                GROUP BY node_id, date_trunc('minute', recorded_at)
                ORDER BY window_start DESC, node_id ASC
                LIMIT 12
                """
            )
            arb_rows = await conn.fetch(
                """
                SELECT
                    node_id,
                    ROUND((
                        0.45 * AVG(composite_risk_6h)
                        + 0.35 * (AVG(COALESCE(carbon_intensity_gco2, 250)) / 650.0)
                        + 0.20 * (AVG(cpu_percent) / 100.0)
                    )::numeric, 4)::float AS dispatch_cost_score,
                    ROUND(AVG(COALESCE(carbon_intensity_gco2, 0))::numeric, 1)::float AS avg_carbon_gco2,
                    ROUND(AVG(temperature_c)::numeric, 2)::float AS avg_temp_c,
                    COUNT(*)::int AS window_samples
                FROM telemetry_logs
                WHERE recorded_at >= NOW() - INTERVAL '15 minutes'
                GROUP BY node_id
                ORDER BY dispatch_cost_score ASC
                """
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "engine": "risingwave-compatible-sql (PG16)",
            "sql_file": "db/risingwave_views.sql",
            "latency_ms": elapsed_ms,
            "windows": [
                {
                    **dict(r),
                    "window_start": r["window_start"].isoformat(),
                }
                for r in win_rows
            ],
            "arbitrage": [dict(r) for r in arb_rows],
        }


db = Database()
