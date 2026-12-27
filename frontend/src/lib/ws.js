const API_BASE =
  (import.meta.env.VITE_API_URL || "").replace(/\/$/, "") ||
  `${window.location.protocol}//${window.location.hostname}:8000`;

function resolveWsUrl() {
  if (import.meta.env.VITE_WS_URL) {
    return import.meta.env.VITE_WS_URL;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.hostname}:8000/ws/live`;
}

export async function fetchInitialState() {
  const res = await fetch(`${API_BASE}/api/state`);
  if (!res.ok) throw new Error(`State HTTP ${res.status}`);
  return res.json();
}

export async function triggerShock(payload) {
  const res = await fetch(`${API_BASE}/api/simulate-shock`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Shock HTTP ${res.status}`);
  return res.json();
}

export async function triggerOrchestrateNow() {
  const res = await fetch(`${API_BASE}/api/orchestrate-now`, { method: "POST" });
  if (!res.ok) throw new Error(`Orchestrate HTTP ${res.status}`);
  return res.json();
}

export async function sendJobAction(jobId, payload) {
  const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Job action HTTP ${res.status}`);
  return res.json();
}

export async function fetchBlockchain() {
  const res = await fetch(`${API_BASE}/api/blockchain/blocks?limit=8`);
  if (!res.ok) throw new Error(`Blockchain HTTP ${res.status}`);
  return res.json();
}

export async function verifyBlockchain() {
  const res = await fetch(`${API_BASE}/api/blockchain/verify`);
  if (!res.ok) throw new Error(`Verify HTTP ${res.status}`);
  return res.json();
}

export async function mintWeb3Attestation(walletAddress) {
  const res = await fetch(`${API_BASE}/api/web3/attest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wallet_address: walletAddress || null }),
  });
  if (!res.ok) throw new Error(`Attest HTTP ${res.status}`);
  return res.json();
}

export async function fetchAnalytics() {
  const res = await fetch(`${API_BASE}/api/analytics`);
  if (!res.ok) throw new Error(`Analytics HTTP ${res.status}`);
  return res.json();
}

export async function fetchSecurity() {
  const res = await fetch(`${API_BASE}/api/security`);
  if (!res.ok) throw new Error(`Security HTTP ${res.status}`);
  return res.json();
}

export async function fetchBriefing() {
  const res = await fetch(`${API_BASE}/api/briefing`);
  if (!res.ok) throw new Error(`Briefing HTTP ${res.status}`);
  return res.json();
}

export function getOpenDataCsvUrl() {
  return `${API_BASE}/api/open-data/export?format=csv`;
}

export async function postOperatorLocation({ latitude, longitude, label = "Operator GPS" }) {
  const res = await fetch(`${API_BASE}/api/location`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ latitude, longitude, label }),
  });
  if (!res.ok) throw new Error(`Location HTTP ${res.status}`);
  return res.json();
}

export async function fetchRealtimeEngines() {
  const [rw, pyth, mega, evals] = await Promise.allSettled([
    fetch(`${API_BASE}/api/streaming/windows`).then((r) => r.json()),
    fetch(`${API_BASE}/api/oracles/pyth`).then((r) => r.json()),
    fetch(`${API_BASE}/api/megaeth/status`).then((r) => r.json()),
    fetch(`${API_BASE}/api/evals/spans`).then((r) => r.json()),
  ]);
  return {
    risingwave: rw.status === "fulfilled" ? rw.value : null,
    pyth: pyth.status === "fulfilled" ? pyth.value : null,
    megaeth: mega.status === "fulfilled" ? mega.value : null,
    evals: evals.status === "fulfilled" ? evals.value : null,
  };
}

export async function searchStreamingRag(query) {
  const res = await fetch(`${API_BASE}/api/rag/search?q=${encodeURIComponent(query)}`);
  if (!res.ok) throw new Error(`RAG HTTP ${res.status}`);
  return res.json();
}

export async function settleMegaEth() {
  const res = await fetch(`${API_BASE}/api/megaeth/settle`, { method: "POST" });
  if (!res.ok) throw new Error(`MegaETH settle HTTP ${res.status}`);
  return res.json();
}

export function createLiveSocket({ onMessage, onStatus, onRtt }) {
  let ws = null;
  let closedByUser = false;
  let retryTimer = null;
  let pingTimer = null;
  let attempt = 0;

  function startPing() {
    clearInterval(pingTimer);
    const sendPing = () => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "ping", ts: performance.now() }));
      }
    };
    sendPing();
    pingTimer = setInterval(sendPing, 4000);
  }

  function connect() {
    if (closedByUser) return;
    onStatus("connecting");
    try {
      ws = new WebSocket(resolveWsUrl());
    } catch {
      scheduleRetry();
      return;
    }

    ws.onopen = () => {
      attempt = 0;
      onStatus("live");
      startPing();
    };

    ws.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data);
        if (parsed && parsed.type === "pong" && typeof parsed.ts === "number") {
          const rtt = Math.max(0.5, performance.now() - parsed.ts);
          if (onRtt) onRtt(Math.round(rtt));
          return;
        }
        onMessage(parsed);
      } catch {
        // Ignore malformed payloads
      }
    };

    ws.onerror = () => {
      onStatus("degraded");
    };

    ws.onclose = () => {
      clearInterval(pingTimer);
      if (!closedByUser) {
        onStatus("reconnecting");
        scheduleRetry();
      }
    };
  }

  function scheduleRetry() {
    clearTimeout(retryTimer);
    attempt = Math.min(attempt + 1, 6);
    const delay = Math.min(8000, 900 * attempt);
    retryTimer = setTimeout(connect, delay);
  }

  connect();

  return {
    sendRefresh() {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send("refresh");
      }
    },
    close() {
      closedByUser = true;
      clearInterval(pingTimer);
      clearTimeout(retryTimer);
      if (ws) ws.close();
    },
  };
}
