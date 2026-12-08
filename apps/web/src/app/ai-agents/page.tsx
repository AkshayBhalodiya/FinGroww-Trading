"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function AiAgentsPage() {
  const router = useRouter();
  const [data, setData] = useState<Record<string, any> | null>(null);
  const [signals, setSignals] = useState<Record<string, any>[]>([]);
  const [scanning, setScanning] = useState(false);
  const [scanMsg, setScanMsg] = useState("");

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/agents/status").then(setData).catch(() => {});
  }, [router]);

  async function toggleKillSwitch() {
    const next = !(data?.kill_switch?.active);
    const res = await apiRequest("/api/agents/kill-switch", {
      method: "POST",
      body: JSON.stringify({ active: next }),
    });
    setData((prev) => (prev ? { ...prev, kill_switch: res.kill_switch } : prev));
  }

  async function triggerSwarmScan() {
    setScanning(true);
    setScanMsg("");
    try {
      const res = await apiRequest("/api/agents/scan", { method: "POST", body: JSON.stringify({}) });
      const list = res.signals || res.scanned_signals || [];
      setSignals(list);
      setScanMsg(`Swarm scan completed: ${list.length} qualified signals found.`);
    } catch (err) {
      setScanMsg(err instanceof Error ? err.message : "Swarm scan failed");
    } finally {
      setScanning(false);
    }
  }

  if (!data) return <div className="card">Loading AI Multi-Agent Swarm...</div>;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>AI Multi-Agent Quant Swarm</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Kill Switch: <strong>{data.kill_switch?.active ? "ACTIVE (HALTED)" : "OFF (NORMAL)"}</strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-gold" onClick={triggerSwarmScan} disabled={scanning}>
            {scanning ? "Running Swarm Scan..." : "Trigger Swarm Scan"}
          </button>
          <button type="button" className="btn" onClick={toggleKillSwitch}>
            {data.kill_switch?.active ? "Deactivate Kill Switch" : "Activate Kill Switch"}
          </button>
        </div>
      </div>

      {scanMsg && (
        <div className="card" style={{ padding: 10, color: "var(--accent-gold)", fontSize: 13, fontWeight: 700 }}>
          {scanMsg}
        </div>
      )}

      <div className="grid-cards">
        {(data.agents || []).map((a: any) => (
          <div key={a.name} className="card">
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
              <strong>{a.name}</strong>
              <span className={`badge ${a.status === "ACTIVE" ? "badge-buy" : "badge-sell"}`}>{a.status}</span>
            </div>
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>{a.role}</div>
          </div>
        ))}
      </div>

      <section className="card">
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Swarm Signal Bus ({signals.length})</h2>
        {signals.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-dim)" }}>
            Click <strong>Trigger Swarm Scan</strong> to run Scout, Quant Brain, and Risk Supervisor across NSE stocks.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {signals.map((s, idx) => (
              <div key={s.signal_id || idx} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 0", borderBottom: "1px solid var(--border-subtle)", flexWrap: "wrap", gap: 8 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span className={`badge ${s.side === "BUY" ? "badge-buy" : "badge-sell"}`}>{s.side}</span>
                  <strong>{s.symbol}</strong>
                  <span className="badge badge-gold">Score {s.confluence_score}/100</span>
                </div>
                <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                  Entry ₹{s.entry_price} · SL ₹{s.stop_loss} · T1 ₹{s.t1}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
