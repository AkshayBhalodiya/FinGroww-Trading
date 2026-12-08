"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import CandlestickChart, { CandlePoint } from "@/components/CandlestickChart";
import { apiRequest, getAccessToken } from "@/lib/api";

const inputStyle: React.CSSProperties = {
  padding: "8px 12px",
  borderRadius: 8,
  background: "var(--bg-body)",
  color: "var(--text-main)",
  border: "1px solid var(--border-subtle)",
};

export default function LiveTerminalPage() {
  const router = useRouter();
  const [symbol, setSymbol] = useState("RELIANCE");
  const [interval, setInterval] = useState("15m");
  const [suite, setSuite] = useState<Record<string, any> | null>(null);
  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [execMsg, setExecMsg] = useState("");

  async function loadSymbol(sym: string, tf: string) {
    const [s, l] = await Promise.all([
      apiRequest(`/api/skills/suite?symbol=${encodeURIComponent(sym)}`),
      apiRequest(`/api/live?symbol=${encodeURIComponent(sym)}&interval=${encodeURIComponent(tf)}`),
    ]);
    setSuite(s);
    setCandles(Array.isArray(l?.candles) ? l.candles : []);
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    loadSymbol(symbol, interval).catch(() => {});
  }, [router, symbol, interval]);

  async function handlePaperExecute() {
    if (!suite?.lastPrice) return;
    setExecMsg("");
    try {
      const price = Number(suite.lastPrice);
      const side = suite.bias === "BEARISH" ? "SELL" : "BUY";
      const atr = Number(suite.indicators?.atr14 || price * 0.01);
      const sl = side === "BUY" ? +(price - atr * 1.2).toFixed(2) : +(price + atr * 1.2).toFixed(2);
      const t1 = side === "BUY" ? +(price + atr * 1.8).toFixed(2) : +(price - atr * 1.8).toFixed(2);
      await apiRequest("/api/paper/order/execute", {
        method: "POST",
        body: JSON.stringify({
          symbol,
          side,
          instrument_type: "EQUITY",
          entry_price: price,
          stop_loss: sl,
          t1,
          t2: t1,
          t3: t1,
          is_manual: true,
        }),
      });
      setExecMsg(`Paper ${side} order placed for ${symbol} @ ₹${price}`);
    } catch (err) {
      setExecMsg(err instanceof Error ? err.message : "Failed to execute paper order");
    }
  }

  const ind = suite?.indicators || {};
  const recentRows = [...candles].slice(-12).reverse();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>Live NSE Trading Arena — {symbol}</h1>
          {suite && (
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              LTP: <strong>₹{suite.lastPrice}</strong> · Bias:{" "}
              <span className={`badge ${suite.bias === "BULLISH" ? "badge-buy" : "badge-sell"}`}>{suite.bias}</span>
            </div>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)} style={inputStyle}>
            {["RELIANCE", "NIFTY 50", "BANK NIFTY", "HDFCBANK", "TCS", "INFY", "ICICIBANK", "SBIN"].map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <div style={{ display: "flex", gap: 4 }}>
            {["5m", "15m", "1h", "1d"].map((tf) => (
              <button
                key={tf}
                type="button"
                className={`btn ${interval === tf ? "btn-gold" : ""}`}
                style={{ padding: "6px 10px", fontSize: 12 }}
                onClick={() => setInterval(tf)}
              >
                {tf}
              </button>
            ))}
          </div>
          <button type="button" className="btn btn-gold" onClick={handlePaperExecute}>
            1-Click Paper Execute
          </button>
        </div>
      </div>

      {execMsg && (
        <div className="card" style={{ padding: 12, color: "var(--accent-gold)", fontWeight: 700, fontSize: 13 }}>
          {execMsg}
        </div>
      )}

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>EMA 9 / 21</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.ema9?.toFixed?.(2) ?? "--"} / {ind.ema21?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>EMA 50</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.ema50?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Session VWAP</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.vwap?.toFixed?.(2) ?? "--"}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>RSI (14) / ATR (14)</div><div style={{ fontSize: 17, fontWeight: 800 }}>{ind.rsi14 ?? "--"} / {ind.atr14?.toFixed?.(2) ?? "--"}</div></div>
      </div>

      <CandlestickChart candles={candles} symbol={symbol} interval={interval} height={360} />

      <div className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ fontSize: 15, fontWeight: 800, marginBottom: 10 }}>Recent {interval} Candles ({symbol})</h2>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
              <th style={{ padding: 6 }}>Open</th><th style={{ padding: 6 }}>High</th><th style={{ padding: 6 }}>Low</th><th style={{ padding: 6 }}>Close</th><th style={{ padding: 6 }}>Volume</th>
            </tr>
          </thead>
          <tbody>
            {recentRows.map((c, idx) => (
              <tr key={idx} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                <td style={{ padding: 6 }}>₹{Number(c.o).toFixed(2)}</td>
                <td style={{ padding: 6 }}>₹{Number(c.h).toFixed(2)}</td>
                <td style={{ padding: 6 }}>₹{Number(c.l).toFixed(2)}</td>
                <td style={{ padding: 6, fontWeight: 700, color: c.c >= c.o ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(c.c).toFixed(2)}</td>
                <td style={{ padding: 6 }}>{Number(c.v ?? 0).toLocaleString("en-IN")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
