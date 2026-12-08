"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken, getApiBase } from "@/lib/api";

export default function AiAutoPaperTradingPage() {
  const router = useRouter();
  const [state, setState] = useState<Record<string, any> | null>(null);
  const [setups, setSetups] = useState<Record<string, any>[]>([]);
  const [noTrades, setNoTrades] = useState<Record<string, any>[]>([]);
  const [brokerStatus, setBrokerStatus] = useState<Record<string, any> | null>(null);
  const [brokerId, setBrokerId] = useState("zerodha");
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [brokerMsg, setBrokerMsg] = useState("");
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);

  async function loadAll() {
    try {
      const [st, sc, br] = await Promise.all([
        apiRequest("/api/paper/session/state"),
        apiRequest("/api/paper/session/scan", { method: "POST", body: JSON.stringify({ force: false }) }),
        apiRequest("/api/broker/status"),
      ]);
      setState(st.state);
      setSetups(sc.scanned_signals || []);
      setNoTrades(sc.no_trade_decisions || []);
      setBrokerStatus(br);
    } catch {
      // Handled by auth redirect
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.push("/auth");
      return;
    }
    loadAll();

    const es = new EventSource(`${getApiBase()}/api/paper/stream?token=${encodeURIComponent(token)}`);
    es.addEventListener("tick", (ev) => {
      try {
        setState(JSON.parse((ev as MessageEvent).data));
      } catch {}
    });
    return () => es.close();
  }, [router]);

  async function handleStart() {
    const res = await apiRequest("/api/paper/start", { method: "POST" });
    setState(res.state);
  }

  async function handleControl(action: string) {
    const res = await apiRequest("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ action }),
    });
    setState(res.state);
  }

  async function handleScanNow() {
    setScanning(true);
    try {
      const res = await apiRequest("/api/paper/session/scan", {
        method: "POST",
        body: JSON.stringify({ force: true }),
      });
      setSetups(res.scanned_signals || []);
      setNoTrades(res.no_trade_decisions || []);
    } finally {
      setScanning(false);
    }
  }

  async function handleExecuteSetup(s: Record<string, any>) {
    const res = await apiRequest("/api/paper/order/execute", {
      method: "POST",
      body: JSON.stringify({ ...s, is_manual: true }),
    });
    setState(res.state);
  }

  async function connectBroker(e: React.FormEvent) {
    e.preventDefault();
    setBrokerMsg("");
    try {
      const res = await apiRequest("/api/broker/connect", {
        method: "POST",
        body: JSON.stringify({ broker_id: brokerId, api_key: apiKey, api_secret: apiSecret, mode: "PAPER" }),
      });
      setBrokerMsg(res.message || "Connected!");
      setApiKey("");
      setApiSecret("");
      const br = await apiRequest("/api/broker/status");
      setBrokerStatus(br);
    } catch (err) {
      setBrokerMsg(err instanceof Error ? err.message : "Failed to connect broker");
    }
  }

  if (loading) return <div className="card">Loading AI Auto Paper Trading Terminal...</div>;

  const acc = state?.account || {};
  const positions: Record<string, any>[] = state?.active_positions || [];
  const closed: Record<string, any>[] = state?.closed_trades || [];
  const logs: Record<string, any>[] = state?.logs || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Header & Metrics */}
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>AI Auto Paper Trading &amp; Real Broker Desk</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Engine: <strong>{state?.status || "IDLE"}</strong> · Broker Mode: <strong>{brokerStatus?.mode || "PAPER"}</strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-gold" onClick={handleStart}>Start Auto Engine</button>
          <button type="button" className="btn" onClick={() => handleControl("PAUSE")}>Pause</button>
          <button type="button" className="btn" onClick={() => handleControl("RESET")}>Reset</button>
        </div>
      </div>

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Account Equity</div><div style={{ fontSize: 20, fontWeight: 900 }}>₹{Number(acc.account_equity || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Available Margin</div><div style={{ fontSize: 20, fontWeight: 900 }}>₹{Number(acc.available_balance || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Total Net P&amp;L</div><div style={{ fontSize: 20, fontWeight: 900, color: (acc.total_pnl || 0) >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(acc.total_pnl || 0).toFixed(2)}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Max Drawdown</div><div style={{ fontSize: 20, fontWeight: 900 }}>{Number(acc.max_drawdown_pct || 0).toFixed(2)}%</div></div>
      </div>

      {/* Confirmed 15-Minute Setups */}
      <section className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Confirmed 15-Minute Setups (Auto-Ranked High → Low)</h2>
          <button type="button" className="btn" onClick={handleScanNow} disabled={scanning}>
            {scanning ? "Scanning..." : "Scan Now"}
          </button>
        </div>
        {setups.length === 0 ? (
          <div style={{ color: "var(--text-dim)", fontSize: 13 }}>
            No setup meets every 1H/15M/5M + sideways + confluence rule right now.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {setups.map((s, idx) => (
              <div key={s.signal_id || idx} className="card" style={{ padding: 14, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="badge badge-gold">#{idx + 1}</span>
                    <span className={`badge ${s.side === "BUY" ? "badge-buy" : "badge-sell"}`}>{s.side}</span>
                    <strong>{s.symbol}</strong>
                    <span className="badge badge-gold">Score {s.confluence_score}/100</span>
                    {s.market_regime && <span className="badge">{s.market_regime}</span>}
                    {s.h1_trend && <span className="badge">1H: {s.h1_trend}</span>}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                    LTP ₹{s.entry_price} | SL ₹{s.stop_loss} | T1 ₹{s.t1} · T2 ₹{s.t2} · T3 ₹{s.t3}
                  </div>
                </div>
                <button type="button" className="btn btn-gold" onClick={() => handleExecuteSetup(s)}>
                  Execute Paper
                </button>
              </div>
            ))}
          </div>
        )}
        {noTrades.length > 0 && (
          <div style={{ marginTop: 12, padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", fontSize: 11.5, color: "var(--text-dim)" }}>
            <strong>No-Trade Filter ({noTrades.length} rejected):</strong>{" "}
            {noTrades.slice(0, 4).map((d) => `${d.symbol} (${d.market_regime}, ${d.confluence_score}/100): ${(d.reasons && d.reasons[0]) || "Filtered"}`).join(" · ")}
          </div>
        )}
      </section>

      {/* Active Positions + Closed Trades */}
      <section className="grid-cards">
        <div className="card">
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Active Positions ({positions.length})</h2>
          {positions.length === 0 ? <div style={{ color: "var(--text-dim)", fontSize: 13 }}>No open positions.</div> : positions.map((p) => (
            <div key={p.trade_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 0", borderBottom: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 13 }}><strong>{p.symbol}</strong> ({p.side}×{p.quantity}) @ ₹{p.entry_price}</div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <span style={{ fontWeight: 800, color: p.unrealized_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(p.unrealized_pnl || 0).toFixed(2)}</span>
                <button type="button" className="btn" onClick={async () => {
                  const res = await apiRequest("/api/paper/position/close", { method: "POST", body: JSON.stringify({ trade_id: p.trade_id }) });
                  setState(res.state);
                }}>Exit</button>
              </div>
            </div>
          ))}
        </div>

        <div className="card">
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Closed Trades ({closed.length})</h2>
          {closed.length === 0 ? <div style={{ color: "var(--text-dim)", fontSize: 13 }}>No closed trades yet.</div> : closed.slice(0, 8).map((c, i) => (
            <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid var(--border-subtle)", fontSize: 12.5 }}>
              <span><strong>{c.symbol}</strong> ({c.exit_reason})</span>
              <span style={{ fontWeight: 800, color: c.net_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(c.net_pnl || 0).toFixed(2)}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Real Broker Integration + Decision Logs */}
      <section className="grid-cards">
        <form onSubmit={connectBroker} className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Real Broker Connect (Encrypted)</h2>
          <select value={brokerId} onChange={(e) => setBrokerId(e.target.value)} style={{ padding: 8, borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }}>
            {(brokerStatus?.brokers || []).map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <input value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Broker API Key" required style={{ padding: 8, borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }} />
          <input type="password" value={apiSecret} onChange={(e) => setApiSecret(e.target.value)} placeholder="Broker API Secret" required style={{ padding: 8, borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }} />
          <button type="submit" className="btn btn-gold">Save &amp; Encrypt Credentials</button>
          {brokerMsg && <div style={{ fontSize: 12, color: "var(--accent-gold)" }}>{brokerMsg}</div>}
        </form>

        <div className="card" style={{ maxHeight: 240, overflowY: "auto" }}>
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 8 }}>Live Engine Decision Logs</h2>
          {logs.map((l, i) => (
            <div key={i} style={{ fontSize: 11.5, padding: "4px 0", borderBottom: "1px solid var(--border-subtle)", color: "var(--text-muted)" }}>
              <strong>[{l.type}]</strong> {l.message}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
