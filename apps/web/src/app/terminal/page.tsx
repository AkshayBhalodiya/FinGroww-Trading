"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function LiveTerminalPage() {
  const router = useRouter();
  const [symbol, setSymbol] = useState("RELIANCE");
  const [suite, setSuite] = useState<Record<string, any> | null>(null);
  const [candles, setCandles] = useState<Record<string, any>[]>([]);

  async function loadSymbol(sym: string) {
    const [s, l] = await Promise.all([
      apiRequest(`/api/skills/suite?symbol=${encodeURIComponent(sym)}`),
      apiRequest(`/api/live?symbol=${encodeURIComponent(sym)}&interval=15m`),
    ]);
    setSuite(s);
    setCandles((l?.candles || []).slice(-12).reverse());
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    loadSymbol(symbol).catch(() => {});
  }, [router, symbol]);

  const ind = suite?.indicators || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>Live NSE Trading Arena — {symbol}</h1>
          {suite && (
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              LTP: <strong>₹{suite.lastPrice}</strong> · Bias: <span className={`badge ${suite.bias === "BULLISH" ? "badge-buy" : "badge-sell"}`}>{suite.bias}</span>
            </div>
          )}
        </div>
        <select value={symbol} onChange={(e) => setSymbol(e.target.value)} style={{ padding: "8px 12px", borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }}>
          {["RELIANCE", "NIFTY 50", "BANK NIFTY", "HDFCBANK", "TCS", "INFY", "ICICIBANK", "SBIN"].map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>EMA 9 / 21</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.ema9?.toFixed?.(2) ?? "--"} / {ind.ema21?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>EMA 50</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.ema50?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Session VWAP</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.vwap?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>RSI (14) / ATR (14)</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.rsi14 ?? "--"} / {ind.atr14?.toFixed?.(2) ?? "--"}</div></div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ fontSize: 15, fontWeight: 800, marginBottom: 10 }}>Recent 15m Candles ({symbol})</h2>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
              <th style={{ padding: 6 }}>Open</th><th style={{ padding: 6 }}>High</th><th style={{ padding: 6 }}>Low</th><th style={{ padding: 6 }}>Close</th><th style={{ padding: 6 }}>Volume</th>
            </tr>
          </thead>
          <tbody>
            {candles.map((c, idx) => (
              <tr key={idx} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                <td style={{ padding: 6 }}>₹{c.o.toFixed(2)}</td>
                <td style={{ padding: 6 }}>₹{c.h.toFixed(2)}</td>
                <td style={{ padding: 6 }}>₹{c.l.toFixed(2)}</td>
                <td style={{ padding: 6, fontWeight: 700, color: c.c >= c.o ? "var(--accent-green)" : "var(--accent-red)" }}>₹{c.c.toFixed(2)}</td>
                <td style={{ padding: 6 }}>{Number(c.v).toLocaleString("en-IN")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
