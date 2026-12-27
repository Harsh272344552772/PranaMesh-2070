import React, { useState } from "react";
import { Activity, Database, DollarSign, Search, ShieldCheck, Zap } from "lucide-react";
import { searchStreamingRag, settleMegaEth } from "../lib/ws";

export default function RealtimeEnginesPanel({ engines, onRefreshEngines }) {
  const [query, setQuery] = useState("chennai heatwave migrate london");
  const [ragResult, setRagResult] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [busy, setBusy] = useState(false);

  const rw = engines?.risingwave;
  const pyth = engines?.pyth;
  const mega = engines?.megaeth;
  const evals = engines?.evals;
  const prices = Object.values(pyth?.prices || {});
  const avg = evals?.averages || {};

  async function handleRagSearch(e) {
    e.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    try {
      setRagResult(await searchStreamingRag(query));
    } finally {
      setBusy(false);
    }
  }

  async function handleSettle() {
    setBusy(true);
    try {
      const r = await settleMegaEth();
      setReceipt(r);
      if (onRefreshEngines) await onRefreshEngines();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Zap className="w-4 h-4 text-amber-300" />
          <h2 className="font-display font-semibold text-sm text-white">
            Streaming Telemetry, Oracles, Settlement & Live LLM Eval
          </h2>
        </div>
        <span className="text-[10px] font-mono text-slate-400">
          RisingWave SQL · Striim RAG · Pyth Hermes · MegaETH · Span Judge
        </span>
      </div>

      {/* Top 3 cards: Pyth Oracle + MegaETH Settlement + Online LLM Eval */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        {/* Pyth Network Oracle */}
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px] font-mono">
            <span className="inline-flex items-center gap-1 text-amber-300 font-semibold">
              <DollarSign className="w-3.5 h-3.5" /> Pyth Network Pull Oracle
            </span>
            <span className="text-slate-500">
              {pyth?.status === "live" ? `${pyth.latency_ms}ms` : pyth?.status || "…"}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-1.5 text-[11px] font-mono">
            {prices.length === 0 ? (
              <div className="col-span-3 text-slate-500 text-[10px]">Pulling Pyth Hermes feeds…</div>
            ) : (
              prices.map((p) => (
                <div key={p.symbol} className="rounded-lg bg-slate-950/70 border border-slate-800 px-2 py-1.5">
                  <div className="text-[9px] text-slate-400">{p.symbol}</div>
                  <div className="text-slate-100 font-semibold tabular-nums">
                    {p.price < 10 ? p.price.toFixed(4) : `$${Math.round(p.price).toLocaleString()}`}
                  </div>
                </div>
              ))
            )}
          </div>
          <div className="text-[10px] font-mono text-slate-400 leading-snug">
            {pyth?.fx_arbitrage_note || "Free off-chain signed price updates for FX arbitrage."}
          </div>
        </div>

        {/* MegaETH Sub-Second Settlement */}
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px] font-mono">
            <span className="inline-flex items-center gap-1 text-violet-300 font-semibold">
              <Activity className="w-3.5 h-3.5" /> MegaETH Settlement Layer
            </span>
            <span className={mega?.status === "live" ? "text-emerald-300" : "text-slate-500"}>
              {mega?.status === "live" ? `${mega.latency_ms}ms` : mega?.status || "…"}
            </span>
          </div>
          <div className="text-[11px] font-mono text-slate-300 space-y-0.5 tabular-nums">
            <div>
              Block: <span className="text-white font-semibold">{mega?.latest_block?.toLocaleString() ?? "--"}</span>
            </div>
            <div>
              Gas: <span className="text-cyan-300">{mega?.gas_price_gwei ?? "--"} Gwei</span>
            </div>
          </div>
          <button
            disabled={busy}
            onClick={handleSettle}
            className="w-full py-1.5 rounded-lg text-[11px] font-mono font-semibold bg-violet-500/15 hover:bg-violet-500/25 border border-violet-500/40 text-violet-200 transition disabled:opacity-50"
          >
            Settle Compute-Credit Receipt
          </button>
          {receipt && (
            <div className="text-[10px] font-mono text-emerald-300 truncate" title={receipt.receipt_hash}>
              Settled {receipt.receipt_hash.slice(0, 16)}… ({receipt.carbon_saved_gco2} gCO₂)
            </div>
          )}
        </div>

        {/* Online Span-Attached LLM Eval */}
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px] font-mono">
            <span className="inline-flex items-center gap-1 text-emerald-300 font-semibold">
              <ShieldCheck className="w-3.5 h-3.5" /> Online LLM Span Judge
            </span>
            <span className="text-slate-400 tabular-nums">
              {evals?.pass_rate_pct ?? 100}% · P99 {evals?.p99_eval_ms ?? 0}ms
            </span>
          </div>
          <div className="space-y-1.5">
            <EvalBar label="Safety" value={avg.safety ?? 0} color="bg-emerald-400" />
            <EvalBar label="Precision" value={avg.precision ?? 0} color="bg-cyan-400" />
            <EvalBar label="Carbon" value={avg.carbon ?? 0} color="bg-amber-400" />
            <EvalBar label="SLA" value={avg.sla ?? 0} color="bg-violet-400" />
          </div>
        </div>
      </div>

      {/* Bottom 2 columns: RisingWave SQL Window + Striim Streaming RAG */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {/* RisingWave-Compatible SQL Arbitrage Ranking */}
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px] font-mono">
            <span className="inline-flex items-center gap-1 text-cyan-300 font-semibold">
              <Database className="w-3.5 h-3.5" /> RisingWave SQL Arbitrage Window
            </span>
            <span className="text-slate-500 tabular-nums">{rw?.latency_ms ?? 0}ms query</span>
          </div>
          <div className="grid grid-cols-3 gap-2 text-[10px] font-mono">
            {(rw?.arbitrage || []).map((row, idx) => (
              <div
                key={row.node_id}
                className={`rounded-lg px-2.5 py-2 border ${
                  idx === 0
                    ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-200"
                    : "bg-slate-950/70 border-slate-800 text-slate-300"
                }`}
              >
                <div className="font-semibold uppercase">
                  #{idx + 1} {row.node_id}
                </div>
                <div className="tabular-nums mt-0.5">cost {row.dispatch_cost_score}</div>
                <div className="text-slate-500 tabular-nums">
                  {row.avg_carbon_gco2}g · {row.avg_temp_c}°C
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Striim Streaming Vector RAG */}
        <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-2">
          <form onSubmit={handleRagSearch} className="flex items-center gap-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search live grid incident RAG…"
              className="flex-1 rounded-lg bg-slate-950 border border-slate-800 px-2.5 py-1 text-[11px] font-mono text-slate-200 focus:outline-none focus:border-cyan-500"
            />
            <button
              disabled={busy}
              type="submit"
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-mono bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/40 text-cyan-200"
            >
              <Search className="w-3 h-3" /> RAG
            </button>
          </form>
          {ragResult ? (
            <div className="space-y-1 max-h-[82px] overflow-y-auto text-[10px] font-mono">
              {ragResult.hits.map((h) => (
                <div key={h.doc_id} className="rounded bg-slate-950/70 px-2 py-1 text-slate-300">
                  <span className="text-cyan-300">[{h.score}]</span> {h.text}
                </div>
              ))}
            </div>
          ) : (
            <div className="text-[10px] font-mono text-slate-500">
              Striim-pattern in-flight embeddings over live incidents & runbooks. Click RAG to search.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function EvalBar({ label, value, color }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div className="flex items-center gap-2 text-[10px] font-mono">
      <span className="w-16 text-slate-400">{label}</span>
      <div className="flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="w-8 text-right text-slate-200 tabular-nums">{pct}%</span>
    </div>
  );
}
