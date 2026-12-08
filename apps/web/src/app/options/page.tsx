"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function OptionsPage() {
  const router = useRouter();
  const [symbol, setSymbol] = useState("NIFTY 50");
  const [chain, setChain] = useState<Record<string, any> | null>(null);
  const [orderMsg, setOrderMsg] = useState("");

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

  const rows: any[] = chain?.rows || [];
  const maxOi = useMemo(() => {
    let m = 1;
    for (const r of rows) {
      m = Math.max(m, r.ce?.oi || 0, r.pe?.oi || 0);
    }
    return m;
  }, [rows]);

  const maxPain = useMemo(() => {
    if (chain?.max_pain) return chain.max_pain;
    if (!rows.length) return "--";
    let bestStrike = rows[0].strike;
    let bestScore = -1;
    for (const r of rows) {
      const score = (r.ce?.oi || 0) + (r.pe?.oi || 0);
      if (score > bestScore) {
        bestScore = score;
        bestStrike = r.strike;
      }
    }
    return bestStrike;
  }, [chain, rows]);

  async function executeOptionPaper(strike: number, type: "CE" | "PE", ltp: number) {
    setOrderMsg("");
    try {
      const optSymbol = `${symbol.replace(/\s+/g, "")}_${strike}_${type}`;
      await apiRequest("/api/paper/order/execute", {
        method: "POST",
        body: JSON.stringify({
          symbol: optSymbol,
          side: "BUY",
          instrument_type: "OPTION",
          entry_price: ltp,
          stop_loss: +(ltp * 0.85).toFixed(2),
          t1: +(ltp * 1.25).toFixed(2),
          t2: +(ltp * 1.45).toFixed(2),
          t3: +(ltp * 1.65).toFixed(2),
          is_manual: true,
        }),
      });
      setOrderMsg(`Paper BUY placed for ${optSymbol} @ ₹${ltp}`);
    } catch (err) {
      setOrderMsg(err instanceof Error ? err.message : "Failed to place option paper order");
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>Institutional Option Chain &amp; Greeks</h1>
          {chain && (
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              Spot: <strong>₹{chain.spot}</strong> · ATM: <strong>{chain.atm}</strong> · PCR: <strong>{chain.pcr}</strong> · Max Pain: <strong>{maxPain}</strong>
            </div>
          )}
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

      {orderMsg && (
        <div className="card" style={{ padding: 10, color: "var(--accent-gold)", fontSize: 13, fontWeight: 700 }}>
          {orderMsg}
        </div>
      )}

      <div className="card" style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
              <th style={{ padding: 8 }}>CE OI</th>
              <th style={{ padding: 8 }}>CE LTP</th>
              <th style={{ padding: 8 }}>Buy CE</th>
              <th style={{ padding: 8 }}>STRIKE</th>
              <th style={{ padding: 8 }}>Buy PE</th>
              <th style={{ padding: 8 }}>PE LTP</th>
              <th style={{ padding: 8 }}>PE OI</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r: any) => {
              const cePct = Math.round(((r.ce?.oi || 0) / maxOi) * 100);
              const pePct = Math.round(((r.pe?.oi || 0) / maxOi) * 100);
              const isAtm = r.strike === chain?.atm;
              return (
                <tr
                  key={r.strike}
                  style={{
                    borderBottom: "1px solid var(--border-subtle)",
                    background: isAtm ? "rgba(245, 158, 11, 0.08)" : "transparent",
                  }}
                >
                  <td style={{ padding: 8, minWidth: 110 }}>
                    <div>{Number(r.ce?.oi || 0).toLocaleString("en-IN")}</div>
                    <div style={{ height: 4, borderRadius: 2, background: "var(--bg-body)", marginTop: 3 }}>
                      <div style={{ width: `${cePct}%`, height: "100%", background: "var(--accent-green)", borderRadius: 2 }} />
                    </div>
                  </td>
                  <td style={{ padding: 8, color: "var(--accent-green)", fontWeight: 700 }}>₹{r.ce?.ltp}</td>
                  <td style={{ padding: 8 }}>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "4px 8px", fontSize: 11 }}
                      onClick={() => executeOptionPaper(r.strike, "CE", Number(r.ce?.ltp || 0))}
                    >
                      Buy CE
                    </button>
                  </td>
                  <td style={{ padding: 8, fontWeight: 900 }}>
                    {r.strike} {isAtm && <span className="badge badge-gold">ATM</span>}
                  </td>
                  <td style={{ padding: 8 }}>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "4px 8px", fontSize: 11 }}
                      onClick={() => executeOptionPaper(r.strike, "PE", Number(r.pe?.ltp || 0))}
                    >
                      Buy PE
                    </button>
                  </td>
                  <td style={{ padding: 8, color: "var(--accent-red)", fontWeight: 700 }}>₹{r.pe?.ltp}</td>
                  <td style={{ padding: 8, minWidth: 110 }}>
                    <div>{Number(r.pe?.oi || 0).toLocaleString("en-IN")}</div>
                    <div style={{ height: 4, borderRadius: 2, background: "var(--bg-body)", marginTop: 3 }}>
                      <div style={{ width: `${pePct}%`, height: "100%", background: "var(--accent-red)", borderRadius: 2 }} />
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
