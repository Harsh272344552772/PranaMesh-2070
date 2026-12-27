import React from "react";
import { AlertTriangle, Cloud, Cpu, Gauge, Sun, Thermometer, Wind, Zap } from "lucide-react";

function riskBadge(score) {
  if (score >= 0.85) return { label: "CRITICAL", cls: "text-rose-300 bg-rose-500/15 border-rose-500/40" };
  if (score >= 0.72) return { label: "HIGH", cls: "text-orange-300 bg-orange-500/15 border-orange-500/40" };
  if (score >= 0.45) return { label: "MODERATE", cls: "text-amber-300 bg-amber-500/15 border-amber-500/40" };
  return { label: "SAFE", cls: "text-emerald-300 bg-emerald-500/15 border-emerald-500/40" };
}

function workerBadge(status) {
  switch (status) {
    case "running":
      return "text-emerald-300 bg-emerald-500/10 border-emerald-500/30";
    case "throttled":
      return "text-amber-300 bg-amber-500/10 border-amber-500/30";
    case "paused":
      return "text-slate-300 bg-slate-500/15 border-slate-500/30";
    default:
      return "text-rose-300 bg-rose-500/15 border-rose-500/30";
  }
}

export default function NodeCard({ node, forecast }) {
  const risk = forecast?.composite_risk_6h ?? 0;
  const badge = riskBadge(risk);
  const riskPct = Math.round(risk * 100);
  const barColor =
    risk >= 0.85
      ? "bg-gradient-to-r from-orange-500 to-rose-500"
      : risk >= 0.72
      ? "bg-gradient-to-r from-amber-400 to-orange-500"
      : risk >= 0.45
      ? "bg-gradient-to-r from-cyan-400 to-amber-400"
      : "bg-gradient-to-r from-emerald-400 to-cyan-400";

  const voltageOutOfBand = node.estimated_voltage_pu < 0.94 || node.estimated_voltage_pu > 1.06;

  return (
    <div
      className={`panel-card rounded-2xl p-4 flex flex-col gap-3 transition ${
        node.shock_active ? "ring-1 ring-rose-500/50" : "hover:border-cyan-500/40"
      }`}
    >
      {/* Top row */}
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="font-display font-semibold text-base text-white">
              {node.region_label}
            </h3>
            <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold border ${workerBadge(node.worker_status)}`}>
              {node.worker_status.toUpperCase()} {node.worker_status !== "unreachable" ? `${node.throttle_percent}%` : ""}
            </span>
          </div>
          <p className="text-[11px] font-mono text-slate-400 mt-0.5">
            worker-{node.node_id} · {node.latitude.toFixed(2)}°, {node.longitude.toFixed(2)}°
          </p>
        </div>

        <span className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold border ${badge.cls}`}>
          {badge.label} {riskPct}%
        </span>
      </div>

      {node.shock_active && (
        <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-rose-500/15 border border-rose-500/35 text-[11px] font-mono text-rose-200">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          SHOCK ACTIVE: {node.shock_type?.toUpperCase()}
          {node.shock_delta_c > 0 ? ` (+${node.shock_delta_c.toFixed(1)}°C)` : ""}
        </div>
      )}

      {/* Telemetry grid */}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        <Metric
          icon={<Thermometer className="w-3.5 h-3.5 text-orange-300" />}
          label="Temp"
          value={`${node.temperature_c.toFixed(1)}°C`}
          alert={node.temperature_c >= 40}
        />
        <Metric
          icon={<Sun className="w-3.5 h-3.5 text-amber-300" />}
          label="Solar"
          value={`${Math.round(node.shortwave_radiation_wm2)} W/m²`}
        />
        <Metric
          icon={<Wind className="w-3.5 h-3.5 text-sky-300" />}
          label="Wind"
          value={`${node.wind_speed_kmh.toFixed(1)} km/h`}
        />
        <Metric
          icon={<Cloud className="w-3.5 h-3.5 text-emerald-300" />}
          label="Carbon"
          value={node.carbon_intensity_gco2 != null ? `${Math.round(node.carbon_intensity_gco2)} g` : "N/A"}
          sub={node.carbon_index}
        />
        <Metric
          icon={<Zap className="w-3.5 h-3.5 text-violet-300" />}
          label="Bus Volt"
          value={`${node.estimated_voltage_pu.toFixed(3)} pu`}
          alert={voltageOutOfBand}
        />
        <Metric
          icon={<Cpu className="w-3.5 h-3.5 text-cyan-300" />}
          label="CPU / RAM"
          value={`${Math.round(node.cpu_percent)}% / ${Math.round(node.ram_percent)}%`}
        />
      </div>

      {/* PyTorch 6h risk gauge */}
      <div className="pt-1">
        <div className="flex items-center justify-between text-[11px] font-mono mb-1.5">
          <span className="text-slate-400 flex items-center gap-1">
            <Gauge className="w-3 h-3 text-cyan-400" />
            PyTorch 6h Risk
          </span>
          <span className="text-slate-200 tabular-nums">
            Therm {Math.round((forecast?.thermal_risk_6h ?? 0) * 100)}% · Curt {Math.round((forecast?.curtailment_risk_6h ?? 0) * 100)}%
          </span>
        </div>
        <div className="h-2 rounded-full bg-slate-800/90 overflow-hidden">
          <div
            className={`h-full rounded-full transition-all duration-500 ${barColor}`}
            style={{ width: `${Math.max(4, riskPct)}%` }}
          />
        </div>
      </div>

      {/* Footer metadata */}
      <div className="flex flex-wrap items-center justify-between gap-1 text-[10px] font-mono text-slate-500 border-t border-slate-800/80 pt-2">
        <span>
          {node.active_jobs} job{node.active_jobs === 1 ? "" : "s"} · {node.avg_latency_ms.toFixed(0)}ms
          {node.us_aqi != null ? ` · AQI ${Math.round(node.us_aqi)}` : ""}
          {node.distance_km != null ? ` · ${Math.round(node.distance_km).toLocaleString()}km` : ""}
        </span>
        <span className="truncate max-w-[175px]" title={`${node.weather_source} | ${node.aqi_source} | ${node.carbon_source}`}>
          {node.weather_source === "open-meteo-live" ? "Open-Meteo Live" : node.weather_source}
          {node.carbon_source === "uk-carbon-api-live" ? " · UK Grid Live" : ""}
        </span>
      </div>
    </div>
  );
}

function Metric({ icon, label, value, sub, alert = false }) {
  return (
    <div
      className={`rounded-xl px-2.5 py-2 border ${
        alert
          ? "bg-rose-500/10 border-rose-500/40"
          : "bg-slate-900/65 border-slate-800/80"
      }`}
    >
      <div className="flex items-center gap-1 text-[10px] font-mono text-slate-400">
        {icon}
        <span>{label}</span>
      </div>
      <div className={`text-xs font-mono font-semibold mt-0.5 tabular-nums ${alert ? "text-rose-200" : "text-slate-100"}`}>
        {value}
      </div>
      {sub && <div className="text-[9px] font-mono text-slate-500 uppercase">{sub}</div>}
    </div>
  );
}
