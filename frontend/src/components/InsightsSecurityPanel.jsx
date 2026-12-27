import React from "react";
import { BarChart3, Download, Globe2, Lock, Sparkles } from "lucide-react";
import { getOpenDataCsvUrl } from "../lib/ws";

export default function InsightsSecurityPanel({ analytics, security, briefing }) {
  const impact = analytics?.carbon_impact || {};
  const corr = analytics?.correlations || {};
  const anomalies = analytics?.anomalies || [];

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <BarChart3 className="w-4 h-4 text-emerald-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Data Science, GenAI Briefing & Zero-Trust Security
          </h2>
        </div>
        <a
          href={getOpenDataCsvUrl()}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-mono bg-slate-800 hover:bg-slate-700 border border-slate-700 text-cyan-200 transition"
        >
          <Download className="w-3 h-3" /> Open Data CSV (CC-BY-4.0)
        </a>
      </div>

      {/* GenAI Executive Briefing */}
      <div className="rounded-xl bg-gradient-to-r from-cyan-500/10 via-slate-900/80 to-emerald-500/10 border border-cyan-500/25 p-3">
        <div className="flex items-center justify-between text-[10px] font-mono text-cyan-300 mb-1">
          <span className="inline-flex items-center gap-1">
            <Sparkles className="w-3 h-3" /> GenAI Grid Briefing
          </span>
          <span className="text-slate-400">{briefing?.source || "loading..."}</span>
        </div>
        <p className="text-xs text-slate-200 leading-relaxed">
          {briefing?.briefing || "Analyzing live Open-Meteo, UK Carbon, and PyTorch telemetry..."}
        </p>
      </div>

      {/* Data Science metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px] font-mono">
        <Stat label="Carbon Avoided" value={`${impact.carbon_saved_gco2_kwh ?? 0} g`} sub={`${impact.reduction_percent ?? 0}% vs baseline`} accent="text-emerald-300" />
        <Stat label="GSF SCI Score" value={`${impact.sci_gco2_per_1k_iters ?? 0}`} sub="gCO₂eq / 1k iters" accent="text-cyan-300" />
        <Stat label="Temp ↔ Risk r" value={corr.temp_vs_risk != null ? corr.temp_vs_risk.toFixed(2) : "--"} sub="Pearson corr" accent="text-amber-300" />
        <Stat label="Solar ↔ Carbon r" value={corr.solar_vs_carbon != null ? corr.solar_vs_carbon.toFixed(2) : "--"} sub={`${anomalies.length} anomalies`} accent="text-violet-300" />
      </div>

      {/* Cybersecurity & Open Innovation row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1 border-t border-slate-800/80 text-[11px] font-mono">
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 px-3 py-2 flex flex-col gap-0.5">
          <span className="inline-flex items-center gap-1 text-[10px] text-rose-300">
            <Lock className="w-3 h-3" /> Zero-Trust Cybersecurity
          </span>
          <span className="text-slate-200">
            Blocked: {security?.blocked_requests ?? 0} · Prompt-sanitized: {security?.sanitized_inputs ?? 0}
          </span>
          <span className="text-[10px] text-slate-500">
            {security?.rate_limit || "45 req / 60s"} · Sig verified: {security?.verified_signatures ?? 0}
          </span>
        </div>

        <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 px-3 py-2 flex flex-col gap-0.5">
          <span className="inline-flex items-center gap-1 text-[10px] text-cyan-300">
            <Globe2 className="w-3 h-3" /> Open Innovation & Cloud
          </span>
          <span className="text-slate-200">
            ISO/IEC 21031 SCI · OpenAPI 3.1 · K8s HPA
          </span>
          <span className="text-[10px] text-slate-500">
            Prometheus /metrics · 0 hardware / no IoT
          </span>
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, sub, accent }) {
  return (
    <div className="rounded-xl bg-slate-900/75 border border-slate-800/80 px-2.5 py-2">
      <div className="text-[10px] text-slate-400 truncate">{label}</div>
      <div className={`text-sm font-semibold tabular-nums mt-0.5 ${accent}`}>{value}</div>
      <div className="text-[9px] text-slate-500 truncate">{sub}</div>
    </div>
  );
}
