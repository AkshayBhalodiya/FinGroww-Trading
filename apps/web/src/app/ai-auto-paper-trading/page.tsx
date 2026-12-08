"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken, getApiBase } from "@/lib/api";

export default function AiAutoPaperTradingPage() {
  const router = useRouter();
  const [state, setState] = useState<Record<string, any> | null>(null);
  const [setups, setSetups] = useState<Record<string, any>[]>([]);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);

  async function loadAll() {
    try {
      const [st, sc] = await Promise.all([
        apiRequest("/api/paper/session/state"),
        apiRequest("/api/paper/session/scan", { method: "POST", body: JSON.stringify({ force: false }) }),
      ]);
      setState(st.state);
      setSetups(sc.scanned_signals || []);
    } catch {
      // Handled by auth check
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

  if (loading) return <div className="card">Loading AI Auto Paper Trading Terminal...</div>;

  const acc = state?.account || {};
  const positions: Record<string, any>[] = state?.active_positions || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>AI Auto Paper Trading</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Status: <strong>{state?.status || "IDLE"}</strong> · Equity: <strong>₹{Number(acc.account_equity || 100000).toLocaleString("en-IN")}</strong> · Available: <strong>₹{Number(acc.available_balance || 100000).toLocaleString("en-IN")}</strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-gold" onClick={handleStart}>Start Auto Engine</button>
          <button type="button" className="btn" onClick={() => handleControl("PAUSE")}>Pause</button>
          <button type="button" className="btn" onClick={() => handleControl("RESET")}>Reset</button>
        </div>
      </div>

      <section className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Confirmed 15-Minute Setups (Ranked High → Low)</h2>
          <button type="button" className="btn" onClick={handleScanNow} disabled={scanning}>
            {scanning ? "Scanning..." : "Scan Now"}
          </button>
        </div>
        {setups.length === 0 ? (
          <div style={{ color: "var(--text-dim)", fontSize: 13 }}>
            No setup meets all 1H/15M/5M + sideways + confluence rules right now.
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
      </section>

      <section className="card">
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Active Paper Positions ({positions.length})</h2>
        {positions.length === 0 ? (
          <div style={{ color: "var(--text-dim)", fontSize: 13 }}>No open positions right now.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {positions.map((p) => (
              <div key={p.trade_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: 10, borderBottom: "1px solid var(--border-subtle)" }}>
                <div>
                  <strong>{p.symbol}</strong> ({p.side} × {p.quantity}) @ ₹{p.entry_price} · Now ₹{p.current_price}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span style={{ fontWeight: 800, color: p.unrealized_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>
                    ₹{Number(p.unrealized_pnl || 0).toFixed(2)}
                  </span>
                  <button
                    type="button"
                    className="btn"
                    onClick={async () => {
                      const res = await apiRequest("/api/paper/position/close", {
                        method: "POST",
                        body: JSON.stringify({ trade_id: p.trade_id }),
                      });
                      setState(res.state);
                    }}
                  >
                    Exit
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
