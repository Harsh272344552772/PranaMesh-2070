import React from "react";
import { ArrowRightLeft, Layers, Pause, Play } from "lucide-react";

const PRIO_STYLE = {
  critical: "text-rose-300 bg-rose-500/10 border-rose-500/30",
  standard: "text-cyan-300 bg-cyan-500/10 border-cyan-500/30",
  deferrable: "text-slate-300 bg-slate-500/15 border-slate-500/30",
};

const STATUS_STYLE = {
  running: "text-emerald-300",
  throttled: "text-amber-300",
  paused: "text-slate-400",
  migrating: "text-violet-300",
  queued: "text-cyan-300",
};

const REGIONS = ["chennai", "namakkal", "london"];

export default function JobQueuePanel({ jobs, busy, onJobAction }) {
  const list = jobs || [];

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col max-h-[430px]">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Layers className="w-4 h-4 text-cyan-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Containerized PyTorch Workloads
          </h2>
        </div>
        <span className="text-[10px] font-mono text-slate-400">
          {list.length} jobs · live tensor matmul
        </span>
      </div>

      <div className="overflow-y-auto space-y-2.5 pr-1">
        {list.map((job) => {
          const otherNodes = REGIONS.filter((n) => n !== job.current_node);
          return (
            <div
              key={job.job_id}
              className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 flex flex-col gap-2"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-white">{job.name}</span>
                    <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${PRIO_STYLE[job.priority] || PRIO_STYLE.standard}`}>
                      {job.priority}
                    </span>
                  </div>
                  <div className="text-[11px] font-mono text-slate-400 mt-0.5 flex flex-wrap gap-x-2">
                    <span>{job.job_id}</span>
                    <span>·</span>
                    <span className="text-cyan-300">node: {job.current_node}</span>
                    <span>·</span>
                    <span className={STATUS_STYLE[job.status] || "text-slate-300"}>
                      {job.status.toUpperCase()} ({job.throttle_percent}%)
                    </span>
                  </div>
                </div>
                <div className="text-right font-mono text-[11px] text-slate-300 shrink-0 tabular-nums">
                  <div>{job.observed_latency_ms.toFixed(0)}ms / {job.sla_latency_ms.toFixed(0)}ms</div>
                  <div className="text-[10px] text-slate-500">
                    {job.iterations_completed} iters · {job.migrations_count} mig
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-slate-800/70">
                {job.status === "paused" ? (
                  <button
                    disabled={busy}
                    onClick={() => onJobAction(job.job_id, { action: "resume" })}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-mono bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/35 text-emerald-200 transition disabled:opacity-50"
                  >
                    <Play className="w-3 h-3" /> Resume
                  </button>
                ) : (
                  <button
                    disabled={busy}
                    onClick={() => onJobAction(job.job_id, { action: "pause" })}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-mono bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 transition disabled:opacity-50"
                  >
                    <Pause className="w-3 h-3" /> Pause
                  </button>
                )}

                <button
                  disabled={busy}
                  onClick={() => onJobAction(job.job_id, { action: "throttle", throttle_percent: 50 })}
                  className="px-2.5 py-1 rounded-lg text-[11px] font-mono bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/35 text-amber-200 transition disabled:opacity-50"
                >
                  Cap 50%
                </button>

                {otherNodes.map((target) => (
                  <button
                    key={target}
                    disabled={busy}
                    onClick={() => onJobAction(job.job_id, { action: "migrate", target_node: target })}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-mono bg-cyan-500/10 hover:bg-cyan-500/20 border border-cyan-500/30 text-cyan-200 transition disabled:opacity-50"
                  >
                    <ArrowRightLeft className="w-3 h-3" /> {target}
                  </button>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
