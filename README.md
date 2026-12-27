# PranaMesh 2070 — Grid-Aware AI Compute & Energy Orchestrator

> HackIndia Chennai Overdrive 2027 · Artificial Intelligence & AI Agents Track

PranaMesh 2070 is a 100% pure-software, real-time **Grid-Aware AI Compute & Energy Orchestrator** (zero hardware or IoT sensors required). It combines live weather/solar telemetry, UK grid carbon intensity, real container CPU/RAM metrics, a PyTorch 6-hour risk forecaster, and **Nemotron 3 Ultra** wrapped inside a deterministic Python Finite-State Machine (FSM) with a `<50ms` rule-based fallback and chained SHA-256 PostgreSQL audit logging.

---

## Architecture

```text
Open-Meteo API (Chennai, Namakkal, London) ──┐
UK National Grid Carbon API (London)       ──┼──▶ TelemetryIngestor (async httpx + psutil)
3x FastAPI PyTorch Workers (/status)       ──┘              │
                                                            ▼
                                               PranaRiskLSTM-v1 (PyTorch 6h risk)
                                                            │
                                                            ▼
                                         Compact Fixed-Size JSON Snapshot
                                                            │
                                                            ▼
                                        Nemotron 3 Ultra (OpenAI-compatible)
                                          Strict Pydantic v2 ActionPlan
                                                            │
                                                            ▼
                                        Deterministic FSM & Physics Verifier
                                  (thermal / voltage / risk / SLA / <50ms fallback)
                                             │                          │
                                             ▼                          ▼
                             HTTP Dispatch to Workers       PostgreSQL 16 (asyncpg)
                       (start / pause / throttle / migrate) (chained SHA-256 audit)
                                             │
                                             ▼
                                   WebSocket /ws/live
                                             │
                                             ▼
                               React + Vite + Recharts UI
```

---

## Repository Structure

```text
pranamesh-2070/
├── docker-compose.yml
├── .env.example
├── .agents/
│   └── agents/
│       └── pranamesh-orchestrator.md  # Custom orchestration agent definition
├── db/
│   └── init.sql                       # PostgreSQL schema: telemetry_logs, audit_decisions, worker_jobs
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── main.py                    # FastAPI app, lifespan, /ws/live, /api/simulate-shock
│       ├── config.py                  # Pydantic BaseSettings
│       ├── db.py                      # asyncpg pool & parameterized SQL queries
│       ├── schemas.py                 # Strict Pydantic v2 models
│       ├── ingestion.py               # Open-Meteo, UK Carbon API, psutil & worker poller
│       ├── dl_predictor.py            # PyTorch PranaRiskLSTM-v1 6h risk forecaster
│       ├── nemotron_agent.py          # Nemotron 3 Ultra client (compact JSON snapshot)
│       ├── fsm_verifier.py            # Deterministic FSM + Physics Verifier + <50ms fallback
│       └── orchestrator.py            # Real-time orchestration loop & worker dispatch
├── workers/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── worker.py                      # FastAPI micro-worker running real PyTorch tensor jobs
└── frontend/
    ├── Dockerfile
    ├── package.json
    └── src/                           # "2070 Command Center" React + Tailwind + Recharts UI
```

---

## Quick Start (Single Command)

1. Copy `.env.example` to `.env` (optional: add `NVIDIA_API_KEY` from [build.nvidia.com](https://build.nvidia.com/) to enable live Nemotron 3 Ultra reasoning; leaving it blank runs cleanly on the deterministic `<50ms` physics fallback).

   ```bash
   cp .env.example .env
   ```

2. Boot the entire stack:

   ```bash
   docker compose up --build
   ```

3. Open the services:
   - **2070 Command Center UI:** `http://localhost:3000`
   - **Backend API & Docs:** `http://localhost:8000/docs`
   - **Live WebSocket Stream:** `ws://localhost:8000/ws/live`
   - **Workers:** `http://localhost:8101/status` (Chennai), `8102` (Namakkal), `8103` (London)

---

## Key API Endpoints

| Method | Endpoint | Purpose |
| ------ | -------- | ------- |
| `GET` | `/health` | Service health, FSM state, LLM & DB status |
| `GET` | `/api/state` | Latest complete mesh snapshot |
| `GET` | `/api/telemetry/history` | Recent PostgreSQL telemetry rows per node |
| `GET` | `/api/audits` | Chained SHA-256 audit decision log |
| `GET` | `/api/jobs` | Active containerized PyTorch workloads |
| `POST` | `/api/jobs/{job_id}/action` | Manual `start`, `pause`, `resume`, `throttle`, or `migrate` |
| `POST` | `/api/simulate-shock` | Inject `heatwave`, `curtailment`, `voltage_sag`, or `clear` |
| `POST` | `/api/orchestrate-now` | Force immediate live API poll & orchestration cycle |
| `WS` | `/ws/live` | Native WebSocket stream of live mesh snapshots |

---

## Non-Negotiable Engineering Guardrails

1. **Zero Mocked APIs & Zero IoT Hardware:** 100% pure software using Open-Meteo (`api.open-meteo.com`), UK National Grid Carbon Intensity (`api.carbonintensity.org.uk`), and real `psutil` / container telemetry.
2. **Deterministic Boundary Control:** Nemotron 3 Ultra only emits strict Pydantic v2 `ActionPlan` JSON (`extra="forbid"`). Free-form text cannot control system state.
3. **Physics Verifier & `<50ms` Fallback:** Every action is checked against thermal cap (`40°C`), composite risk (`0.72`), bus voltage (`0.94–1.06 pu`), and SLA latency (`300ms`). Any violation or LLM timeout triggers the deterministic load-shedder in `<50ms`.
4. **Compact Context:** Prompts contain only a fixed-size JSON state snapshot (zero unbounded chat history).
5. **Chained SHA-256 + Merkle Blockchain Audit:** Every transition is persisted to PostgreSQL via parameterized `asyncpg` SQL with `prev_hash` → `sha256_hash`, binary Merkle root, and Ed25519 signature.

---

## Technology Coverage (IoT Explicitly Excluded)

| Domain | Implementation |
| ------ | -------------- |
| **AI/ML** | PyTorch `PranaRiskLSTM-v1` 6-hour thermal & curtailment forecaster (`backend/app/dl_predictor.py`) |
| **Generative AI** | Nemotron 3 Ultra structured `ActionPlan` reasoning + executive briefing (`/api/briefing`) |
| **Blockchain** | Binary SHA-256 Merkle-tree blocks with Ed25519 signatures & live chain tamper verifier (`/api/blockchain/verify`) |
| **Web3** | MetaMask / EIP-1193 wallet connect + EIP-712 Green Compute Attestation minting (`/api/web3/attest`) |
| **Cloud** | Docker Compose, Kubernetes Deployment + HPA (`cloud/k8s/pranamesh.yaml`), GitHub Actions CI (`.github/workflows/ci.yml`), Prometheus `/metrics` |
| **Cybersecurity** | Zero-Trust middleware, rate limiting, optional constant-time `X-Operator-Key`, prompt-injection sanitizer, strict security headers (`/api/security`) |
| **Data Science** | Rolling stats, z-score anomaly detection, Pearson correlations, carbon-avoided baseline model (`/api/analytics`) |
| **Open Innovation** | ISO/IEC 21031 GSF SCI score, CC-BY-4.0 open-data CSV/JSON export (`/api/open-data/export`), extensible plugin registry (`/api/plugins`) |
| **IoT** | **Intentionally excluded** — 100% pure-software, zero hardware or physical sensors required |






































if the repository cant works i have uploaded zip file too named  as pranmesh 2070.zip  it contains all the software files so used above instruction to install it.
