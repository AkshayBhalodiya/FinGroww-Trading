"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function DashboardPage() {
  const router = useRouter();
  const [data, setData] = useState<Record<string, any> | null>(null);

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/v2/dashboard/overview").then(setData).catch(() => {});
  }, [router]);

  if (!data) return <div className="card">Loading Trader Workspace...</div>;

  const p = data.paper || {};
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <h1 style={{ fontSize: 24, fontWeight: 900 }}>Trader Workspace — {data.user?.full_name}</h1>
      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Account Equity</div><div style={{ fontSize: 22, fontWeight: 900 }}>₹{Number(p.account_equity || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Total P&L</div><div style={{ fontSize: 22, fontWeight: 900 }}>₹{Number(p.total_pnl || 0).toFixed(2)}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Open Positions</div><div style={{ fontSize: 22, fontWeight: 900 }}>{data.active_positions_count || 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Plan</div><div style={{ fontSize: 22, fontWeight: 900 }}>{data.user?.subscription_plan || "free"}</div></div>
      </div>
    </div>
  );
}
