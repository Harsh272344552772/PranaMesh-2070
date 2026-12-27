-- PranaMesh 2070 - PostgreSQL 16 Schema
-- Tables: telemetry_logs, audit_decisions, worker_jobs

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Live telemetry & PyTorch 6h risk forecasts per regional node
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS telemetry_logs (
    id                      BIGSERIAL PRIMARY KEY,
    recorded_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    node_id                 VARCHAR(32) NOT NULL,
    region_label            VARCHAR(64) NOT NULL,
    latitude                DOUBLE PRECISION NOT NULL,
    longitude               DOUBLE PRECISION NOT NULL,
    temperature_c           DOUBLE PRECISION NOT NULL,
    wind_speed_kmh          DOUBLE PRECISION NOT NULL,
    shortwave_radiation_wm2 DOUBLE PRECISION NOT NULL,
    carbon_intensity_gco2   DOUBLE PRECISION,
    carbon_index            VARCHAR(32),
    cpu_percent             DOUBLE PRECISION NOT NULL,
    ram_percent             DOUBLE PRECISION NOT NULL,
    worker_status           VARCHAR(32) NOT NULL,
    active_jobs             INTEGER NOT NULL DEFAULT 0,
    throttle_percent        INTEGER NOT NULL DEFAULT 100,
    thermal_risk_6h         DOUBLE PRECISION NOT NULL CHECK (thermal_risk_6h BETWEEN 0.0 AND 1.0),
    curtailment_risk_6h     DOUBLE PRECISION NOT NULL CHECK (curtailment_risk_6h BETWEEN 0.0 AND 1.0),
    composite_risk_6h       DOUBLE PRECISION NOT NULL CHECK (composite_risk_6h BETWEEN 0.0 AND 1.0),
    shock_active            BOOLEAN NOT NULL DEFAULT FALSE,
    weather_source          VARCHAR(64) NOT NULL DEFAULT 'open-meteo',
    carbon_source           VARCHAR(64) NOT NULL DEFAULT 'grid-derived'
);

CREATE INDEX IF NOT EXISTS idx_telemetry_logs_node_time
    ON telemetry_logs (node_id, recorded_at DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_logs_time
    ON telemetry_logs (recorded_at DESC);

-- ---------------------------------------------------------------------------
-- 2. Chained SHA-256 audit log of Nemotron 3 Ultra + FSM verifier decisions
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_decisions (
    id                      BIGSERIAL PRIMARY KEY,
    audit_id                UUID NOT NULL DEFAULT gen_random_uuid(),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fsm_state               VARCHAR(32) NOT NULL,
    next_fsm_state          VARCHAR(32) NOT NULL,
    action                  VARCHAR(24) NOT NULL CHECK (action IN ('HOLD', 'THROTTLE', 'PAUSE', 'RESUME', 'MIGRATE')),
    source_node             VARCHAR(32) NOT NULL,
    target_node             VARCHAR(32) NOT NULL,
    job_id                  VARCHAR(64),
    throttle_percent        INTEGER NOT NULL CHECK (throttle_percent BETWEEN 0 AND 100),
    confidence              DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0.0 AND 1.0),
    decision_source         VARCHAR(32) NOT NULL, -- nemotron-3-ultra | rule-fallback
    verifier_approved       BOOLEAN NOT NULL,
    fallback_triggered      BOOLEAN NOT NULL,
    verifier_reason         TEXT NOT NULL,
    llm_latency_ms          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    verifier_latency_ms     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    prompt_chars            INTEGER NOT NULL DEFAULT 0,
    rationale               TEXT NOT NULL,
    snapshot_json           JSONB NOT NULL,
    action_plan_json        JSONB NOT NULL,
    prev_hash               CHAR(64) NOT NULL,
    sha256_hash             CHAR(64) NOT NULL UNIQUE
);

CREATE INDEX IF NOT EXISTS idx_audit_decisions_time
    ON audit_decisions (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_decisions_node
    ON audit_decisions (source_node, created_at DESC);

-- ---------------------------------------------------------------------------
-- 3. Distributed software compute jobs running across worker containers
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS worker_jobs (
    job_id                  VARCHAR(64) PRIMARY KEY,
    name                    VARCHAR(128) NOT NULL,
    workload_type           VARCHAR(64) NOT NULL,
    priority                VARCHAR(16) NOT NULL CHECK (priority IN ('critical', 'standard', 'deferrable')),
    current_node            VARCHAR(32) NOT NULL,
    status                  VARCHAR(24) NOT NULL CHECK (status IN ('running', 'throttled', 'paused', 'migrating', 'queued')),
    throttle_percent        INTEGER NOT NULL DEFAULT 100 CHECK (throttle_percent BETWEEN 0 AND 100),
    matrix_size             INTEGER NOT NULL DEFAULT 256,
    sla_latency_ms          DOUBLE PRECISION NOT NULL DEFAULT 250.0,
    observed_latency_ms     DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    iterations_completed    BIGINT NOT NULL DEFAULT 0,
    migrations_count        INTEGER NOT NULL DEFAULT 0,
    last_migration_reason   TEXT,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_worker_jobs_node_status
    ON worker_jobs (current_node, status);

-- ---------------------------------------------------------------------------
-- 4. Blockchain — Verifiable Merkle-Tree + Ed25519-Signed Ledger Blocks
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS blockchain_blocks (
    block_index             BIGSERIAL PRIMARY KEY,
    block_hash              CHAR(64) NOT NULL UNIQUE,
    prev_block_hash         CHAR(64) NOT NULL,
    merkle_root             CHAR(64) NOT NULL,
    audit_id                UUID NOT NULL,
    action                  VARCHAR(24) NOT NULL,
    source_node             VARCHAR(32) NOT NULL,
    target_node             VARCHAR(32) NOT NULL,
    carbon_saved_gco2       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sci_score               DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    signer_pubkey           TEXT NOT NULL,
    ed25519_signature       TEXT NOT NULL,
    payload_json            JSONB NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_blockchain_blocks_audit
    ON blockchain_blocks (audit_id);

-- ---------------------------------------------------------------------------
-- 5. Web3 — Green Compute & Carbon Attestation Certificates (Wallet-Linked)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS web3_attestations (
    attestation_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    block_index             BIGINT NOT NULL,
    block_hash              CHAR(64) NOT NULL,
    wallet_address          VARCHAR(64),
    chain_id                VARCHAR(32) NOT NULL DEFAULT 'eip155:11155111',
    carbon_saved_gco2       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    sci_gco2_per_1k_iters   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    certificate_hash        CHAR(64) NOT NULL UNIQUE,
    eip712_payload_json     JSONB NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- 6. Cybersecurity — Rate-limit, Injection & Integrity Events
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS security_events (
    id                      BIGSERIAL PRIMARY KEY,
    event_type              VARCHAR(48) NOT NULL,
    severity                VARCHAR(16) NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    client_ip               VARCHAR(64),
    endpoint                VARCHAR(128),
    detail                  TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_security_events_time
    ON security_events (created_at DESC);
