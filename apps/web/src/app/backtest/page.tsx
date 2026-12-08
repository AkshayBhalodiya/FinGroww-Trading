"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function BacktestPage() {
  const router = useRouter();
  const [symbol, setSymbol] = useState("NIFTY 50");
  const [riskProfile, setRiskProfile] = useState("MODERATE");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Record<string, any> | null>(null);

  useEffect(() => {
    if (!getAccessToken()) router.push("/auth");
  }, [router]);

  async function runBacktest() {
    setBusy(true);
    try {
      const res = await apiRequest("/api/paper/backtest", {
        method: "POST",
        body: JSON.stringify({ symbol, risk_profile: riskProfile, initial_capital: 100000 }),
      });
      setResult(res);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <h1 style={{ fontSize: 22, fontWeight: 900 }}>Causal 15m Strategy Backtest Engine</h1>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)} style={{ padding: 8, borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }}>
            {["NIFTY 50", "BANK NIFTY", "RELIANCE", "HDFCBANK", "TCS"].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          <select value={riskProfile} onChange={(e) => setRiskProfile(e.target.value)} style={{ padding: 8, borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }}>
            <option value="CONSERVATIVE">Conservative</option>
            <option value="MODERATE">Moderate</option>
            <option value="AGGRESSIVE">Aggressive</option>
          </select>
          <button type="button" className="btn btn-gold" onClick={runBacktest} disabled={busy}>
            {busy ? "Running..." : "Run Causal Backtest"}
          </button>
        </div>
      </div>

      {result && (
        <div className="grid-cards">
          <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Final Equity</div><div style={{ fontSize: 22, fontWeight: 900 }}>₹{Number(result.final_equity).toLocaleString("en-IN")}</div></div>
          <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Net P&amp;L</div><div style={{ fontSize: 22, fontWeight: 900 }}>₹{result.net_pnl}</div></div>
          <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Total Trades / Win Rate</div><div style={{ fontSize: 22, fontWeight: 900 }}>{result.total_trades} / {result.win_rate}%</div></div>
          <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Max Drawdown</div><div style={{ fontSize: 22, fontWeight: 900 }}>{result.max_drawdown_pct}%</div></div>
        </div>
      )}
    </div>
  );
}
