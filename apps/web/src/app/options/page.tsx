"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function OptionsPage() {
  const router = useRouter();
  const [symbol, setSymbol] = useState("NIFTY 50");
  const [chain, setChain] = useState<Record<string, any> | null>(null);

  async function load(sym: string) {
    const res = await apiRequest(`/api/option-chain?symbol=${encodeURIComponent(sym)}`);
    setChain(res);
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    load(symbol).catch(() => {});
  }, [router, symbol]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>Institutional Option Chain</h1>
          {chain && <div style={{ fontSize: 13, color: "var(--text-muted)" }}>Spot: ₹{chain.spot} · ATM: {chain.atm} · PCR: {chain.pcr}</div>}
        </div>
        <select
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          style={{ padding: "8px 12px", borderRadius: 8, background: "var(--bg-body)", color: "var(--text-main)", border: "1px solid var(--border-subtle)" }}
        >
          <option value="NIFTY 50">NIFTY 50</option>
          <option value="BANK NIFTY">BANK NIFTY</option>
          <option value="FINNIFTY">FINNIFTY</option>
        </select>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
              <th style={{ padding: 8 }}>CE OI</th>
              <th style={{ padding: 8 }}>CE LTP</th>
              <th style={{ padding: 8 }}>STRIKE</th>
              <th style={{ padding: 8 }}>PE LTP</th>
              <th style={{ padding: 8 }}>PE OI</th>
            </tr>
          </thead>
          <tbody>
            {(chain?.rows || []).map((r: any) => (
              <tr key={r.strike} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                <td style={{ padding: 8 }}>{r.ce.oi.toLocaleString("en-IN")}</td>
                <td style={{ padding: 8, color: "var(--accent-green)", fontWeight: 700 }}>₹{r.ce.ltp}</td>
                <td style={{ padding: 8, fontWeight: 900 }}>{r.strike}</td>
                <td style={{ padding: 8, color: "var(--accent-red)", fontWeight: 700 }}>₹{r.pe.ltp}</td>
                <td style={{ padding: 8 }}>{r.pe.oi.toLocaleString("en-IN")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
