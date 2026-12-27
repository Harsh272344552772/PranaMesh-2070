"""
PranaMesh 2070 — Nemotron 3 Ultra Autonomous Orchestration Agent.

Design constraints:
  - Fixed-size, compact JSON state snapshot (zero unbounded chat history).
  - Strict OpenAI-compatible async HTTP call via httpx with hard timeout.
  - Strict Pydantic v2 ActionPlan parsing; free-form prose is rejected.
  - Never mutates container state directly — output goes to DeterministicFSMVerifier.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.config import REGION_ORDER, settings
from app.schemas import ActionPlan, FSMState, NodeTelemetry, RiskForecast, WorkerJob
from app.security import security

logger = logging.getLogger("pranamesh.nemotron")

SYSTEM_PROMPT = (
    "You are the PranaMesh 2070 Autonomous Compute-Grid Orchestration Agent. "
    "Evaluate thermal safety, renewable solar surplus, grid carbon intensity, voltage stability, "
    "and SLA latency across chennai, namakkal, and london. "
    "Output ONLY a single JSON object matching this exact schema (no markdown, no extra keys):\n"
    '{"action":"HOLD|THROTTLE|PAUSE|RESUME|MIGRATE",'
    '"source_node":"chennai|namakkal|london",'
    '"target_node":"chennai|namakkal|london",'
    '"job_id":"string_or_null",'
    '"power_cap_percent":0-100,'
    '"expected_sla_latency_ms":50-300,'
    '"confidence":0.0-1.0,'
    '"rationale":"concise reason max 220 chars"}'
)


class NemotronAgent:
    def build_compact_snapshot(
        self,
        fsm_state: FSMState,
        source_node: str,
        telemetry_map: Dict[str, NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
        jobs: List[WorkerJob],
    ) -> Dict[str, Any]:
        """Builds a strictly bounded JSON state snapshot (O(3 nodes), zero chat history)."""
        compact_nodes: Dict[str, Dict[str, Any]] = {}
        for nid in REGION_ORDER:
            tel = telemetry_map.get(nid)
            fc = forecast_map.get(nid)
            if not tel or not fc:
                continue
            compact_nodes[nid] = {
                "temp_c": round(tel.temperature_c, 1),
                "solar_wm2": round(tel.shortwave_radiation_wm2, 0),
                "wind_kmh": round(tel.wind_speed_kmh, 1),
                "carbon_g": round(tel.carbon_intensity_gco2 or 0.0, 0),
                "volt_pu": round(tel.estimated_voltage_pu, 3),
                "cpu_pct": round(tel.cpu_percent, 0),
                "worker": tel.worker_status,
                "risk_6h": round(fc.composite_risk_6h, 2),
                "therm_6h": round(fc.thermal_risk_6h, 2),
                "curt_6h": round(fc.curtailment_risk_6h, 2),
                "shock": tel.shock_type,
                "jobs": tel.active_jobs,
            }

        compact_jobs = [
            {
                "id": security.sanitize_prompt_text(j.job_id, 48),
                "node": j.current_node,
                "prio": j.priority,
                "status": j.status,
                "lat_ms": round(j.observed_latency_ms, 0),
            }
            for j in jobs[:6]
        ]

        return {
            "fsm": fsm_state.value,
            "focus": source_node,
            "limits": {
                "max_temp_c": settings.max_thermal_temp_c,
                "max_risk": settings.max_composite_risk,
                "max_sla_ms": settings.max_sla_latency_ms,
                "volt_band": [settings.min_voltage_pu, settings.max_voltage_pu],
            },
            "nodes": compact_nodes,
            "jobs": compact_jobs,
        }

    @staticmethod
    def _extract_json(raw_text: str) -> str:
        text = raw_text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
            text = re.sub(r"\s*```$", "", text)
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return text[start : end + 1]
        return text

    async def propose_plan(
        self,
        client: httpx.AsyncClient,
        snapshot: Dict[str, Any],
    ) -> Tuple[Optional[ActionPlan], float, int, Optional[str]]:
        """
        Calls Nemotron 3 Ultra with a compact JSON state snapshot.
        Returns: (ActionPlan | None, llm_latency_ms, prompt_chars, error_reason | None)
        """
        user_payload = json.dumps(snapshot, separators=(",", ":"))
        prompt_chars = len(SYSTEM_PROMPT) + len(user_payload)

        if not settings.llm_enabled:
            return None, 0.0, prompt_chars, "NVIDIA_API_KEY not configured"

        endpoint = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.nvidia_api_key.strip()}",
            "Content-Type": "application/json",
        }
        body = {
            "model": settings.active_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_payload},
            ],
            "temperature": 0.1,
            "max_tokens": 360,
            "chat_template_kwargs": {"enable_thinking": False},
        }

        t0 = time.perf_counter()
        try:
            resp = await client.post(
                endpoint,
                headers=headers,
                json=body,
                timeout=settings.nemotron_timeout_seconds,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            resp.raise_for_status()
            data = resp.json()
            message = data["choices"][0]["message"]
            content = message.get("content") or message.get("reasoning_content") or ""
            if not content:
                return None, elapsed_ms, prompt_chars, "Empty content from Nemotron 3 Ultra"
            parsed_json = json.loads(self._extract_json(content))
            plan = ActionPlan.model_validate(parsed_json)
            return plan, elapsed_ms, prompt_chars, None
        except httpx.TimeoutException:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return None, elapsed_ms, prompt_chars, f"Nemotron timeout after {elapsed_ms:.0f}ms"
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            logger.warning("Nemotron call failed: %s", exc)
            return None, elapsed_ms, prompt_chars, f"Nemotron error: {str(exc)[:140]}"

    async def generate_executive_briefing(
        self,
        client: httpx.AsyncClient,
        snapshot_summary: Dict[str, Any],
        analytics_summary: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Generates a concise GenAI executive grid briefing with deterministic fallback."""
        carbon_impact = analytics_summary.get("carbon_impact", {})
        anomalies = analytics_summary.get("anomalies", [])
        if settings.llm_enabled:
            try:
                endpoint = f"{settings.nvidia_base_url.rstrip('/')}/chat/completions"
                headers = {
                    "Authorization": f"Bearer {settings.nvidia_api_key.strip()}",
                    "Content-Type": "application/json",
                }
                prompt = json.dumps(
                    {
                        "fsm": snapshot_summary.get("fsm"),
                        "nodes": snapshot_summary.get("nodes"),
                        "carbon_impact": carbon_impact,
                        "anomalies": anomalies[:3],
                    },
                    separators=(",", ":"),
                )
                resp = await client.post(
                    endpoint,
                    headers=headers,
                    json={
                        "model": settings.active_model,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Write a crisp 2-sentence executive energy & AI compute briefing. Plain text only, under 55 words.",
                            },
                            {"role": "user", "content": prompt},
                        ],
                        "temperature": 0.2,
                        "max_tokens": 180,
                        "chat_template_kwargs": {"enable_thinking": False},
                    },
                    timeout=settings.nemotron_timeout_seconds,
                )
                resp.raise_for_status()
                text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
                if text:
                    return {
                        "source": "nemotron-3-ultra",
                        "briefing": security.sanitize_prompt_text(text, 420),
                        "anomalies_count": len(anomalies),
                    }
            except Exception as exc:
                logger.debug("Executive briefing LLM fallback: %s", exc)

        saved = carbon_impact.get("carbon_saved_gco2_kwh", 0.0)
        red = carbon_impact.get("reduction_percent", 0.0)
        sci = carbon_impact.get("sci_gco2_per_1k_iters", 0.0)
        fsm_val = snapshot_summary.get("fsm", "NORMAL")
        if anomalies:
            top = anomalies[0]
            anom_text = f"Active anomaly on {top['node_id']} ({top['reason']}); deterministic guardrails engaged."
        else:
            anom_text = "All three regional compute nodes remain within thermal, voltage, and SLA guardrails."
        return {
            "source": "deterministic-summary",
            "briefing": (
                f"FSM state is {fsm_val}. {anom_text} "
                f"Mesh orchestration avoids ~{saved} gCO2/kWh ({red}% reduction) at SCI {sci} gCO2eq/1k tensor steps."
            ),
            "anomalies_count": len(anomalies),
        }
