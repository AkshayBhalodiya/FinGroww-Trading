"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function TodayOptionsPage() {
  const router = useRouter();
  const [setups, setSetups] = useState<Record<string, any>[]>([]);

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/paper/session/scan", { method: "POST", body: JSON.stringify({ force: false }) })
      .then((res) => {
        const opts = (res?.scanned_signals || []).filter((s: any) => String(s.instrument_type || "").includes("OPTION"));
        setSetups(opts);
      })
      .catch(() => {});
  }, [router]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: 22, fontWeight: 900 }}>Today&apos;s 15m Options Radar</h1>
      <div className="card">
        {setups.length === 0 ? (
          <p style={{ color: "var(--text-dim)", fontSize: 13 }}>No confirmed index/stock option setups right now (strict 1H/15M/5M + sideways filter active).</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {setups.map((s, i) => (
              <div key={i} className="card" style={{ padding: 12 }}>
                <strong>{s.symbol}</strong> · <span className="badge badge-gold">Score {s.confluence_score}/100</span>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>Entry ₹{s.entry_price} · SL ₹{s.stop_loss} · T2 ₹{s.target_price}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
