"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function TradesPage() {
  const router = useRouter();
  const [signals, setSignals] = useState<Record<string, any>[]>([]);
  const [closed, setClosed] = useState<Record<string, any>[]>([]);

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/paper/session/scan", { method: "POST", body: JSON.stringify({ force: false }) })
      .then((r) => setSignals(r.scanned_signals || []))
      .catch(() => {});
    apiRequest("/api/paper/session/state")
      .then((r) => setClosed(r.state?.closed_trades || []))
      .catch(() => {});
  }, [router]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <h1 style={{ fontSize: 22, fontWeight: 900 }}>Stock Radar &amp; Trade Book</h1>
      <div className="card">
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Scanned Setups ({signals.length})</h2>
        {signals.length === 0 ? <div style={{ fontSize: 13, color: "var(--text-dim)" }}>No validated setups right now.</div> : signals.map((s, i) => (
          <div key={i} style={{ padding: "8px 0", borderBottom: "1px solid var(--border-subtle)" }}>
            <strong>{s.symbol}</strong> ({s.side}) — Score {s.confluence_score}/100 · Entry ₹{s.entry_price}
          </div>
        ))}
      </div>
      <div className="card">
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Closed Trade History ({closed.length})</h2>
        {closed.length === 0 ? <div style={{ fontSize: 13, color: "var(--text-dim)" }}>No closed trades yet.</div> : closed.map((t, i) => (
          <div key={i} style={{ padding: "8px 0", borderBottom: "1px solid var(--border-subtle)" }}>
            <strong>{t.symbol}</strong> ({t.side}) · Net P&amp;L: ₹{Number(t.net_pnl || 0).toFixed(2)} ({t.exit_reason})
          </div>
        ))}
      </div>
    </div>
  );
}
