"""
PranaMesh 2070 — Deterministic Finite-State Machine (FSM) & Physics Verifier.

Guardrails enforced on EVERY Nemotron 3 Ultra ActionPlan before execution:
  - Thermal limit: cannot HOLD/RESUME at >= max_thermal_temp_c
  - Grid risk threshold: cannot HOLD/RESUME at >= max_composite_risk
  - Voltage bounds: cannot overload or migrate onto a node outside [min_voltage_pu, max_voltage_pu]
  - SLA latency bound: expected_sla_latency_ms <= max_sla_latency_ms
  - Migration validity: target_node != source_node, target must be reachable, cooler/safer
  - On ANY violation or LLM timeout, deterministic rule-based load-shedder runs in <50ms.
  - Produces chained SHA-256 audit hashes for tamper-evident PostgreSQL storage.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Dict, List, Optional, Tuple

from app.config import REGION_ORDER, settings
from app.schemas import (
    ActionPlan,
    FSMState,
    NodeTelemetry,
    OrchestratorAction,
    RiskForecast,
    VerifierOutcome,
    WorkerJob,
)


class DeterministicFSMVerifier:
    def __init__(self) -> None:
        self.state: FSMState = FSMState.NORMAL

    def _node_score(
        self,
        tel: NodeTelemetry,
        fc: RiskForecast,
    ) -> float:
        """Lower is better/safer for workload placement (multi-objective cost)."""
        if tel.worker_status == "unreachable":
            return 99.0
        carbon_norm = (tel.carbon_intensity_gco2 or 250.0) / 650.0
        temp_norm = max(0.0, (tel.temperature_c - 10.0) / 40.0)
        cpu_norm = tel.cpu_percent / 100.0
        volt_penalty = 0.6 if not (settings.min_voltage_pu <= tel.estimated_voltage_pu <= settings.max_voltage_pu) else 0.0
        solar_bonus = min(0.18, tel.shortwave_radiation_wm2 / 4500.0)
        return (
            0.42 * fc.composite_risk_6h
            + 0.25 * temp_norm
            + 0.18 * carbon_norm
            + 0.15 * cpu_norm
            + volt_penalty
            - solar_bonus
        )

    def pick_best_target(
        self,
        source_node: str,
        telemetry_map: Dict[str, NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
    ) -> Optional[str]:
        candidates = []
        for nid in REGION_ORDER:
            if nid == source_node:
                continue
            tel = telemetry_map.get(nid)
            fc = forecast_map.get(nid)
            if tel is None or fc is None or tel.worker_status == "unreachable":
                continue
            candidates.append((self._node_score(tel, fc), nid))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    def _compute_next_fsm_state(
        self,
        telemetry_map: Dict[str, NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
        fallback_triggered: bool,
    ) -> FSMState:
        if fallback_triggered and any(
            fc.composite_risk_6h >= settings.critical_composite_risk
            or telemetry_map[nid].temperature_c >= settings.max_thermal_temp_c
            for nid, fc in forecast_map.items()
            if nid in telemetry_map
        ):
            return FSMState.EMERGENCY_FALLBACK

        max_risk = max((fc.composite_risk_6h for fc in forecast_map.values()), default=0.0)
        max_temp = max((t.temperature_c for t in telemetry_map.values()), default=0.0)
        max_curtail = max((fc.curtailment_risk_6h for fc in forecast_map.values()), default=0.0)

        if max_temp >= settings.max_thermal_temp_c or max_risk >= settings.critical_composite_risk:
            return FSMState.THERMAL_GUARD
        if max_curtail >= 0.72:
            return FSMState.CURTAILMENT
        if max_risk >= settings.max_composite_risk:
            return FSMState.ADVISORY
        return FSMState.NORMAL

    def verify(
        self,
        plan: ActionPlan,
        telemetry_map: Dict[str, NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
    ) -> VerifierOutcome:
        t0 = time.perf_counter()
        violations: List[str] = []

        src = telemetry_map.get(plan.source_node)
        tgt = telemetry_map.get(plan.target_node)
        src_fc = forecast_map.get(plan.source_node)
        tgt_fc = forecast_map.get(plan.target_node)

        if src is None or src_fc is None:
            violations.append(f"missing telemetry for source node '{plan.source_node}'")
        if tgt is None or tgt_fc is None:
            violations.append(f"missing telemetry for target node '{plan.target_node}'")

        if plan.expected_sla_latency_ms > settings.max_sla_latency_ms:
            violations.append(
                f"SLA latency {plan.expected_sla_latency_ms:.0f}ms > limit {settings.max_sla_latency_ms:.0f}ms"
            )

        if src is not None and src_fc is not None:
            src_voltage_ok = settings.min_voltage_pu <= src.estimated_voltage_pu <= settings.max_voltage_pu
            if plan.action in (OrchestratorAction.HOLD, OrchestratorAction.RESUME):
                if src.temperature_c >= settings.max_thermal_temp_c:
                    violations.append(
                        f"cannot {plan.action.value} on {src.node_id}: temp {src.temperature_c:.1f}C >= {settings.max_thermal_temp_c:.1f}C"
                    )
                if src_fc.composite_risk_6h >= settings.max_composite_risk:
                    violations.append(
                        f"cannot {plan.action.value} on {src.node_id}: risk {src_fc.composite_risk_6h:.2f} >= {settings.max_composite_risk:.2f}"
                    )
                if not src_voltage_ok:
                    violations.append(
                        f"cannot {plan.action.value} on {src.node_id}: voltage {src.estimated_voltage_pu:.3f}pu out of bounds"
                    )

            if plan.action == OrchestratorAction.THROTTLE and src.temperature_c >= settings.max_thermal_temp_c + 4.0 and plan.power_cap_percent > 50:
                violations.append(
                    f"power cap {plan.power_cap_percent}% too high for severe heat ({src.temperature_c:.1f}C)"
                )

        if plan.action == OrchestratorAction.MIGRATE:
            if plan.source_node == plan.target_node:
                violations.append("MIGRATE source_node and target_node must differ")
            elif tgt is not None and tgt_fc is not None and src is not None and src_fc is not None:
                if tgt.worker_status == "unreachable":
                    violations.append(f"MIGRATE target '{tgt.node_id}' is unreachable")
                if tgt.temperature_c >= settings.max_thermal_temp_c:
                    violations.append(
                        f"MIGRATE target '{tgt.node_id}' exceeds thermal cap ({tgt.temperature_c:.1f}C)"
                    )
                if not (settings.min_voltage_pu <= tgt.estimated_voltage_pu <= settings.max_voltage_pu):
                    violations.append(
                        f"MIGRATE target '{tgt.node_id}' voltage {tgt.estimated_voltage_pu:.3f}pu out of bounds"
                    )
                if self._node_score(tgt, tgt_fc) >= self._node_score(src, src_fc) - 0.01:
                    violations.append(
                        f"MIGRATE target '{tgt.node_id}' is not safer/cleaner than '{src.node_id}'"
                    )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        approved = len(violations) == 0
        next_state = self._compute_next_fsm_state(telemetry_map, forecast_map, fallback_triggered=not approved)
        return VerifierOutcome(
            approved=approved,
            status_label="APPROVED" if approved else "REJECTED -> FALLBACK",
            reason="All deterministic thermal, voltage, risk, and SLA bounds passed."
            if approved
            else "; ".join(violations)[:280],
            violations=violations,
            fallback_triggered=not approved,
            verifier_latency_ms=elapsed_ms,
            next_fsm_state=next_state,
        )

    def deterministic_fallback(
        self,
        source_node: str,
        telemetry_map: Dict[str, NodeTelemetry],
        forecast_map: Dict[str, RiskForecast],
        jobs: List[WorkerJob],
        reason_prefix: str,
    ) -> Tuple[ActionPlan, VerifierOutcome]:
        """Pure-Python deterministic rule-based load-shedder guaranteed <50ms."""
        t0 = time.perf_counter()

        src = telemetry_map[source_node]
        src_fc = forecast_map[source_node]
        src_jobs = [j for j in jobs if j.current_node == source_node and j.status != "paused"]
        # Pick highest-impact deferrable/standard job first when migrating
        priority_order = {"deferrable": 0, "standard": 1, "critical": 2}
        src_jobs.sort(key=lambda j: priority_order.get(j.priority, 1))
        chosen_job = src_jobs[0].job_id if src_jobs else None

        voltage_bad = not (settings.min_voltage_pu <= src.estimated_voltage_pu <= settings.max_voltage_pu)
        overloaded = (
            src.temperature_c >= settings.max_thermal_temp_c
            or src_fc.composite_risk_6h >= settings.max_composite_risk
            or voltage_bad
        )

        best_target = self.pick_best_target(source_node, telemetry_map, forecast_map)
        best_better = False
        if best_target is not None:
            best_better = self._node_score(
                telemetry_map[best_target], forecast_map[best_target]
            ) < self._node_score(src, src_fc) - 0.02

        if overloaded and best_target and best_better and chosen_job:
            plan = ActionPlan(
                action=OrchestratorAction.MIGRATE,
                source_node=source_node,  # type: ignore[arg-type]
                target_node=best_target,  # type: ignore[arg-type]
                job_id=chosen_job,
                power_cap_percent=45,
                expected_sla_latency_ms=195.0,
                confidence=0.96,
                rationale=(
                    f"Rule load-shedder migrated {chosen_job} {source_node}->{best_target} "
                    f"({src.temperature_c:.1f}C, risk {src_fc.composite_risk_6h:.2f}, {src.estimated_voltage_pu:.2f}pu)."
                )[:280],
            )
        elif overloaded:
            plan = ActionPlan(
                action=OrchestratorAction.THROTTLE if src.temperature_c < settings.max_thermal_temp_c + 4.0 else OrchestratorAction.PAUSE,
                source_node=source_node,  # type: ignore[arg-type]
                target_node=source_node,  # type: ignore[arg-type]
                job_id=chosen_job,
                power_cap_percent=40 if src.temperature_c < settings.max_thermal_temp_c + 4.0 else 0,
                expected_sla_latency_ms=220.0,
                confidence=0.94,
                rationale=(
                    f"Rule load-shedder capped {source_node} "
                    f"({src.temperature_c:.1f}C, risk {src_fc.composite_risk_6h:.2f}, {src.estimated_voltage_pu:.2f}pu)."
                )[:280],
            )
        elif src.worker_status in ("throttled", "paused") and src_fc.composite_risk_6h < settings.max_composite_risk - 0.12:
            plan = ActionPlan(
                action=OrchestratorAction.RESUME,
                source_node=source_node,  # type: ignore[arg-type]
                target_node=source_node,  # type: ignore[arg-type]
                job_id=chosen_job,
                power_cap_percent=100,
                expected_sla_latency_ms=160.0,
                confidence=0.91,
                rationale=(
                    f"Conditions safe on {source_node} ({src.temperature_c:.1f}C, risk {src_fc.composite_risk_6h:.2f}); resuming capacity."
                )[:280],
            )
        else:
            plan = ActionPlan(
                action=OrchestratorAction.HOLD,
                source_node=source_node,  # type: ignore[arg-type]
                target_node=source_node,  # type: ignore[arg-type]
                job_id=chosen_job,
                power_cap_percent=min(100, src_fc.recommended_max_power_cap_pct),
                expected_sla_latency_ms=150.0,
                confidence=0.92,
                rationale=(
                    f"Mesh steady on {source_node} ({src.temperature_c:.1f}C, risk {src_fc.composite_risk_6h:.2f}, "
                    f"solar {src.shortwave_radiation_wm2:.0f}W/m2)."
                )[:280],
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        next_state = self._compute_next_fsm_state(telemetry_map, forecast_map, fallback_triggered=True)
        outcome = VerifierOutcome(
            approved=False,
            status_label="REJECTED -> FALLBACK",
            reason=f"{reason_prefix} | Deterministic fallback executed in {elapsed_ms:.2f}ms"[:280],
            violations=[reason_prefix[:180]],
            fallback_triggered=True,
            verifier_latency_ms=elapsed_ms,
            next_fsm_state=next_state,
        )
        return plan, outcome

    @staticmethod
    def compute_audit_hash(
        prev_hash: str,
        timestamp_iso: str,
        fsm_state: str,
        decision_source: str,
        plan: ActionPlan,
        verifier: VerifierOutcome,
    ) -> str:
        canonical = json.dumps(
            {
                "prev_hash": prev_hash,
                "ts": timestamp_iso,
                "fsm_state": fsm_state,
                "source": decision_source,
                "plan": plan.model_dump(mode="json"),
                "verifier": {
                    "approved": verifier.approved,
                    "fallback": verifier.fallback_triggered,
                    "next_fsm_state": verifier.next_fsm_state.value,
                },
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
