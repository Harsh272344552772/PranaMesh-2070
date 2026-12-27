import React from "react";
import { ArrowRight, CheckCircle2, Hash, ShieldAlert } from "lucide-react";

const ACTION_COLOR = {
  HOLD: "text-cyan-300 bg-cyan-500/15 border-cyan-500/35",
  THROTTLE: "text-amber-300 bg-amber-500/15 border-amber-500/35",
  PAUSE: "text-rose-300 bg-rose-500/15 border-rose-500/35",
  RESUME: "text-emerald-300 bg-emerald-500/15 border-emerald-500/35",
  MIGRATE: "text-violet-300 bg-violet-500/15 border-violet-500/40",
};

export default function DecisionTrace({ audits }) {
  const list = audits || [];

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col max-h-[430px]">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Hash className="w-4 h-4 text-emerald-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Nemotron 3 Ultra & FSM Audit Log
          </h2>
        </div>
        <span className="text-[10px] font-mono text-slate-400">
          SHA-256 Chained · PostgreSQL
        </span>
      </div>

      <div className="overflow-y-auto space-y-2.5 pr-1">
        {list.length === 0 ? (
          <div className="text-xs font-mono text-slate-500 py-10 text-center">
            Waiting for first orchestration decision cycle...
          </div>
        ) : (
          list.map((audit) => {
            const p = audit.action_plan;
            const v = audit.verifier;
            const ts = new Date(audit.created_at).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            });
            return (
              <div
                key={audit.audit_id}
                className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 space-y-1.5 hover:border-slate-700 transition"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-mono font-semibold border ${ACTION_COLOR[p.action] || ACTION_COLOR.HOLD}`}>
                      {p.action}
                    </span>
                    <span className="text-[11px] font-mono text-slate-200 inline-flex items-center gap-1">
                      {p.source_node}
                      {p.target_node !== p.source_node && (
                        <>
                          <ArrowRight className="w-3 h-3 text-emerald-400" />
                          {p.target_node}
                        </>
                      )}
                    </span>
                    <span className="text-[10px] font-mono text-slate-400">
                      cap {p.power_cap_percent}%
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5 text-[10px] font-mono">
                    {v.approved ? (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/35">
                        <CheckCircle2 className="w-3 h-3" /> APPROVED
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/35">
                        <ShieldAlert className="w-3 h-3" /> FALLBACK
                      </span>
                    )}
                    <span className="text-slate-500">{ts}</span>
                  </div>
                </div>

                <p className="text-xs text-slate-300 leading-relaxed">{p.rationale}</p>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-800/70 text-[10px] font-mono text-slate-500">
                  <span>
                    {audit.decision_source} · verifier {v.verifier_latency_ms.toFixed(2)}ms · llm {audit.llm_latency_ms.toFixed(0)}ms · {audit.prompt_chars} chars
                  </span>
                  <span className="text-cyan-400/80" title={`Prev: ${audit.prev_hash}\nHash: ${audit.sha256_hash}`}>
                    #{audit.sha256_hash.slice(0, 12)}…
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
