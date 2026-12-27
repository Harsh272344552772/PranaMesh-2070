import React, { useEffect, useState } from "react";
import { Activity, Database, ShieldCheck, Zap } from "lucide-react";
import HeaderBar from "./components/HeaderBar";
import NodeCard from "./components/NodeCard";
import MeshTopology from "./components/MeshTopology";
import RiskChart from "./components/RiskChart";
import DecisionTrace from "./components/DecisionTrace";
import JobQueuePanel from "./components/JobQueuePanel";
import Web3LedgerPanel from "./components/Web3LedgerPanel";
import InsightsSecurityPanel from "./components/InsightsSecurityPanel";
import GeoLocationPanel from "./components/GeoLocationPanel";
import RealtimeEnginesPanel from "./components/RealtimeEnginesPanel";
import {
  createLiveSocket,
  fetchAnalytics,
  fetchBlockchain,
  fetchBriefing,
  fetchInitialState,
  fetchRealtimeEngines,
  fetchSecurity,
  postOperatorLocation,
  sendJobAction,
  triggerOrchestrateNow,
  triggerShock,
} from "./lib/ws";

const MAX_ROLLING_POINTS = 45;

export default function App() {
  const [snapshot, setSnapshot] = useState(null);
  const [rollingHistory, setRollingHistory] = useState([]);
  const [rttMs, setRttMs] = useState(null);
  const [gpsActive, setGpsActive] = useState(false);
  const [chainData, setChainData] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [securityInfo, setSecurityInfo] = useState(null);
  const [briefing, setBriefing] = useState(null);
  const [engines, setEngines] = useState(null);
  const [wsStatus, setWsStatus] = useState("connecting");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  function pushSnapshot(data) {
    if (!data) return;
    setSnapshot(data);
    setError(null);
    const fcMap = Object.fromEntries((data.forecasts || []).map((f) => [f.node_id, f]));
    const timeLabel = new Date(data.timestamp || Date.now()).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    setRollingHistory((prev) => {
      const point = {
        label: timeLabel,
        tick: data.tick ?? prev.length + 1,
        chennai: Math.round((fcMap.chennai?.composite_risk_6h ?? 0) * 100),
        namakkal: Math.round((fcMap.namakkal?.composite_risk_6h ?? 0) * 100),
        london: Math.round((fcMap.london?.composite_risk_6h ?? 0) * 100),
      };
      if (prev.length > 0 && prev[prev.length - 1].tick === point.tick) {
        return prev;
      }
      return [...prev.slice(-(MAX_ROLLING_POINTS - 1)), point];
    });
  }

  async function refreshSidePanels() {
    const [chain, stats, sec, brief, eng] = await Promise.allSettled([
      fetchBlockchain(),
      fetchAnalytics(),
      fetchSecurity(),
      fetchBriefing(),
      fetchRealtimeEngines(),
    ]);
    if (chain.status === "fulfilled") setChainData(chain.value);
    if (stats.status === "fulfilled") setAnalytics(stats.value);
    if (sec.status === "fulfilled") setSecurityInfo(sec.value);
    if (brief.status === "fulfilled") setBriefing(brief.value);
    if (eng.status === "fulfilled") setEngines(eng.value);
  }

  useEffect(() => {
    let mounted = true;
    fetchInitialState()
      .then((data) => {
        if (mounted) pushSnapshot(data);
      })
      .catch((err) => {
        if (mounted) setError(err.message);
      });

    refreshSidePanels();
    const interval = setInterval(refreshSidePanels, 15000);

    const socket = createLiveSocket({
      onMessage: (data) => {
        if (mounted) pushSnapshot(data);
      },
      onStatus: (status) => {
        if (mounted) setWsStatus(status);
      },
      onRtt: (ms) => {
        if (mounted) setRttMs(ms);
      },
    });

    return () => {
      mounted = false;
      clearInterval(interval);
      socket.close();
    };
  }, []);

  useEffect(() => {
    if (!gpsActive || typeof navigator === "undefined" || !navigator.geolocation) {
      return undefined;
    }
    const watchId = navigator.geolocation.watchPosition(
      (pos) => {
        postOperatorLocation({
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          label: "Operator GPS",
        }).catch(() => {});
      },
      () => {
        setGpsActive(false);
        setError("Browser GPS permission denied or unavailable.");
      },
      { enableHighAccuracy: false, maximumAge: 15000, timeout: 10000 }
    );
    return () => navigator.geolocation.clearWatch(watchId);
  }, [gpsActive]);

  async function handleShock(nodeId, shockType, deltaC) {
    setBusy(true);
    setError(null);
    try {
      const updated = await triggerShock({
        node_id: nodeId,
        shock_type: shockType,
        temperature_delta_c: deltaC,
        duration_seconds: 90,
      });
      setSnapshot(updated);
    } catch (err) {
      setError(`Shock request failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleClearShocks() {
    setBusy(true);
    try {
      const ids = Object.keys(snapshot?.active_shocks || {});
      let latest = snapshot;
      for (const nid of ids) {
        latest = await triggerShock({
          node_id: nid,
          shock_type: "clear",
          temperature_delta_c: 0,
          duration_seconds: 10,
        });
      }
      setSnapshot(latest);
    } catch (err) {
      setError(`Failed clearing shocks: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleRefresh() {
    setBusy(true);
    setError(null);
    try {
      const updated = await triggerOrchestrateNow();
      setSnapshot(updated);
    } catch (err) {
      setError(`Orchestration cycle failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleJobAction(jobId, payload) {
    setBusy(true);
    setError(null);
    try {
      const updated = await sendJobAction(jobId, payload);
      setSnapshot(updated);
    } catch (err) {
      setError(`Job control failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  const forecastMap = Object.fromEntries(
    (snapshot?.forecasts || []).map((f) => [f.node_id, f])
  );
  const totals = snapshot?.totals || {};

  return (
    <div className="min-h-screen px-4 sm:px-6 py-5 max-w-[1440px] mx-auto space-y-4">
      <HeaderBar
        wsStatus={wsStatus}
        rttMs={rttMs}
        snapshot={snapshot}
        busy={busy}
        gpsActive={gpsActive}
        onToggleGps={() => setGpsActive((v) => !v)}
        onShock={handleShock}
        onClearShocks={handleClearShocks}
        onRefresh={handleRefresh}
      />

      {error && (
        <div className="rounded-xl bg-rose-500/15 border border-rose-500/40 px-4 py-2.5 text-xs font-mono text-rose-200">
          {error}
        </div>
      )}

      {/* KPI Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <KpiCard
          icon={<Zap className="w-4 h-4 text-amber-300" />}
          label="Avg Grid Carbon"
          value={totals.avg_carbon_gco2 != null ? `${totals.avg_carbon_gco2} gCO₂/kWh` : "--"}
          sub="UK live + physics-derived"
        />
        <KpiCard
          icon={<Activity className="w-4 h-4 text-cyan-300" />}
          label="PyTorch Tensor Steps"
          value={totals.total_iterations != null ? totals.total_iterations.toLocaleString() : "--"}
          sub={`${totals.active_jobs ?? 0} active containerized jobs`}
        />
        <KpiCard
          icon={<ShieldCheck className="w-4 h-4 text-emerald-300" />}
          label="Migrations / Fallbacks"
          value={`${totals.total_migrations ?? 0} / ${totals.fallback_count ?? 0}`}
          sub="Deterministic <50ms guard"
        />
        <KpiCard
          icon={<Database className="w-4 h-4 text-violet-300" />}
          label="PostgreSQL Audit Rows"
          value={`${totals.audit_rows ?? 0} audits`}
          sub={`${totals.telemetry_rows ?? 0} telemetry logs`}
        />
      </section>

      {/* Live Geolocation & External Real-Time API Feeds */}
      <section>
        <GeoLocationPanel
          localGps={snapshot?.local_gps}
          nodes={snapshot?.nodes}
          feedStatus={snapshot?.feed_status}
          gpsActive={gpsActive}
          onToggleGps={() => setGpsActive((v) => !v)}
        />
      </section>

      {/* Regional Nodes */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {(snapshot?.nodes || []).length > 0 ? (
          snapshot.nodes.map((node) => (
            <NodeCard
              key={node.node_id}
              node={node}
              forecast={forecastMap[node.node_id]}
            />
          ))
        ) : (
          [0, 1, 2].map((i) => (
            <div key={i} className="panel-card rounded-2xl p-6 h-56 animate-pulse" />
          ))
        )}
      </section>

      {/* Topology + 6h Risk Trajectory */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <MeshTopology
          nodes={snapshot?.nodes}
          forecasts={snapshot?.forecasts}
          latestAudit={snapshot?.latest_audit}
        />
        <RiskChart forecasts={snapshot?.forecasts} rollingHistory={rollingHistory} />
      </section>

      {/* Jobs + Audit Log */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <JobQueuePanel
          jobs={snapshot?.jobs}
          busy={busy}
          onJobAction={handleJobAction}
        />
        <DecisionTrace audits={snapshot?.recent_audits} />
      </section>

      {/* Blockchain / Web3 + Data Science / GenAI / Cybersecurity / Open Innovation */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Web3LedgerPanel chainData={chainData} onRefreshChain={refreshSidePanels} />
        <InsightsSecurityPanel
          analytics={analytics}
          security={securityInfo}
          briefing={briefing}
        />
      </section>

      {/* RisingWave SQL, Striim RAG, Pyth Oracle, MegaETH Settlement & Online LLM Eval */}
      <section className="pb-4">
        <RealtimeEnginesPanel engines={engines} onRefreshEngines={refreshSidePanels} />
      </section>
    </div>
  );
}

function KpiCard({ icon, label, value, sub }) {
  return (
    <div className="panel-card rounded-2xl px-4 py-3.5 flex items-center gap-3">
      <div className="w-9 h-9 rounded-xl bg-slate-900 border border-slate-800 flex items-center justify-center shrink-0">
        {icon}
      </div>
      <div className="min-w-0">
        <div className="text-[11px] font-mono text-slate-400 truncate">{label}</div>
        <div className="font-display font-bold text-lg text-white tabular-nums leading-tight mt-0.5 truncate">
          {value}
        </div>
        <div className="text-[10px] font-mono text-slate-500 truncate">{sub}</div>
      </div>
    </div>
  );
}
