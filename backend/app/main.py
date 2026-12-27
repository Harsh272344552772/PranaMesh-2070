"""
PranaMesh 2070 — FastAPI Backend, WebSocket Server, Blockchain Ledger,
Web3 Attestations, Cybersecurity Middleware, Data Science & Open Innovation APIs.
"""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Set

import httpx
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.analytics import OPEN_INNOVATION_PLUGINS, compute_analytics, export_history_csv
from app.config import settings
from app.db import db
from app.ledger import ledger
from app.orchestrator import orchestrator
from app.realtime_engines import megaeth_client, pyth_oracle, rag_index, span_evaluator
from app.schemas import LocationUpdateRequest, ManualJobActionRequest, ShockRequest
from app.security import ZeroTrustMiddleware, security

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("pranamesh.main")


class AttestationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wallet_address: Optional[str] = Field(default=None, max_length=64)


class ConnectionManager:
    def __init__(self) -> None:
        self.active: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active.discard(ws)


ws_manager = ConnectionManager()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.connect()
    orchestrator.set_broadcast_callback(ws_manager.broadcast)
    await orchestrator.start()
    logger.info(
        "PranaMesh 2070 started | LLM=%s (%s) | Ledger=%s",
        "enabled" if settings.llm_enabled else "fallback-only",
        settings.active_model,
        ledger.signature_scheme,
    )
    yield
    await orchestrator.stop()
    await db.close()


app = FastAPI(
    title="PranaMesh 2070 — Grid-Aware AI Compute & Energy Orchestrator",
    version="2.1.0",
    description=(
        "Pure-software AI/ML, Generative AI, Blockchain, Web3, Cloud, Cybersecurity, "
        "Data Science & Open-Innovation orchestrator (zero hardware/IoT required)."
    ),
    lifespan=lifespan,
)

app.add_middleware(ZeroTrustMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Operator-Key"],
)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "fsm_state": orchestrator.fsm.state.value,
        "llm_enabled": settings.llm_enabled,
        "nemotron_model": settings.active_model,
        "ledger_scheme": ledger.signature_scheme,
        "db_connected": db.pool is not None,
    }


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics():
    """Cloud-native Prometheus metrics exposition endpoint."""
    snap = orchestrator.latest_snapshot
    lines = [
        "# HELP pranamesh_up Service availability",
        "# TYPE pranamesh_up gauge",
        "pranamesh_up 1",
    ]
    if snap is not None:
        lines += [
            "# HELP pranamesh_host_cpu_percent Backend host CPU utilization",
            "# TYPE pranamesh_host_cpu_percent gauge",
            f"pranamesh_host_cpu_percent {snap.host_cpu_percent}",
            "# HELP pranamesh_sci_score GSF Software Carbon Intensity (gCO2eq/1k iters)",
            "# TYPE pranamesh_sci_score gauge",
            f"pranamesh_sci_score {snap.totals.get('sci_score', 0.0)}",
            "# HELP pranamesh_security_blocked_total Blocked requests by zero-trust middleware",
            "# TYPE pranamesh_security_blocked_total counter",
            f"pranamesh_security_blocked_total {security.blocked_requests}",
        ]
        fc_map = {f.node_id: f for f in snap.forecasts}
        for n in snap.nodes:
            lines.append(f'pranamesh_node_temp_c{{node="{n.node_id}"}} {n.temperature_c}')
            lines.append(f'pranamesh_node_risk_6h{{node="{n.node_id}"}} {fc_map[n.node_id].composite_risk_6h}')
            lines.append(f'pranamesh_node_carbon_gco2{{node="{n.node_id}"}} {n.carbon_intensity_gco2 or 0.0}')
            lines.append(f'pranamesh_node_cpu_percent{{node="{n.node_id}"}} {n.cpu_percent}')
    return "\n".join(lines) + "\n"


@app.get("/api/state")
async def get_state():
    if orchestrator.latest_snapshot is None:
        snap = await orchestrator.run_cycle(force_external=True)
        return snap.model_dump(mode="json")
    return orchestrator.latest_snapshot.model_dump(mode="json")


@app.get("/api/telemetry/history")
async def get_telemetry_history(limit_per_node: int = Query(default=24, ge=5, le=120)):
    return {"history": await db.get_telemetry_history(limit_per_node=limit_per_node)}


@app.get("/api/audits")
async def get_audits(limit: int = Query(default=30, ge=1, le=200)):
    audits = await db.list_recent_audits(limit=limit)
    return {"audits": [a.model_dump(mode="json") for a in audits]}


@app.get("/api/jobs")
async def get_jobs():
    jobs = await db.list_jobs()
    return {"jobs": [j.model_dump(mode="json") for j in jobs]}


@app.post("/api/jobs/{job_id}/action")
async def job_action(job_id: str, req: ManualJobActionRequest):
    try:
        snap = await orchestrator.manual_job_action(job_id, req)
        return snap.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/simulate-shock")
async def simulate_shock(
    req: Optional[ShockRequest] = None,
    enable: Optional[bool] = Query(default=None),
):
    """Accepts either full ShockRequest JSON or ?enable=true|false (+10C Chennai spike)."""
    if req is None:
        is_on = True if enable is None else enable
        req = ShockRequest(
            node_id="chennai",
            shock_type="heatwave" if is_on else "clear",
            temperature_delta_c=10.0 if is_on else 0.0,
            duration_seconds=90,
        )
    snap = await orchestrator.trigger_shock(req)
    return snap.model_dump(mode="json")


@app.post("/api/orchestrate-now")
async def orchestrate_now():
    snap = await orchestrator.run_cycle(force_external=True)
    return snap.model_dump(mode="json")


@app.post("/api/location")
async def update_operator_location(req: LocationUpdateRequest):
    gps = await orchestrator.update_location(req)
    return {"local_gps": gps}


@app.get("/api/location")
async def get_operator_location():
    return {"local_gps": orchestrator.ingestor.get_local_gps()}


@app.get("/api/feeds/status")
async def get_live_feed_status():
    return {"feeds": orchestrator.ingestor.get_feed_status()}


# ---------------------------------------------------------------------------
# RisingWave SQL, Streaming RAG, Pyth Oracle, MegaETH & Online LLM Evals
# ---------------------------------------------------------------------------
@app.get("/api/streaming/windows")
async def get_streaming_windows():
    return await db.get_streaming_windows()


@app.get("/api/rag/search")
async def rag_search(q: str = Query(default="chennai heatwave migrate london", max_length=160)):
    return rag_index.search(q, top_k=4)


@app.get("/api/oracles/pyth")
async def get_pyth_oracle():
    return pyth_oracle.get()


@app.get("/api/megaeth/status")
async def get_megaeth_status():
    return megaeth_client.summary()


@app.post("/api/megaeth/settle")
async def settle_megaeth_receipt():
    blocks = await db.list_blocks(limit=1, ascending=False)
    if not blocks:
        raise HTTPException(status_code=400, detail="No Merkle blocks available for settlement.")
    latest = blocks[0]
    pyth = pyth_oracle.get()
    gbp_usd = pyth.get("prices", {}).get("GBP/USD", {}).get("price")
    history = await db.get_telemetry_history(limit_per_node=20)
    carbon_saved = max(
        float(latest["carbon_saved_gco2"]),
        float(compute_analytics(history)["carbon_impact"]["carbon_saved_gco2_kwh"]),
    )
    receipt = megaeth_client.create_settlement_receipt(
        block_index=latest["block_index"],
        merkle_block_hash=latest["block_hash"],
        carbon_saved_gco2=carbon_saved,
        pyth_gbp_usd=gbp_usd,
    )
    return receipt


@app.get("/api/evals/spans")
async def get_online_eval_spans():
    return span_evaluator.summary()


# ---------------------------------------------------------------------------
# Blockchain & Web3 Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/blockchain/blocks")
async def get_blocks(limit: int = Query(default=15, ge=1, le=100)):
    blocks = await db.list_blocks(limit=limit, ascending=False)
    attestations = await db.list_attestations(limit=10)
    return {
        "scheme": ledger.signature_scheme,
        "chain_id": ledger.chain_id,
        "signer_pubkey": ledger.pubkey_b64,
        "blocks": blocks,
        "attestations": attestations,
    }


@app.get("/api/blockchain/verify")
async def verify_blockchain():
    blocks = await db.list_blocks(limit=500, ascending=True)
    valid, report = ledger.verify_chain(blocks)
    if valid:
        security.verified_signatures += report["verified_blocks"]
    else:
        security.record_event(
            "ledger_tamper_detected",
            "critical",
            f"Chain verification failed: {report['errors'][:1]}",
            endpoint="/api/blockchain/verify",
        )
    return report


@app.post("/api/web3/attest")
async def create_web3_attestation(req: AttestationRequest):
    blocks = await db.list_blocks(limit=1, ascending=False)
    if not blocks:
        raise HTTPException(status_code=400, detail="No blockchain blocks minted yet.")
    latest = blocks[0]
    history = await db.get_telemetry_history(limit_per_node=20)
    analytics = compute_analytics(history)
    carbon_saved = max(
        float(latest["carbon_saved_gco2"]),
        float(analytics["carbon_impact"]["carbon_saved_gco2_kwh"]),
    )
    att = ledger.build_eip712_attestation(
        block_index=latest["block_index"],
        block_hash=latest["block_hash"],
        carbon_saved_gco2=carbon_saved,
        sci_score=float(latest["sci_score"]),
        wallet_address=security.sanitize_prompt_text(req.wallet_address, 64)
        if req.wallet_address
        else None,
    )
    stored = await db.insert_attestation(att)
    return stored


# ---------------------------------------------------------------------------
# Data Science, GenAI Briefing, Cybersecurity & Open Innovation Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/analytics")
async def get_analytics():
    history = await db.get_telemetry_history(limit_per_node=40)
    return compute_analytics(history)


@app.get("/api/briefing")
async def get_genai_briefing():
    history = await db.get_telemetry_history(limit_per_node=30)
    analytics = compute_analytics(history)
    snap_summary = (
        orchestrator.latest_snapshot.latest_audit.snapshot_summary
        if orchestrator.latest_snapshot and orchestrator.latest_snapshot.latest_audit
        else {"fsm": orchestrator.fsm.state.value, "nodes": {}}
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        return await orchestrator.agent.generate_executive_briefing(client, snap_summary, analytics)


@app.get("/api/security")
async def get_security_status():
    return security.summary()


@app.get("/api/plugins")
async def get_open_innovation_plugins():
    return {
        "license": "Apache-2.0",
        "open_data_license": "CC-BY-4.0",
        "sci_standard": "ISO/IEC 21031:2024 (Green Software Foundation SCI)",
        "iot_hardware_required": False,
        "plugins": OPEN_INNOVATION_PLUGINS,
    }


@app.get("/api/open-data/export")
async def export_open_data(format: str = Query(default="json", pattern="^(json|csv)$")):
    history = await db.get_telemetry_history(limit_per_node=60)
    if format == "csv":
        return PlainTextResponse(
            content=export_history_csv(history),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="pranamesh-open-telemetry.csv"'},
        )
    return {
        "license": "CC-BY-4.0",
        "source": "PranaMesh 2070 (Open-Meteo + UK National Grid Carbon API + psutil)",
        "count": len(history),
        "records": history,
    }


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket):
    await ws_manager.connect(ws)
    try:
        if orchestrator.latest_snapshot is not None:
            await ws.send_json(orchestrator.latest_snapshot.model_dump(mode="json"))
        while True:
            raw = await ws.receive_text()
            text = raw.strip()
            if text.lower() == "refresh":
                snap = await orchestrator.run_cycle(force_external=False)
                await ws.send_json(snap.model_dump(mode="json"))
                continue
            try:
                msg = json.loads(text)
                if isinstance(msg, dict) and msg.get("type") == "ping":
                    await ws.send_json(
                        {
                            "type": "pong",
                            "ts": msg.get("ts"),
                            "tick": orchestrator.tick,
                            "fast_loop_ms": orchestrator.last_fast_loop_ms,
                        }
                    )
            except Exception:
                pass
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception:
        ws_manager.disconnect(ws)
