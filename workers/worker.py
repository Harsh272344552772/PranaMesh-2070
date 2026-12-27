"""
PranaMesh 2070 — Containerized FastAPI Compute Micro-Worker.

Runs real periodic PyTorch tensor/matrix inference jobs on CPU, measures
authentic container CPU/RAM via psutil, and exposes deterministic HTTP
control endpoints so the orchestrator can start, pause, resume, throttle,
or migrate jobs across regions in real time.
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional

import psutil
import torch
import torch.nn as nn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

NODE_ID = os.getenv("NODE_ID", "chennai").strip().lower()
REGION_LABEL = os.getenv("REGION_LABEL", f"{NODE_ID.title()}")
NODE_LAT = float(os.getenv("NODE_LAT", "13.0827"))
NODE_LON = float(os.getenv("NODE_LON", "80.2707"))


class JobPayload(BaseModel):
    job_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=128)
    workload_type: str = Field(default="tensor-matmul", max_length=64)
    priority: Literal["critical", "standard", "deferrable"] = "standard"
    matrix_size: int = Field(default=256, ge=64, le=1024)
    throttle_percent: int = Field(default=100, ge=0, le=100)
    sla_latency_ms: float = Field(default=250.0, gt=0.0, le=5000.0)


class ControlPayload(BaseModel):
    mode: Optional[Literal["running", "throttled", "paused"]] = None
    throttle_percent: Optional[int] = Field(default=None, ge=0, le=100)
    job_id: Optional[str] = None


class JobStateResponse(BaseModel):
    job_id: str
    name: str
    workload_type: str
    priority: str
    status: str
    matrix_size: int
    throttle_percent: int
    sla_latency_ms: float
    observed_latency_ms: float
    iterations_completed: int


class WorkerStatusResponse(BaseModel):
    node_id: str
    region_label: str
    latitude: float
    longitude: float
    worker_status: Literal["running", "throttled", "paused"]
    active: bool
    throttle_percent: int
    cpu_percent: float
    ram_percent: float
    memory_percent: float
    ram_used_mb: float
    process_cpu_percent: float
    active_jobs: int
    total_iterations: int
    avg_latency_ms: float
    uptime_seconds: float
    jobs: List[JobStateResponse]


class ComputeKernel(nn.Module):
    """Lightweight neural inference head executed alongside matmul jobs."""

    def __init__(self) -> None:
        super().__init__()
        self.layers = nn.Sequential(
            nn.Linear(64, 128),
            nn.GELU(),
            nn.Linear(128, 64),
            nn.GELU(),
            nn.Linear(64, 16),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.layers(x)


@dataclass
class ManagedJob:
    job_id: str
    name: str
    workload_type: str
    priority: str
    matrix_size: int
    throttle_percent: int
    sla_latency_ms: float
    status: str = "running"  # running | throttled | paused
    observed_latency_ms: float = 0.0
    iterations_completed: int = 0
    last_run_ts: float = field(default_factory=time.time)

    def to_response(self) -> JobStateResponse:
        return JobStateResponse(
            job_id=self.job_id,
            name=self.name,
            workload_type=self.workload_type,
            priority=self.priority,
            status=self.status,
            matrix_size=self.matrix_size,
            throttle_percent=self.throttle_percent,
            sla_latency_ms=self.sla_latency_ms,
            observed_latency_ms=round(self.observed_latency_ms, 2),
            iterations_completed=self.iterations_completed,
        )


class ComputeRuntime:
    """Thread-safe PyTorch compute runtime controlled by FastAPI endpoints."""

    def __init__(self) -> None:
        torch.set_num_threads(1)
        self.kernel = ComputeKernel()
        self.kernel.eval()
        self.lock = threading.Lock()
        self.jobs: Dict[str, ManagedJob] = {}
        self.node_mode: Literal["running", "throttled", "paused"] = "running"
        self.node_throttle_percent: int = 100
        self.started_at = time.time()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._process = psutil.Process(os.getpid())
        # Prime psutil counters
        psutil.cpu_percent(interval=None)
        self._process.cpu_percent(interval=None)

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="torch-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _effective_status(self, job: ManagedJob) -> str:
        if self.node_mode == "paused" or job.status == "paused" or self.node_throttle_percent == 0 or job.throttle_percent == 0:
            return "paused"
        if self.node_mode == "throttled" or min(self.node_throttle_percent, job.throttle_percent) < 100:
            return "throttled"
        return "running"

    def _execute_job_step(self, matrix_size: int, effective_throttle: int) -> float:
        scaled = max(32, int(matrix_size * max(0.35, effective_throttle / 100.0)))
        t0 = time.perf_counter()
        with torch.no_grad():
            a = torch.randn(scaled, scaled)
            b = torch.randn(scaled, scaled)
            _ = torch.matmul(a, b)
            x = torch.randn(max(4, scaled // 16), 64)
            _ = self.kernel(x)
        return (time.perf_counter() - t0) * 1000.0

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            with self.lock:
                snapshot = list(self.jobs.values())
                node_mode = self.node_mode
                node_throttle = self.node_throttle_percent

            ran_any = False
            for job in snapshot:
                if self._stop_event.is_set():
                    break
                with self.lock:
                    live = self.jobs.get(job.job_id)
                    if live is None:
                        continue
                    eff_throttle = min(node_throttle, live.throttle_percent)
                    eff_status = self._effective_status(live)
                    matrix_size = live.matrix_size
                    if eff_status == "paused":
                        continue

                latency_ms = self._execute_job_step(matrix_size, eff_throttle)
                ran_any = True

                with self.lock:
                    live = self.jobs.get(job.job_id)
                    if live is not None:
                        live.observed_latency_ms = latency_ms
                        live.iterations_completed += 1
                        live.last_run_ts = time.time()
                        if live.status != "paused":
                            live.status = "throttled" if eff_throttle < 100 else "running"

            # Cadence scales inversely with throttle percentage so CPU usage visibly shifts
            if node_mode == "paused" or not ran_any:
                time.sleep(0.35)
            else:
                sleep_s = max(0.08, 0.45 * (1.0 - (node_throttle / 100.0)) + 0.12)
                time.sleep(sleep_s)

    def upsert_job(self, payload: JobPayload) -> JobStateResponse:
        with self.lock:
            existing = self.jobs.get(payload.job_id)
            if existing:
                existing.name = payload.name
                existing.workload_type = payload.workload_type
                existing.priority = payload.priority
                existing.matrix_size = payload.matrix_size
                existing.throttle_percent = payload.throttle_percent
                existing.sla_latency_ms = payload.sla_latency_ms
                existing.status = "paused" if payload.throttle_percent == 0 else ("throttled" if payload.throttle_percent < 100 else "running")
                return existing.to_response()

            status = "paused" if payload.throttle_percent == 0 else ("throttled" if payload.throttle_percent < 100 else "running")
            job = ManagedJob(
                job_id=payload.job_id,
                name=payload.name,
                workload_type=payload.workload_type,
                priority=payload.priority,
                matrix_size=payload.matrix_size,
                throttle_percent=payload.throttle_percent,
                sla_latency_ms=payload.sla_latency_ms,
                status=status,
            )
            self.jobs[payload.job_id] = job
            return job.to_response()

    def pause_job(self, job_id: str) -> JobStateResponse:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.status = "paused"
            return job.to_response()

    def resume_job(self, job_id: str) -> JobStateResponse:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.throttle_percent = max(job.throttle_percent, 100 if self.node_mode == "running" else self.node_throttle_percent)
            job.status = "running" if job.throttle_percent >= 100 else "throttled"
            return job.to_response()

    def remove_job(self, job_id: str) -> bool:
        with self.lock:
            return self.jobs.pop(job_id, None) is not None

    def apply_control(self, payload: ControlPayload) -> None:
        with self.lock:
            if payload.job_id:
                job = self.jobs.get(payload.job_id)
                if not job:
                    raise KeyError(payload.job_id)
                if payload.throttle_percent is not None:
                    job.throttle_percent = payload.throttle_percent
                if payload.mode:
                    job.status = payload.mode
                elif payload.throttle_percent is not None:
                    job.status = "paused" if payload.throttle_percent == 0 else ("throttled" if payload.throttle_percent < 100 else "running")
                return

            if payload.throttle_percent is not None:
                self.node_throttle_percent = payload.throttle_percent
            if payload.mode is not None:
                self.node_mode = payload.mode
                if payload.mode == "paused":
                    self.node_throttle_percent = 0
                elif payload.mode == "running" and payload.throttle_percent is None:
                    self.node_throttle_percent = 100
            elif payload.throttle_percent is not None:
                self.node_mode = "paused" if payload.throttle_percent == 0 else ("throttled" if payload.throttle_percent < 100 else "running")

            for job in self.jobs.values():
                if self.node_mode == "paused":
                    job.status = "paused"
                elif self.node_mode == "throttled":
                    job.status = "throttled"
                    job.throttle_percent = min(job.throttle_percent, self.node_throttle_percent)
                else:
                    job.status = "running"
                    job.throttle_percent = 100

    def status(self) -> WorkerStatusResponse:
        mem = psutil.virtual_memory()
        sys_cpu = psutil.cpu_percent(interval=None)
        proc_cpu = self._process.cpu_percent(interval=None)
        with self.lock:
            jobs_resp = [j.to_response() for j in self.jobs.values()]
            active_jobs = sum(1 for j in self.jobs.values() if j.status in ("running", "throttled"))
            total_iter = sum(j.iterations_completed for j in self.jobs.values())
            latencies = [j.observed_latency_ms for j in self.jobs.values() if j.observed_latency_ms > 0]
            avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
            mode = self.node_mode
            throttle = self.node_throttle_percent

        return WorkerStatusResponse(
            node_id=NODE_ID,
            region_label=REGION_LABEL,
            latitude=NODE_LAT,
            longitude=NODE_LON,
            worker_status=mode,
            active=mode != "paused",
            throttle_percent=throttle,
            cpu_percent=round(sys_cpu, 1),
            ram_percent=round(mem.percent, 1),
            memory_percent=round(mem.percent, 1),
            ram_used_mb=round(mem.used / (1024 * 1024), 1),
            process_cpu_percent=round(min(100.0, proc_cpu), 1),
            active_jobs=active_jobs,
            total_iterations=total_iter,
            avg_latency_ms=round(avg_lat, 2),
            uptime_seconds=round(time.time() - self.started_at, 1),
            jobs=jobs_resp,
        )


runtime = ComputeRuntime()


@asynccontextmanager
async def lifespan(_: FastAPI):
    runtime.start()
    yield
    runtime.stop()


app = FastAPI(title=f"PranaMesh 2070 Worker ({NODE_ID})", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "node_id": NODE_ID, "worker_status": runtime.node_mode}


@app.get("/status", response_model=WorkerStatusResponse)
async def get_status():
    return runtime.status()


@app.post("/jobs/start", response_model=JobStateResponse)
async def start_job(payload: JobPayload):
    return runtime.upsert_job(payload)


@app.post("/jobs/{job_id}/pause", response_model=JobStateResponse)
async def pause_job(job_id: str):
    try:
        return runtime.pause_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc


@app.post("/jobs/{job_id}/resume", response_model=JobStateResponse)
async def resume_job(job_id: str):
    try:
        return runtime.resume_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc


@app.post("/jobs/{job_id}/stop")
async def stop_job(job_id: str):
    removed = runtime.remove_job(job_id)
    return {"removed": removed, "job_id": job_id, "node_id": NODE_ID}


@app.post("/control", response_model=WorkerStatusResponse)
async def control_worker(payload: ControlPayload):
    try:
        runtime.apply_control(payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Job '{payload.job_id}' not found") from exc
    return runtime.status()


@app.post("/job/start")
async def start_node_jobs():
    """Simple alias endpoint to resume compute loop across this worker node."""
    runtime.apply_control(ControlPayload(mode="running", throttle_percent=100))
    return {"node_id": NODE_ID, "state": "RUNNING", "active": True}


@app.post("/job/pause")
async def pause_node_jobs():
    """Simple alias endpoint to pause compute loop across this worker node."""
    runtime.apply_control(ControlPayload(mode="paused", throttle_percent=0))
    return {"node_id": NODE_ID, "state": "PAUSED", "active": False}
