import React, { useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { TrendingUp } from "lucide-react";

const COLORS = {
  chennai: "#fb7185",
  namakkal: "#fbbf24",
  london: "#22d3ee",
};

export default function RiskChart({ forecasts, rollingHistory }) {
  const [mode, setMode] = useState("live"); // "live" | "forecast"
  const map = Object.fromEntries((forecasts || []).map((f) => [f.node_id, f]));
  const forecastData = [0, 1, 2, 3, 4, 5].map((idx) => ({
    label: `+${idx + 1}h`,
    chennai: Math.round((map.chennai?.trajectory_6h?.[idx] ?? 0) * 100),
    namakkal: Math.round((map.namakkal?.trajectory_6h?.[idx] ?? 0) * 100),
    london: Math.round((map.london?.trajectory_6h?.[idx] ?? 0) * 100),
  }));

  const liveData = rollingHistory || [];

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2">
          <TrendingUp className="w-4 h-4 text-cyan-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            {mode === "live"
              ? `Live Rolling Risk Stream (${liveData.length}/45 ticks)`
              : "PyTorch 6-Hour Risk Trajectory"}
          </h2>
        </div>

        <div className="flex items-center gap-1 bg-slate-900/90 border border-slate-800 rounded-lg p-0.5 text-[10px] font-mono">
          <button
            onClick={() => setMode("live")}
            className={`px-2 py-0.5 rounded-md transition ${
              mode === "live" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Live 2s
          </button>
          <button
            onClick={() => setMode("forecast")}
            className={`px-2 py-0.5 rounded-md transition ${
              mode === "forecast" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            6h LSTM
          </button>
        </div>
      </div>

      <div className="w-full h-[250px]">
        <ResponsiveContainer width="100%" height="100%">
          {mode === "live" ? (
            <LineChart data={liveData} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e2a44" />
              <XAxis dataKey="label" tick={{ fill: "#94a3b8", fontSize: 10, fontFamily: "JetBrains Mono" }} minTickGap={18} />
              <YAxis
                domain={[0, 100]}
                tickFormatter={(v) => `${v}%`}
                tick={{ fill: "#94a3b8", fontSize: 11, fontFamily: "JetBrains Mono" }}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0b1120",
                  border: "1px solid #334155",
                  borderRadius: "10px",
                  fontSize: "12px",
                  fontFamily: "JetBrains Mono",
                }}
                formatter={(value, name) => [`${value}%`, name.toUpperCase()]}
              />
              <Legend wrapperStyle={{ fontSize: "11px", fontFamily: "JetBrains Mono" }} />
              <ReferenceLine y={72} stroke="#f59e0b" strokeDasharray="4 4" label={{ value: "Guard 72%", fill: "#fbbf24", fontSize: 10, position: "insideTopRight" }} />
              <Line isAnimationActive={false} type="monotone" dataKey="chennai" name="Chennai" stroke={COLORS.chennai} strokeWidth={2} dot={false} />
              <Line isAnimationActive={false} type="monotone" dataKey="namakkal" name="Namakkal" stroke={COLORS.namakkal} strokeWidth={2} dot={false} />
              <Line isAnimationActive={false} type="monotone" dataKey="london" name="London" stroke={COLORS.london} strokeWidth={2} dot={false} />
            </LineChart>
          ) : (
            <AreaChart data={forecastData} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
              <defs>
                {Object.entries(COLORS).map(([k, color]) => (
                  <linearGradient key={k} id={`grad-${k}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor={color} stopOpacity={0.28} />
                    <stop offset="95%" stopColor={color} stopOpacity={0.02} />
                  </linearGradient>
                ))}
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e2a44" />
              <XAxis dataKey="label" tick={{ fill: "#94a3b8", fontSize: 11, fontFamily: "JetBrains Mono" }} />
              <YAxis
                domain={[0, 100]}
                tickFormatter={(v) => `${v}%`}
                tick={{ fill: "#94a3b8", fontSize: 11, fontFamily: "JetBrains Mono" }}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0b1120",
                  border: "1px solid #334155",
                  borderRadius: "10px",
                  fontSize: "12px",
                  fontFamily: "JetBrains Mono",
                }}
                formatter={(value, name) => [`${value}%`, name.toUpperCase()]}
              />
              <Legend wrapperStyle={{ fontSize: "11px", fontFamily: "JetBrains Mono" }} />
              <ReferenceLine y={72} stroke="#f59e0b" strokeDasharray="4 4" label={{ value: "Guard 72%", fill: "#fbbf24", fontSize: 10, position: "insideTopRight" }} />
              <ReferenceLine y={85} stroke="#f43f5e" strokeDasharray="4 4" />
              <Area type="monotone" dataKey="chennai" name="Chennai" stroke={COLORS.chennai} fill="url(#grad-chennai)" strokeWidth={2} />
              <Area type="monotone" dataKey="namakkal" name="Namakkal" stroke={COLORS.namakkal} fill="url(#grad-namakkal)" strokeWidth={2} />
              <Area type="monotone" dataKey="london" name="London" stroke={COLORS.london} fill="url(#grad-london)" strokeWidth={2} />
            </AreaChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
