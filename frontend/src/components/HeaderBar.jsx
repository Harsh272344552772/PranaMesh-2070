import React from "react";
import { Activity, Cpu, Flame, MapPin, RefreshCw, ShieldCheck, Sun, Zap, ZapOff } from "lucide-react";

const FSM_STYLES = {
  NORMAL: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  ADVISORY: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  CURTAILMENT: "bg-cyan-500/15 text-cyan-300 border-cyan-500/40",
  THERMAL_GUARD: "bg-orange-500/15 text-orange-300 border-orange-500/40",
  EMERGENCY_FALLBACK: "bg-rose-500/20 text-rose-300 border-rose-500/50 animate-pulse",
};

export default function HeaderBar({
  wsStatus,
  rttMs,
  snapshot,
  busy,
  gpsActive,
  onToggleGps,
  onShock,
  onClearShocks,
  onRefresh,
}) {
  const fsmState = snapshot?.fsm_state || "NORMAL";
  const hasShock = Object.keys(snapshot?.active_shocks || {}).length > 0;
  const wsDot =
    wsStatus === "live"
      ? "bg-emerald-400 shadow-[0_0_8px_#34d399]"
      : wsStatus === "connecting" || wsStatus === "reconnecting"
      ? "bg-amber-400 animate-pulse"
      : "bg-rose-400";

  return (
    <header className="panel-card rounded-2xl px-5 py-4 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
      <div className="flex items-start sm:items-center gap-4">
        <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-cyan-400/25 via-sky-500/15 to-emerald-400/20 border border-cyan-400/35 flex items-center justify-center shrink-0">
          <Zap className="w-5 h-5 text-cyan-300" />
        </div>
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-display text-xl sm:text-2xl font-bold tracking-tight text-white">
              PranaMesh <span className="text-cyan-400">2070</span>
            </h1>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-mono font-semibold border tracking-wide ${
                FSM_STYLES[fsmState] || FSM_STYLES.NORMAL
              }`}
            >
              FSM: {fsmState}
            </span>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-slate-800/80 border border-slate-700/70 text-slate-300 tabular-nums">
              <span className={`w-2 h-2 rounded-full ${wsDot}`} />
              {wsStatus.toUpperCase()}
              {wsStatus === "live" && rttMs != null ? ` · ${rttMs}ms RTT` : ""}
              {snapshot?.tick != null ? ` · Tick #${snapshot.tick}` : ""}
            </span>
            {snapshot?.fast_loop_ms != null && (
              <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-cyan-500/10 border border-cyan-500/30 text-cyan-300 tabular-nums">
                {snapshot.loop_tier?.toUpperCase() || "FAST"} {snapshot.fast_loop_ms.toFixed(0)}ms
                {snapshot.llm_in_flight ? " · LLM…" : ""}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="inline-flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              Deterministic Physics Verifier
            </span>
            <span className="inline-flex items-center gap-1">
              <Cpu className="w-3.5 h-3.5 text-cyan-400" />
              {snapshot?.llm_enabled
                ? `Model: ${snapshot.nemotron_model?.split("/").pop() || "nemotron"}`
                : "Rule Fallback Active (<50ms)"}
            </span>
            <span className="inline-flex items-center gap-1 font-mono text-slate-500">
              <Activity className="w-3.5 h-3.5" />
              Host CPU {snapshot?.host_cpu_percent ?? 0}% · RAM {snapshot?.host_ram_percent ?? 0}%
            </span>
            {snapshot?.local_gps?.temperature_c != null && (
              <span className="inline-flex items-center gap-1 font-mono text-emerald-300/90">
                <MapPin className="w-3 h-3" />
                GPS {snapshot.local_gps.temperature_c}°C ({snapshot.local_gps.latitude.toFixed(2)}, {snapshot.local_gps.longitude.toFixed(2)})
              </span>
            )}
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={() => onShock("chennai", "heatwave", 14)}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/40 text-rose-200 transition disabled:opacity-50"
          title="Inject +14°C heatwave onto Chennai node"
        >
          <Flame className="w-3.5 h-3.5" />
          Heatwave Chennai (+14°C)
        </button>

        <button
          onClick={() => onShock("namakkal", "curtailment", 0)}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/40 text-amber-200 transition disabled:opacity-50"
          title="Simulate renewable solar curtailment surge in Namakkal"
        >
          <Sun className="w-3.5 h-3.5" />
          Solar Curtailment
        </button>

        <button
          onClick={() => onShock("chennai", "voltage_sag", 0)}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-violet-500/15 hover:bg-violet-500/25 border border-violet-500/40 text-violet-200 transition disabled:opacity-50"
          title="Simulate grid voltage sag (<0.94pu) in Chennai"
        >
          <ZapOff className="w-3.5 h-3.5" />
          Voltage Sag
        </button>

        {hasShock && (
          <button
            onClick={onClearShocks}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/40 text-emerald-200 transition disabled:opacity-50"
          >
            Clear Shocks
          </button>
        )}

        <button
          onClick={onToggleGps}
          className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold border transition ${
            gpsActive
              ? "bg-emerald-500/20 border-emerald-400/50 text-emerald-200"
              : "bg-slate-800/80 hover:bg-slate-700/80 border-slate-700 text-slate-300"
          }`}
          title="Stream browser GPS coordinates (watchPosition) for live local weather context"
        >
          <MapPin className="w-3.5 h-3.5" />
          {gpsActive ? "GPS Live" : "Watch GPS"}
        </button>

        <button
          onClick={onRefresh}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-400/40 text-cyan-200 transition disabled:opacity-50"
          title="Force live API poll and orchestration cycle"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
          Orchestrate
        </button>
      </div>
    </header>
  );
}
