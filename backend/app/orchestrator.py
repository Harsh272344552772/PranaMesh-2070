"""
PranaMesh 2070 — True Multi-Rate Real-Time Compute-Grid Orchestration Loop.

Decouples fast safety loops from slow external I/O so an LLM or API never blocks:
  - Fast Loop (every 2.0s): psutil + 3 worker /status polls, deterministic physics
    guardrail check (<50ms), WebSocket /ws/live broadcast with monotonic tick & latency.
  - Medium Loop (every 20s / tick % 10 == 0, non-blocking): Open-Meteo weather/solar
    (+ optional dynamic browser GPS coordinates), PranaRiskLSTM-v1 forecast, PostgreSQL log.
  - Slow / Event-Driven Loop (every 60s / tick % 30 == 0, or on shock/risk breach,
    non-blocking): UK National Grid Carbon API, Nemotron 3 Ultra structured ActionPlan
    (with <50ms deterministic fallback), worker dispatch, SHA-256 audit & Ed25519 Merkle block.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Dict, List, Optional

import httpx

from app.analytics import compute_sci_score
from app.config import settings
from app.db import db
from app.dl_predictor import RiskForecaster
from app.fsm_verifier import DeterministicFSMVerifier
from app.ingestion import TelemetryIngestor
from app.ledger import ledger
from app.nemotron_agent import NemotronAgent
from app.realtime_engines import megaeth_client, pyth_oracle, rag_index, span_evaluator
from app.schemas import (
    ActionPlan,
    AuditLog,
    LocationUpdateRequest,
    ManualJobActionRequest,
    MeshSnapshot,
    NodeTelemetry,
    OrchestratorAction,
    RiskForecast,
    ShockRequest,
    WorkerJob,
)

logger = logging.getLogger("pranamesh.orchestrator")

FAST_LOOP_SECONDS = 2.0
MEDIUM_LOOP_EVERY_TICKS = 10   # 20s
SLOW_LOOP_EVERY_TICKS = 30     # 60s


class MeshOrchestrator:
    def __init__(self) -> None:
        self.ingestor = TelemetryIngestor()
        self.forecaster = RiskForecaster()
        self.agent = NemotronAgent()
        self.fsm = DeterministicFSMVerifier()
        self._client: Optional[httpx.AsyncClient] = None
        self._loop_task: Optional[asyncio.Task[None]] = None
        self._slow_task: Optional[asyncio.Task[None]] = None
        self._running = False
        self._cycle_lock = asyncio.Lock()
        self._broadcast_cb: Optional[Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]] = None
        self.latest_snapshot: Optional[MeshSnapshot] = None
        self.tick: int = 0
        self.last_fast_loop_ms: float = 0.0
        self._last_forecasts: Dict[str, RiskForecast] = {}
        self._last_audits: List[AuditLog] = []
        self._last_stats: Dict[str, Any] = {}
        self._last_block_info: Dict[str, Any] = {"index": 0, "hash": "0" * 16}

    def set_broadcast_callback(
        self, cb: Callable[[Dict[str, Any]], Coroutine[Any, Any, None]]
    ) -> None:
        self._broadcast_cb = cb

    async def start(self) -> None:
        self._client = httpx.AsyncClient(timeout=10.0)
        self._running = True
        # Launch priming + continuous 2s loop in the background so /health responds immediately
        self._loop_task = asyncio.create_task(self._bootstrap_and_loop(), name="pranamesh-fast-loop")

    async def _bootstrap_and_loop(self) -> None:
        assert self._client is not None
        try:
            await self._sync_jobs_to_workers()
            await self.ingestor.refresh_ip_geo_if_needed(self._client)
            await asyncio.gather(
                self.ingestor.refresh_weather_all(self._client),
                self.ingestor.refresh_carbon(self._client),
                pyth_oracle.refresh(self._client),
                megaeth_client.probe(self._client),
                return_exceptions=True,
            )
            await self.run_slow_orchestration(force_external=False, trigger_tier="slow")
        except Exception as exc:
            logger.warning("Initial bootstrap cycle warning: %s", exc)
        await self._realtime_loop()

    async def stop(self) -> None:
        self._running = False
        for t in (self._loop_task, self._slow_task):
            if t and not t.done():
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _realtime_loop(self) -> None:
        """Continuous 2-second heartbeat loop with non-blocking medium/slow tasks."""
        while self._running:
            t_start = time.perf_counter()
            self.tick += 1
            tier = "fast"

            try:
                assert self._client is not None

                # Medium loop: every 20s refresh Open-Meteo weather/solar + LSTM
                if self.tick % MEDIUM_LOOP_EVERY_TICKS == 0:
                    tier = "medium"
                    asyncio.create_task(self._run_medium_refresh())

                # Slow / event-driven loop: every 60s refresh UK carbon + Nemotron
                if self.tick % SLOW_LOOP_EVERY_TICKS == 0:
                    tier = "slow"
                    self._schedule_slow_orchestration("slow")

                # Fast loop: 2s compute metrics, physics bounds check, WS push
                snap = await self._run_fast_tick(tier=tier)

                # Event-driven Nemotron trigger if risk breaches guardrails
                max_risk = float(snap.totals.get("max_risk_6h", 0.0))
                if (max_risk >= settings.max_composite_risk or snap.active_shocks) and not self._is_slow_running():
                    if self.tick % 5 == 0:  # Cooldown to avoid hammering LLM every 2s
                        self._schedule_slow_orchestration("shock" if snap.active_shocks else "slow")

            except Exception as exc:
                logger.exception("Fast real-time tick #%d error: %s", self.tick, exc)

            elapsed = time.perf_counter() - t_start
            self.last_fast_loop_ms = round(elapsed * 1000.0, 2)
            sleep_for = max(0.2, FAST_LOOP_SECONDS - elapsed)
            await asyncio.sleep(sleep_for)

    def _is_slow_running(self) -> bool:
        return self._slow_task is not None and not self._slow_task.done()

    def _schedule_slow_orchestration(self, tier: str) -> None:
        if self._is_slow_running():
            return
        self._slow_task = asyncio.create_task(
            self.run_slow_orchestration(force_external=False, trigger_tier=tier),
            name=f"pranamesh-slow-{tier}",
        )

    async def _run_medium_refresh(self) -> None:
        if self._client is None:
            return
        try:
            await self.ingestor.refresh_weather_all(self._client)
            nodes, _, _, _ = await self.ingestor.collect_all(self._client, force_external=False)
            for n in nodes:
                fc = self.forecaster.predict(n)
                self._last_forecasts[n.node_id] = fc
                await db.insert_telemetry(n, fc)
        except Exception as exc:
            logger.debug("Medium weather/LSTM loop warning: %s", exc)

    async def _run_fast_tick(self, tier: str = "fast") -> MeshSnapshot:
        """Non-blocking 2s tick: reads psutil + worker statuses + cached weather/carbon/audits."""
        assert self._client is not None
        t0 = time.perf_counter()

        nodes, worker_jobs_map, host_cpu, host_ram = await self.ingestor.collect_all(
            self._client, force_external=False
        )
        jobs = await db.list_jobs()
        db_job_map = {j.job_id: j for j in jobs}

        # Merge live worker iteration counts/latencies in memory for instant streaming
        for nid, wjobs in worker_jobs_map.items():
            for wj in wjobs:
                jid = wj.get("job_id")
                if jid in db_job_map:
                    db_job_map[jid].observed_latency_ms = float(wj.get("observed_latency_ms", 0.0))
                    db_job_map[jid].iterations_completed = max(
                        db_job_map[jid].iterations_completed,
                        int(wj.get("iterations_completed", 0)),
                    )

        forecasts: List[RiskForecast] = []
        for n in nodes:
            fc = self.forecaster.predict(n)
            self._last_forecasts[n.node_id] = fc
            forecasts.append(fc)

        avg_carbon_val = sum((n.carbon_intensity_gco2 or 0.0) for n in nodes) / max(1, len(nodes))
        avg_cpu = sum(n.cpu_percent for n in nodes) / max(1, len(nodes))
        active_jobs_total = sum(1 for j in jobs if j.status in ("running", "throttled"))
        total_iterations = sum(j.iterations_completed for j in jobs)
        sci_score = compute_sci_score(avg_cpu, avg_carbon_val, active_jobs_total)

        fast_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.last_fast_loop_ms = fast_ms

        snapshot = MeshSnapshot(
            timestamp=datetime.now(timezone.utc),
            tick=self.tick,
            loop_tier=tier,  # type: ignore[arg-type]
            fast_loop_ms=fast_ms,
            llm_in_flight=self._is_slow_running(),
            fsm_state=self.fsm.state,
            llm_enabled=settings.llm_enabled,
            nemotron_model=settings.active_model,
            host_cpu_percent=host_cpu,
            host_ram_percent=host_ram,
            nodes=nodes,
            forecasts=forecasts,
            jobs=jobs,
            latest_audit=self._last_audits[0] if self._last_audits else None,
            recent_audits=self._last_audits,
            active_shocks=self.ingestor.active_shocks(),
            local_gps=self.ingestor.get_local_gps(),
            feed_status=self.ingestor.get_feed_status(),
            totals={
                **self._last_stats,
                "total_iterations": total_iterations,
                "active_jobs": active_jobs_total,
                "avg_carbon_gco2": round(avg_carbon_val, 1),
                "sci_score": sci_score,
                "latest_block_index": self._last_block_info["index"],
                "latest_block_hash": self._last_block_info["hash"],
                "ledger_scheme": ledger.signature_scheme,
                "max_risk_6h": round(max((f.composite_risk_6h for f in forecasts), default=0.0), 3),
            },
        )
        self.latest_snapshot = snapshot

        if self._broadcast_cb:
            await self._broadcast_cb(snapshot.model_dump(mode="json"))

        return snapshot

    async def _sync_jobs_to_workers(self) -> None:
        if self._client is None:
            return
        jobs = await db.list_jobs()
        for job in jobs:
            await self._dispatch_start_job(job.current_node, job)

    async def _dispatch_start_job(self, node_id: str, job: WorkerJob) -> bool:
        if self._client is None:
            return False
        url = f"{settings.worker_url(node_id)}/jobs/start"
        payload = {
            "job_id": job.job_id,
            "name": job.name,
            "workload_type": job.workload_type,
            "priority": job.priority,
            "matrix_size": job.matrix_size,
            "throttle_percent": 0 if job.status == "paused" else job.throttle_percent,
            "sla_latency_ms": job.sla_latency_ms,
        }
        try:
            resp = await self._client.post(url, json=payload, timeout=3.5)
            resp.raise_for_status()
            return True
        except Exception as exc:
            logger.debug("Failed to start job %s on %s: %s", job.job_id, node_id, exc)
            return False

    async def _dispatch_stop_job(self, node_id: str, job_id: str) -> None:
        if self._client is None:
            return
        try:
            await self._client.post(f"{settings.worker_url(node_id)}/jobs/{job_id}/stop", timeout=3.0)
        except Exception:
            pass

    async def _dispatch_control(
        self,
        node_id: str,
        *,
        mode: Optional[str] = None,
        throttle_percent: Optional[int] = None,
        job_id: Optional[str] = None,
    ) -> None:
        if self._client is None:
            return
        body: Dict[str, Any] = {}
        if mode is not None:
            body["mode"] = mode
        if throttle_percent is not None:
            body["throttle_percent"] = throttle_percent
        if job_id is not None:
            body["job_id"] = job_id
        try:
            await self._client.post(f"{settings.worker_url(node_id)}/control", json=body, timeout=3.0)
        except Exception as exc:
            logger.debug("Control dispatch to %s failed: %s", node_id, exc)

    async def _execute_action_plan(self, plan: ActionPlan, jobs: List[WorkerJob]) -> None:
        job_map = {j.job_id: j for j in jobs}
        if plan.action == OrchestratorAction.MIGRATE:
            candidate = job_map.get(plan.job_id or "")
            if candidate is None:
                src_jobs = [j for j in jobs if j.current_node == plan.source_node]
                src_jobs.sort(key=lambda j: {"deferrable": 0, "standard": 1, "critical": 2}.get(j.priority, 1))
                candidate = src_jobs[0] if src_jobs else None
            if candidate and candidate.current_node != plan.target_node:
                old_node = candidate.current_node
                await self._dispatch_stop_job(old_node, candidate.job_id)
                candidate.current_node = plan.target_node  # type: ignore[assignment]
                candidate.throttle_percent = 100
                candidate.status = "running"
                await self._dispatch_start_job(plan.target_node, candidate)
                await self._dispatch_control(
                    old_node, mode="throttled", throttle_percent=max(30, plan.power_cap_percent)
                )
                await db.update_job_state(
                    candidate.job_id,
                    current_node=plan.target_node,
                    status="running",
                    throttle_percent=100,
                    increment_migrations=True,
                    migration_reason=plan.rationale,
                )
        elif plan.action == OrchestratorAction.THROTTLE:
            await self._dispatch_control(
                plan.source_node, mode="throttled", throttle_percent=max(20, plan.power_cap_percent)
            )
            for j in jobs:
                if j.current_node == plan.source_node:
                    await db.update_job_state(
                        j.job_id, status="throttled", throttle_percent=max(20, plan.power_cap_percent)
                    )
        elif plan.action == OrchestratorAction.PAUSE:
            await self._dispatch_control(plan.source_node, mode="paused", throttle_percent=0)
            for j in jobs:
                if j.current_node == plan.source_node:
                    await db.update_job_state(j.job_id, status="paused", throttle_percent=0)
        elif plan.action == OrchestratorAction.RESUME:
            await self._dispatch_control(plan.source_node, mode="running", throttle_percent=100)
            for j in jobs:
                if j.current_node == plan.source_node:
                    await db.update_job_state(j.job_id, status="running", throttle_percent=100)
        elif plan.action == OrchestratorAction.HOLD and plan.power_cap_percent < 100:
            await self._dispatch_control(
                plan.source_node, mode="throttled", throttle_percent=max(50, plan.power_cap_percent)
            )

    def _select_focus_node(
        self,
        nodes: List[NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
        jobs: List[WorkerJob],
    ) -> str:
        shocked = [n for n in nodes if n.shock_active]
        if shocked:
            shocked.sort(key=lambda n: forecast_map[n.node_id].composite_risk_6h, reverse=True)
            return shocked[0].node_id
        nodes_with_jobs = [n for n in nodes if any(j.current_node == n.node_id for j in jobs)]
        pool = nodes_with_jobs or nodes
        pool.sort(key=lambda n: forecast_map[n.node_id].composite_risk_6h, reverse=True)
        return pool[0].node_id

    async def run_slow_orchestration(
        self, force_external: bool = False, trigger_tier: str = "slow"
    ) -> MeshSnapshot:
        """Full AI + Physics Verifier + Worker Dispatch + Blockchain Merkle Block cycle."""
        async with self._cycle_lock:
            assert self._client is not None
            if force_external:
                await self.ingestor.refresh_weather_all(self._client)
            await asyncio.gather(
                self.ingestor.refresh_carbon(self._client),
                pyth_oracle.refresh(self._client),
                megaeth_client.probe(self._client),
                return_exceptions=True,
            )

            nodes, worker_jobs_map, host_cpu, host_ram = await self.ingestor.collect_all(
                self._client, force_external=False
            )
            telemetry_map: Dict[str, NodeTelemetry] = {n.node_id: n for n in nodes}

            # Persist observed worker metrics back to PostgreSQL worker_jobs
            db_jobs = await db.list_jobs()
            db_job_map = {j.job_id: j for j in db_jobs}
            seen_on_workers = set()
            for _, wjobs in worker_jobs_map.items():
                for wj in wjobs:
                    jid = wj.get("job_id")
                    if jid in db_job_map:
                        seen_on_workers.add(jid)
                        await db.update_job_state(
                            jid,
                            observed_latency_ms=float(wj.get("observed_latency_ms", 0.0)),
                            iterations_completed=int(wj.get("iterations_completed", 0)),
                        )
            for j in db_jobs:
                if j.job_id not in seen_on_workers and telemetry_map[j.current_node].worker_status != "unreachable":
                    await self._dispatch_start_job(j.current_node, j)

            jobs = await db.list_jobs()
            forecasts = [self.forecaster.predict(n) for n in nodes]
            forecast_map = {f.node_id: f for f in forecasts}
            self._last_forecasts = forecast_map

            for n in nodes:
                await db.insert_telemetry(n, forecast_map[n.node_id])

            focus_node = self._select_focus_node(nodes, forecast_map, jobs)
            compact_snapshot = self.agent.build_compact_snapshot(
                self.fsm.state, focus_node, telemetry_map, forecast_map, jobs
            )

            prev_fsm_state = self.fsm.state
            proposed_plan, llm_latency_ms, prompt_chars, llm_error = await self.agent.propose_plan(
                self._client, compact_snapshot
            )

            decision_source = "nemotron-3-ultra"
            if proposed_plan is not None:
                verifier = self.fsm.verify(proposed_plan, telemetry_map, forecast_map)
                if verifier.approved:
                    final_plan, final_verifier = proposed_plan, verifier
                else:
                    final_plan, final_verifier = self.fsm.deterministic_fallback(
                        focus_node,
                        telemetry_map,
                        forecast_map,
                        jobs,
                        reason_prefix=f"Nemotron rejected: {verifier.reason}",
                    )
                    decision_source = "rule-fallback"
            else:
                final_plan, final_verifier = self.fsm.deterministic_fallback(
                    focus_node,
                    telemetry_map,
                    forecast_map,
                    jobs,
                    reason_prefix=llm_error or "Nemotron unavailable",
                )
                decision_source = "rule-fallback"

            self.fsm.state = final_verifier.next_fsm_state
            await self._execute_action_plan(final_plan, jobs)

            # In-flight parallel LLM span evaluation + streaming vector RAG ingest
            span_evaluator.evaluate_span(
                audit_id=str(uuid.uuid4()),
                decision_source=decision_source,
                plan=final_plan,
                verifier=final_verifier,
                telemetry_map=telemetry_map,
                forecast_map=forecast_map,
            )
            rag_index.ingest(
                doc_id=f"audit-{self.tick}",
                kind=decision_source,
                text=(
                    f"{final_plan.action.value} {final_plan.source_node}->{final_plan.target_node} "
                    f"(cap {final_plan.power_cap_percent}%) FSM={self.fsm.state.value} "
                    f"verifier={final_verifier.status_label}: {final_plan.rationale}"
                ),
                metadata={
                    "source_node": final_plan.source_node,
                    "target_node": final_plan.target_node,
                    "action": final_plan.action.value,
                },
            )

            now_dt = datetime.now(timezone.utc)
            # Serialize audit/block chain writes with a PostgreSQL advisory lock
            block_index = self._last_block_info["index"]
            block_hash_short = self._last_block_info["hash"]
            lock_conn = await db.pool.acquire() if db.pool is not None else None
            locked = False
            try:
                if lock_conn is not None:
                    locked = await db.acquire_chain_lock(lock_conn)
                    if not locked:
                        await lock_conn.execute("SELECT pg_advisory_lock(20700101)")
                        locked = True

                prev_hash = await db.get_latest_audit_hash()
                sha256_hash = self.fsm.compute_audit_hash(
                    prev_hash=prev_hash,
                    timestamp_iso=now_dt.isoformat(),
                    fsm_state=prev_fsm_state.value,
                    decision_source=decision_source,
                    plan=final_plan,
                    verifier=final_verifier,
                )
                audit = AuditLog(
                    audit_id=str(uuid.uuid4()),
                    created_at=now_dt,
                    fsm_state=prev_fsm_state,
                    next_fsm_state=final_verifier.next_fsm_state,
                    decision_source=decision_source,  # type: ignore[arg-type]
                    action_plan=final_plan,
                    verifier=final_verifier,
                    llm_latency_ms=llm_latency_ms,
                    prompt_chars=prompt_chars,
                    prev_hash=prev_hash,
                    sha256_hash=sha256_hash,
                    snapshot_summary=compact_snapshot,
                )
                await db.insert_audit(audit)

                # Mint Ed25519 Merkle blockchain block
                src_carbon = telemetry_map[final_plan.source_node].carbon_intensity_gco2 or 0.0
                tgt_carbon = telemetry_map[final_plan.target_node].carbon_intensity_gco2 or src_carbon
                carbon_saved = max(0.0, src_carbon - tgt_carbon) if final_plan.action == OrchestratorAction.MIGRATE else 0.0
                avg_cpu = sum(n.cpu_percent for n in nodes) / max(1, len(nodes))
                avg_carbon_val = sum((n.carbon_intensity_gco2 or 0.0) for n in nodes) / max(1, len(nodes))
                active_jobs_cnt = sum(1 for j in jobs if j.status in ("running", "throttled"))
                sci_score = compute_sci_score(avg_cpu, avg_carbon_val, active_jobs_cnt)
                prev_block_hash = await db.get_latest_block_hash()
                merkle_leaves = [
                    f"{n.node_id}:{n.temperature_c}:{n.carbon_intensity_gco2}:{n.cpu_percent}:{forecast_map[n.node_id].composite_risk_6h}"
                    for n in nodes
                ] + [f"audit:{audit.audit_id}:{audit.sha256_hash}"]
                block = ledger.build_block(
                    prev_block_hash=prev_block_hash,
                    audit_id=audit.audit_id,
                    action=final_plan.action.value,
                    source_node=final_plan.source_node,
                    target_node=final_plan.target_node,
                    carbon_saved_gco2=carbon_saved,
                    sci_score=sci_score,
                    leaves=merkle_leaves,
                    metadata={"fsm_state": self.fsm.state.value, "decision_source": decision_source},
                )
                block_index = await db.insert_block(block)
                block_hash_short = block["block_hash"][:16]
            finally:
                if lock_conn is not None and db.pool is not None:
                    if locked:
                        await db.release_chain_lock(lock_conn)
                    await db.pool.release(lock_conn)

            refreshed_jobs = await db.list_jobs()
            recent_audits = await db.list_recent_audits(limit=25)
            stats = await db.get_stats()

            self._last_audits = recent_audits
            self._last_stats = stats
            self._last_block_info = {"index": block_index, "hash": block_hash_short}

            snapshot = MeshSnapshot(
                timestamp=now_dt,
                tick=self.tick,
                loop_tier=trigger_tier,  # type: ignore[arg-type]
                fast_loop_ms=self.last_fast_loop_ms,
                llm_in_flight=False,
                fsm_state=self.fsm.state,
                llm_enabled=settings.llm_enabled,
                nemotron_model=settings.active_model,
                host_cpu_percent=host_cpu,
                host_ram_percent=host_ram,
                nodes=nodes,
                forecasts=forecasts,
                jobs=refreshed_jobs,
                latest_audit=recent_audits[0] if recent_audits else audit,
                recent_audits=recent_audits,
                active_shocks=self.ingestor.active_shocks(),
                local_gps=self.ingestor.get_local_gps(),
                feed_status=self.ingestor.get_feed_status(),
                totals={
                    **stats,
                    "total_iterations": sum(j.iterations_completed for j in refreshed_jobs),
                    "active_jobs": sum(1 for j in refreshed_jobs if j.status in ("running", "throttled")),
                    "avg_carbon_gco2": round(avg_carbon_val, 1),
                    "sci_score": sci_score,
                    "latest_block_index": block_index,
                    "latest_block_hash": block_hash_short,
                    "ledger_scheme": ledger.signature_scheme,
                    "max_risk_6h": round(max((f.composite_risk_6h for f in forecasts), default=0.0), 3),
                },
            )
            self.latest_snapshot = snapshot
            if self._broadcast_cb:
                await self._broadcast_cb(snapshot.model_dump(mode="json"))
            return snapshot

    # Backward-compatible alias for endpoints calling run_cycle
    async def run_cycle(self, force_external: bool = False) -> MeshSnapshot:
        return await self.run_slow_orchestration(force_external=force_external, trigger_tier="slow")

    async def trigger_shock(self, req: ShockRequest) -> MeshSnapshot:
        self.ingestor.set_shock(req)
        return await self.run_slow_orchestration(force_external=False, trigger_tier="shock")

    async def update_location(self, req: LocationUpdateRequest) -> Optional[Dict[str, Any]]:
        self.ingestor.set_local_gps(req.latitude, req.longitude, req.label, source="browser-gps-live")
        if self._client is not None:
            await asyncio.gather(
                self.ingestor.reverse_geocode_gps(self._client),
                self.ingestor.refresh_local_gps_weather(self._client),
                return_exceptions=True,
            )
        return self.ingestor.get_local_gps()

    async def manual_job_action(self, job_id: str, req: ManualJobActionRequest) -> MeshSnapshot:
        jobs = await db.list_jobs()
        job = next((j for j in jobs if j.job_id == job_id), None)
        if job is None:
            raise KeyError(job_id)

        if req.action == "pause":
            await self._dispatch_control(job.current_node, mode="paused", throttle_percent=0, job_id=job_id)
            await db.update_job_state(job_id, status="paused", throttle_percent=0)
        elif req.action in ("resume", "start"):
            await self._dispatch_start_job(job.current_node, job)
            await self._dispatch_control(job.current_node, mode="running", throttle_percent=100, job_id=job_id)
            await db.update_job_state(job_id, status="running", throttle_percent=100)
        elif req.action == "throttle":
            cap = req.throttle_percent if req.throttle_percent is not None else 50
            await self._dispatch_control(job.current_node, mode="throttled", throttle_percent=cap, job_id=job_id)
            await db.update_job_state(
                job_id, status="paused" if cap == 0 else "throttled", throttle_percent=cap
            )
        elif req.action == "migrate":
            if not req.target_node or req.target_node == job.current_node:
                raise ValueError("target_node must differ from current_node for migrate")
            old_node = job.current_node
            await self._dispatch_stop_job(old_node, job_id)
            job.current_node = req.target_node
            job.status = "running"
            job.throttle_percent = 100
            await self._dispatch_start_job(req.target_node, job)
            await db.update_job_state(
                job_id,
                current_node=req.target_node,
                status="running",
                throttle_percent=100,
                increment_migrations=True,
                migration_reason=f"Operator manual migration {old_node}->{req.target_node}",
            )
        return await self.run_slow_orchestration(force_external=False, trigger_tier="slow")


orchestrator = MeshOrchestrator()
