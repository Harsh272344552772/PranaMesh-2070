import React from "react";
import { GitBranch } from "lucide-react";

const COORDS = {
  chennai: { x: 430, y: 185, label: "Chennai", sub: "13.08°N" },
  namakkal: { x: 255, y: 215, label: "Namakkal", sub: "11.22°N" },
  london: { x: 145, y: 68, label: "London", sub: "51.51°N" },
};

const LINKS = [
  ["chennai", "namakkal"],
  ["chennai", "london"],
  ["namakkal", "london"],
];

function nodeColor(risk, shock) {
  if (shock || risk >= 0.85) return "#fb7185";
  if (risk >= 0.72) return "#fb923c";
  if (risk >= 0.45) return "#fbbf24";
  return "#22d3ee";
}

export default function MeshTopology({ nodes, forecasts, latestAudit }) {
  const forecastMap = Object.fromEntries((forecasts || []).map((f) => [f.node_id, f]));
  const nodeMap = Object.fromEntries((nodes || []).map((n) => [n.node_id, n]));
  const plan = latestAudit?.action_plan;
  const activeMigration = plan?.action === "MIGRATE" && plan.source_node !== plan.target_node;

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-cyan-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Autonomous Mesh Topology
          </h2>
        </div>
        <span className="text-[10px] font-mono text-slate-400">
          {activeMigration
            ? `MIGRATING: ${plan.source_node.toUpperCase()} → ${plan.target_node.toUpperCase()}`
            : `ACTION: ${plan?.action || "HOLD"}`}
        </span>
      </div>

      <div className="relative w-full h-[250px] rounded-xl bg-[#070b14] border border-slate-800/80 overflow-hidden">
        <svg viewBox="0 0 560 270" className="w-full h-full">
          <defs>
            <radialGradient id="meshGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.16" />
              <stop offset="100%" stopColor="#22d3ee" stopOpacity="0" />
            </radialGradient>
            <marker
              id="arrowMigrate"
              markerWidth="8"
              markerHeight="8"
              refX="6"
              refY="3"
              orient="auto"
            >
              <path d="M0,0 L0,6 L7,3 z" fill="#34d399" />
            </marker>
          </defs>

          {/* Subtle latitude arcs */}
          <ellipse cx="280" cy="145" rx="235" ry="102" fill="none" stroke="#1e2a44" strokeDasharray="3 5" strokeOpacity="0.6" />
          <ellipse cx="280" cy="145" rx="145" ry="62" fill="none" stroke="#1e2a44" strokeDasharray="2 6" strokeOpacity="0.45" />

          {/* Mesh links */}
          {LINKS.map(([a, b]) => {
            const p1 = COORDS[a];
            const p2 = COORDS[b];
            const isActive =
              activeMigration &&
              ((plan.source_node === a && plan.target_node === b) ||
                (plan.source_node === b && plan.target_node === a));
            const start = activeMigration && plan.source_node === b ? p2 : p1;
            const end = activeMigration && plan.source_node === b ? p1 : p2;

            return (
              <g key={`${a}-${b}`}>
                <line
                  x1={start.x}
                  y1={start.y}
                  x2={end.x}
                  y2={end.y}
                  stroke={isActive ? "#34d399" : "#334155"}
                  strokeWidth={isActive ? 2.6 : 1.3}
                  strokeDasharray={isActive ? "8 6" : "4 5"}
                  className={isActive ? "animate-flow" : ""}
                  markerEnd={isActive ? "url(#arrowMigrate)" : undefined}
                />
              </g>
            );
          })}

          {/* Nodes */}
          {Object.entries(COORDS).map(([id, c]) => {
            const n = nodeMap[id];
            const f = forecastMap[id];
            const color = nodeColor(f?.composite_risk_6h ?? 0, n?.shock_active);
            const activeJobs = n?.active_jobs ?? 0;

            return (
              <g key={id} transform={`translate(${c.x}, ${c.y})`}>
                <circle r="38" fill="url(#meshGlow)" />
                <circle r="22" fill="#0c1426" stroke={color} strokeWidth="2.2" />
                {n?.shock_active && (
                  <circle r="28" fill="none" stroke="#fb7185" strokeWidth="1.5" strokeOpacity="0.7">
                    <animate attributeName="r" from="22" to="38" dur="1.5s" repeatCount="indefinite" />
                    <animate attributeName="opacity" from="0.8" to="0" dur="1.5s" repeatCount="indefinite" />
                  </circle>
                )}
                <text textAnchor="middle" y="-2" fill="#f8fafc" fontSize="11" fontFamily="JetBrains Mono" fontWeight="700">
                  {activeJobs}J
                </text>
                <text textAnchor="middle" y="11" fill={color} fontSize="8.5" fontFamily="JetBrains Mono">
                  {n ? `${Math.round(n.temperature_c)}°C` : "--"}
                </text>
                <text textAnchor="middle" y="38" fill="#e2e8f0" fontSize="11" fontFamily="Space Grotesk" fontWeight="600">
                  {c.label}
                </text>
                <text textAnchor="middle" y="50" fill="#64748b" fontSize="9" fontFamily="JetBrains Mono">
                  {c.sub} · {f ? `${Math.round(f.composite_risk_6h * 100)}% risk` : ""}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
