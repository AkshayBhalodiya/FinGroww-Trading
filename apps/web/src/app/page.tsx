"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

interface TickerItem {
  symbol: string;
  ltp: number;
  pChange: number;
}

const FALLBACK_INDICES: TickerItem[] = [
  { symbol: "NIFTY 50", ltp: 25819.25, pChange: 1.85 },
  { symbol: "BANK NIFTY", ltp: 63703.25, pChange: 1.79 },
  { symbol: "SENSEX", ltp: 83938.28, pChange: 1.82 },
  { symbol: "FINNIFTY", ltp: 28764.95, pChange: 2.17 },
];

export default function HomePage() {
  const [indices, setIndices] = useState<TickerItem[]>(FALLBACK_INDICES);

  useEffect(() => {
    if (!getAccessToken()) return;
    apiRequest<{ data?: TickerItem[] }>("/api/market/ticker")
      .then((res) => {
        if (res?.data?.length) setIndices(res.data.slice(0, 6));
      })
      .catch(() => {});
  }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 28 }}>
      <section className="card" style={{ padding: 32 }}>
        <span className="badge badge-gold" style={{ marginBottom: 12 }}>
          ₹1,00,000 Free AI Paper Trading & Live NSE Terminal
        </span>
        <h1 style={{ fontSize: "clamp(1.9rem, 4vw, 3rem)", fontWeight: 900, lineHeight: 1.15, marginBottom: 14 }}>
          Trade Smarter with AI.
          <br />
          <span className="hero-underline" style={{ color: "var(--accent-gold)" }}>
            Mathematics Over Emotion.
          </span>
        </h1>
        <p style={{ color: "var(--text-muted)", maxWidth: 680, marginBottom: 20 }}>
          Institutional-grade NSE/BSE intelligence terminal powered by Next.js, Node.js, and MongoDB Atlas.
          Practice risk-free with ₹1L virtual capital, 3-timeframe confluence scoring, AI Multi-Agent Swarm, and 14 Indian brokers.
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <Link href="/ai-auto-paper-trading" className="btn btn-gold">
            Launch AI Paper Trading
          </Link>
          <Link href="/auth" className="btn">
            Sign In / Create Account
          </Link>
        </div>
      </section>

      <section>
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Live Market Overview</h2>
        <div className="grid-cards">
          {indices.map((idx) => {
            const up = idx.pChange >= 0;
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
                  ₹{Number(idx.ltp).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
