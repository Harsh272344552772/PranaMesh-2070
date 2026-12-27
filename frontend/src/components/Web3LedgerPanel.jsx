import React, { useState } from "react";
import { Blocks, CheckCircle2, ShieldCheck, Sparkles, Wallet } from "lucide-react";
import { mintWeb3Attestation, verifyBlockchain } from "../lib/ws";

export default function Web3LedgerPanel({ chainData, onRefreshChain }) {
  const [wallet, setWallet] = useState(null);
  const [verifyReport, setVerifyReport] = useState(null);
  const [attestation, setAttestation] = useState(null);
  const [walletSig, setWalletSig] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  async function connectWallet() {
    setMsg(null);
    if (typeof window !== "undefined" && window.ethereum) {
      try {
        const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
        if (accounts && accounts[0]) {
          setWallet(accounts[0]);
          setMsg(`Connected EIP-1193 wallet ${accounts[0].slice(0, 6)}…${accounts[0].slice(-4)}`);
        }
      } catch {
        setMsg("Wallet connection declined.");
      }
    } else {
      setMsg("No MetaMask extension detected — operating in server Ed25519 signing mode.");
    }
  }

  async function handleVerify() {
    setBusy(true);
    setMsg(null);
    try {
      const report = await verifyBlockchain();
      setVerifyReport(report);
    } catch (err) {
      setMsg(`Verification failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleMint() {
    setBusy(true);
    setMsg(null);
    setWalletSig(null);
    try {
      const cert = await mintWeb3Attestation(wallet);
      if (wallet && typeof window !== "undefined" && window.ethereum && cert.eip712_payload) {
        try {
          const sig = await window.ethereum.request({
            method: "eth_signTypedData_v4",
            params: [wallet, JSON.stringify(cert.eip712_payload)],
          });
          setWalletSig(sig);
          setMsg(`Signed with MetaMask (EIP-712): ${sig.slice(0, 14)}…`);
        } catch {
          setMsg("EIP-712 certificate minted on server; wallet signature was cancelled.");
        }
      }
      setAttestation(cert);
      if (onRefreshChain) await onRefreshChain();
    } catch (err) {
      setMsg(`Attestation failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  const blocks = chainData?.blocks || [];

  return (
    <div className="panel-card rounded-2xl p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Blocks className="w-4 h-4 text-violet-400" />
          <h2 className="font-display font-semibold text-sm text-white">
            Blockchain Merkle Ledger & Web3 Attestations
          </h2>
        </div>
        <span className="text-[10px] font-mono text-slate-400">
          {chainData?.scheme || "Ed25519"} · {chainData?.chain_id || "eip155:11155111"}
        </span>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={connectWallet}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-mono bg-violet-500/15 hover:bg-violet-500/25 border border-violet-500/40 text-violet-200 transition"
        >
          <Wallet className="w-3.5 h-3.5" />
          {wallet ? `${wallet.slice(0, 6)}…${wallet.slice(-4)}` : "Connect Web3 Wallet"}
        </button>

        <button
          onClick={handleVerify}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-mono bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/35 text-emerald-200 transition disabled:opacity-50"
        >
          <ShieldCheck className="w-3.5 h-3.5" />
          Verify Chain
        </button>

        <button
          onClick={handleMint}
          disabled={busy}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-mono bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/35 text-cyan-200 transition disabled:opacity-50"
        >
          <Sparkles className="w-3.5 h-3.5" />
          Mint EIP-712 Proof
        </button>
      </div>

      {verifyReport && (
        <div
          className={`rounded-lg px-3 py-2 text-[11px] font-mono border flex items-center gap-2 ${
            verifyReport.valid
              ? "bg-emerald-500/10 border-emerald-500/35 text-emerald-200"
              : "bg-rose-500/15 border-rose-500/40 text-rose-200"
          }`}
        >
          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
          {verifyReport.valid
            ? `Integrity OK: ${verifyReport.verified_blocks} Merkle blocks verified (${verifyReport.scheme})`
            : `TAMPER DETECTED: ${verifyReport.errors.join("; ")}`}
        </div>
      )}

      {attestation && (
        <div className="rounded-lg bg-cyan-500/10 border border-cyan-500/30 px-3 py-2 text-[11px] font-mono text-cyan-100">
          EIP-712 Cert #{attestation.certificate_hash?.slice(0, 14)}… · Block #{attestation.block_index} ·{" "}
          Saved {attestation.carbon_saved_gco2} gCO₂ · SCI {attestation.sci_gco2_per_1k_iters}
          {walletSig ? ` · Wallet sig ${walletSig.slice(0, 10)}…` : " · Unsigned (connect wallet to co-sign)"}
        </div>
      )}

      {msg && <div className="text-[11px] font-mono text-slate-400">{msg}</div>}

      {/* Latest blocks */}
      <div className="space-y-2 max-h-[210px] overflow-y-auto pr-1">
        {blocks.length === 0 ? (
          <div className="text-[11px] font-mono text-slate-500 py-4 text-center">
            Waiting for genesis Merkle block...
          </div>
        ) : (
          blocks.map((b) => (
            <div
              key={b.block_hash}
              className="rounded-xl bg-slate-900/75 border border-slate-800/80 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono"
            >
              <div>
                <span className="text-violet-300 font-semibold">Block #{b.block_index}</span>
                <span className="text-slate-400 ml-2">
                  {b.action} {b.source_node}
                  {b.target_node !== b.source_node ? `→${b.target_node}` : ""}
                </span>
              </div>
              <div className="text-slate-400 flex flex-wrap items-center gap-3">
                <span title={b.merkle_root}>merkle:{b.merkle_root.slice(0, 8)}</span>
                <span className="text-emerald-300/90" title={b.block_hash}>
                  hash:{b.block_hash.slice(0, 8)}
                </span>
                <span className="text-cyan-300/90">SCI {b.sci_score}</span>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
