import React from "react";
import { Compass, MapPin, Navigation, Radio, Wind } from "lucide-react";

export default function GeoLocationPanel({
  localGps,
  nodes,
  feedStatus,
  gpsActive,
  onToggleGps,
}) {
  const feeds = Object.values(feedStatus || {});
  const nearest = localGps?.nearest_node;

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <MapPin className="w-4 h-4 text-emerald-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Live Geolocation & Real-Time API Feeds
          </h2>
        </div>

        <button
          onClick={onToggleGps}
          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[10px] font-mono border transition ${
            gpsActive
              ? "bg-emerald-500/20 border-emerald-400/50 text-emerald-200"
              : "bg-slate-800 hover:bg-slate-700 border-slate-700 text-slate-200"
          }`}
        >
          <Navigation className="w-3 h-3" />
          {gpsActive ? "Browser GPS Active" : "Upgrade to Browser GPS"}
        </button>
      </div>

      {/* Operator Live Geolocation Card */}
      <div className="rounded-xl bg-slate-900/75 border border-slate-800/90 p-3 grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-1.5 text-[10px] font-mono text-emerald-300 uppercase tracking-wide">
            <Compass className="w-3 h-3" />
            {localGps?.source || "detecting location..."}
          </div>
          <div className="font-display font-semibold text-base text-white">
            {localGps?.label || "Resolving operator coordinates…"}
          </div>
          <div className="text-[11px] font-mono text-slate-400 tabular-nums">
            {localGps
              ? `${localGps.latitude.toFixed(4)}°, ${localGps.longitude.toFixed(4)}° · ${localGps.timezone || "UTC"}`
              : "Contacting ipwho.is / geojs.io"}
          </div>
          {localGps && (
            <div className="flex flex-wrap items-center gap-3 text-[11px] font-mono text-slate-300 pt-1">
              {localGps.temperature_c != null && <span>Temp: {localGps.temperature_c}°C</span>}
              {localGps.shortwave_radiation_wm2 != null && <span>Solar: {localGps.shortwave_radiation_wm2} W/m²</span>}
              {localGps.us_aqi != null && (
                <span className="inline-flex items-center gap-1 text-cyan-300">
                  <Wind className="w-3 h-3" /> AQI {Math.round(localGps.us_aqi)}
                </span>
              )}
              {localGps.pm2_5 != null && <span className="text-slate-400">PM2.5 {localGps.pm2_5} µg/m³</span>}
            </div>
          )}
        </div>

        {/* Haversine Distances to Compute Nodes */}
        <div className="space-y-1.5">
          <div className="text-[10px] font-mono text-slate-400 uppercase tracking-wide">
            Distance & Est. Fiber RTT to Nodes
          </div>
          <div className="grid grid-cols-3 gap-2">
            {(nodes || []).map((n) => {
              const isNearest = nearest === n.node_id;
              return (
                <div
                  key={n.node_id}
                  className={`rounded-lg px-2 py-1.5 border text-[11px] font-mono ${
                    isNearest
                      ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-200"
                      : "bg-slate-950/70 border-slate-800 text-slate-300"
                  }`}
                >
                  <div className="font-semibold capitalize">{n.node_id}</div>
                  <div className="text-[10px] tabular-nums">
                    {n.distance_km != null ? `${Math.round(n.distance_km).toLocaleString()} km` : "--"}
                  </div>
                  <div className="text-[9px] text-slate-500 tabular-nums">
                    {n.est_fiber_rtt_ms != null ? `~${n.est_fiber_rtt_ms} ms` : ""}
                    {isNearest ? " · nearest" : ""}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Live External API Health Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
        {feeds.length === 0 ? (
          <div className="text-[11px] font-mono text-slate-500 col-span-full py-2">
            Polling live real-time API feeds…
          </div>
        ) : (
          feeds.map((f) => {
            const ok = f.status === "live";
            return (
              <div
                key={f.id}
                className="rounded-xl bg-slate-900/65 border border-slate-800/80 px-3 py-2 flex items-center justify-between gap-2 text-[10px] font-mono"
                title={f.endpoint}
              >
                <div className="min-w-0">
                  <div className="text-slate-200 truncate">{f.label}</div>
                  <div className="text-slate-500 tabular-nums">
                    HTTP {f.http_code ?? "ERR"} · {f.latency_ms} ms
                  </div>
                </div>
                <span
                  className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border shrink-0 ${
                    ok
                      ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
                      : "bg-rose-500/15 border-rose-500/35 text-rose-300"
                  }`}
                >
                  <Radio className="w-2.5 h-2.5" />
                  {ok ? "LIVE" : "ERR"}
                </span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
