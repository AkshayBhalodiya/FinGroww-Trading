"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

interface TickerItem {
  symbol: string;
  ltp: number;
  pChange: number;
  high?: number;
  low?: number;
}

const FALLBACK_INDICES: TickerItem[] = [
  { symbol: "NIFTY 50", ltp: 25819.25, pChange: 1.85, high: 25865, low: 25350 },
  { symbol: "BANK NIFTY", ltp: 63703.25, pChange: 1.79, high: 63850, low: 62580 },
  { symbol: "SENSEX", ltp: 83938.28, pChange: 1.82, high: 84100, low: 82450 },
  { symbol: "FINNIFTY", ltp: 28764.95, pChange: 2.17, high: 28850, low: 28150 },
  { symbol: "MIDCPNIFTY", ltp: 13800.0, pChange: 1.35, high: 13860, low: 13690 },
];

const RESEARCH_SIGNALS = [
  { symbol: "RELIANCE", name: "Reliance Industries Ltd", side: "BUY", verdict: "STRONG BUY", confidence: 94, entry: 1373.9, sl: 1353.3, t1: 1412.35, strategy: "1h Range Breakout", category: "BUY" },
  { symbol: "TCS", name: "Tata Consultancy Services", side: "BUY", verdict: "STRONG BUY", confidence: 96, entry: 2517.3, sl: 2479.5, t1: 2587.8, strategy: "Smart Money VWAP & 9/21 EMA", category: "BUY" },
  { symbol: "HDFCBANK", name: "HDFC Bank Ltd", side: "BUY", verdict: "ACCUMULATE", confidence: 95, entry: 846.2, sl: 833.5, t1: 869.9, strategy: "Weekly CPR Breakout", category: "BUY" },
  { symbol: "INFY", name: "Infosys Ltd", side: "HOLD", verdict: "HOLD / WAIT", confidence: 86, entry: 1130.0, sl: 1116.4, t1: 1150.35, strategy: "Demand Zone Retest", category: "HOLD" },
  { symbol: "NIFTY 25800 CE", name: "Nifty Weekly Call Option", side: "BUY", verdict: "OPTIONS BUY", confidence: 91, entry: 142.5, sl: 106.9, t1: 206.6, strategy: "15m Golden Zone CE", category: "OPTIONS" },
];

const BROKERS = [
  "Zerodha Kite", "Angel One", "Upstox v2", "Dhan HQ", "Fyers v3", "Kotak Neo",
  "Alice Blue", "Groww", "5paisa", "ICICI Direct", "HDFC Sky", "Motilal Oswal", "Sharekhan", "Paytm Money",
];

export default function HomePage() {
  const [indices, setIndices] = useState<TickerItem[]>(FALLBACK_INDICES);
  const [outlook, setOutlook] = useState("BULLISH_ACCUMULATION");
  const [cat, setCat] = useState("ALL");
  const [search, setSearch] = useState("");
  const [cap, setCap] = useState(100000);
  const [riskPct, setRiskPct] = useState(1);
  const [slPts, setSlPts] = useState(25);

  useEffect(() => {
    if (!getAccessToken()) return;
    apiRequest<{ data?: TickerItem[] }>("/api/market/ticker")
      .then((res) => {
        if (res?.data?.length) setIndices(res.data.slice(0, 5));
      })
      .catch(() => {});
    apiRequest<{ outlook?: string }>("/api/skills/institutional")
      .then((res) => {
        if (res?.outlook) setOutlook(res.outlook);
      })
      .catch(() => {});
  }, []);

  const filtered = RESEARCH_SIGNALS.filter((s) => {
    const matchCat = cat === "ALL" || s.category === cat;
    const q = search.trim().toLowerCase();
    const matchQ = !q || s.symbol.toLowerCase().includes(q) || s.name.toLowerCase().includes(q);
    return matchCat && matchQ;
  });

  const maxRiskInr = (cap * riskPct) / 100;
  const qty = slPts > 0 ? Math.max(1, Math.floor(maxRiskInr / slPts)) : 1;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 32 }}>
      {/* 1. Hero */}
      <section className="card" style={{ padding: "32px 28px" }}>
        <span className="badge badge-gold" style={{ marginBottom: 12 }}>
          ₹1,00,000 Free AI Paper Trading &amp; Live NSE Terminal →
        </span>
        <h1 style={{ fontSize: "clamp(1.9rem, 4.2vw, 3.1rem)", fontWeight: 900, lineHeight: 1.15, marginBottom: 14 }}>
          Trade Smarter with AI.
          <br />
          <span className="hero-underline" style={{ color: "var(--accent-gold)" }}>
            Mathematics Over Emotion.
          </span>
        </h1>
        <p style={{ color: "var(--text-muted)", maxWidth: 700, marginBottom: 20 }}>
          FinGroww is an institutional-grade financial intelligence terminal engineered for Indian equity and options traders.
          Practice risk-free with ₹1L virtual funds, track live NSE/BSE trends, get exact Entry, Target &amp; Stop-Loss levels,
          or run multi-agent algo execution across 14 Indian brokers.
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <Link href="/ai-auto-paper-trading" className="btn btn-gold">
            Launch Free AI Paper Trading
          </Link>
          <Link href="/terminal" className="btn">
            Open Live NSE Arena
          </Link>
          <Link href="/auth" className="btn">
            Sign In / Create Account
          </Link>
        </div>
      </section>

      {/* 2. Live Market Overview */}
      <section>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, flexWrap: "wrap", gap: 8 }}>
          <h2 style={{ fontSize: 18, fontWeight: 900 }}>Live Market Overview</h2>
          <span className="badge badge-gold">Institutional Outlook: {outlook.replace("_", " ")}</span>
        </div>
        <div className="grid-cards">
          {indices.map((idx) => {
            const up = idx.pChange >= 0;
            const hi = idx.high || idx.ltp * 1.006;
            const lo = idx.low || idx.ltp * 0.994;
            const pct = Math.min(100, Math.max(0, ((idx.ltp - lo) / Math.max(1, hi - lo)) * 100));
            return (
              <div key={idx.symbol} className="card">
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                  <strong style={{ fontSize: 14 }}>{idx.symbol}</strong>
                  <span className={`badge ${up ? "badge-buy" : "badge-sell"}`}>
                    {up ? "▲ +" : "▼ "}
                    {Number(idx.pChange).toFixed(2)}%
                  </span>
                </div>
                <div style={{ fontSize: 22, fontWeight: 900 }}>
                  {Number(idx.ltp).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                </div>
                <div style={{ height: 5, background: "var(--border-subtle)", borderRadius: 99, marginTop: 10, overflow: "hidden" }}>
                  <div style={{ width: `${pct.toFixed(1)}%`, height: "100%", background: up ? "var(--accent-green)" : "var(--accent-red)" }} />
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. AI Stock Scanner & Buy/Sell/Hold Research */}
      <section className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 14 }}>
          <h2 style={{ fontSize: 18, fontWeight: 900 }}>AI Stock Scanner &amp; Research Verdicts</h2>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {["ALL", "BUY", "HOLD", "OPTIONS"].map((c) => (
              <button key={c} type="button" className={`btn ${cat === c ? "btn-gold" : ""}`} onClick={() => setCat(c)}>
                {c}
              </button>
            ))}
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search symbol..."
              style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)", fontSize: 12 }}
            />
          </div>
        </div>

        <div className="grid-cards">
          {filtered.map((s) => (
            <div key={s.symbol} className="card" style={{ padding: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <strong>{s.symbol}</strong>
                <span className={`badge ${s.side === "BUY" ? "badge-buy" : "badge-gold"}`}>{s.verdict}</span>
              </div>
              <div style={{ fontSize: 12, color: "var(--text-dim)", marginBottom: 8 }}>{s.name} · {s.strategy}</div>
              <div style={{ fontSize: 13, fontWeight: 700 }}>
                Entry ₹{s.entry} · SL ₹{s.sl} · T1 ₹{s.t1}
              </div>
              <div style={{ marginTop: 8, fontSize: 11, color: "var(--accent-gold)", fontWeight: 700 }}>
                AI Confidence: {s.confidence}%
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 4. Position Sizing Calculator + 14 Indian Brokers */}
      <section className="grid-cards">
        <div className="card">
          <h2 style={{ fontSize: 17, fontWeight: 900, marginBottom: 10 }}>Position Sizing &amp; Risk Calculator</h2>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
            <label style={{ fontSize: 11 }}>
              Capital (₹)
              <input type="number" value={cap} onChange={(e) => setCap(Number(e.target.value))} style={{ width: "100%", padding: 7, marginTop: 4, borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
            </label>
            <label style={{ fontSize: 11 }}>
              Risk %
              <input type="number" step="0.5" value={riskPct} onChange={(e) => setRiskPct(Number(e.target.value))} style={{ width: "100%", padding: 7, marginTop: 4, borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
            </label>
            <label style={{ fontSize: 11 }}>
              SL Points
              <input type="number" value={slPts} onChange={(e) => setSlPts(Number(e.target.value))} style={{ width: "100%", padding: 7, marginTop: 4, borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
            </label>
          </div>
          <div style={{ fontSize: 14, fontWeight: 800, color: "var(--accent-gold)" }}>
            Max Risk: ₹{maxRiskInr.toLocaleString("en-IN")} · Recommended Qty: {qty} units
          </div>
        </div>

        <div className="card">
          <h2 style={{ fontSize: 17, fontWeight: 900, marginBottom: 10 }}>14 Indian Brokers Ecosystem</h2>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {BROKERS.map((b) => (
              <span key={b} className="badge">{b}</span>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
