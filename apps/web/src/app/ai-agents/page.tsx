"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function AiAgentsPage() {
  const router = useRouter();
  const [data, setData] = useState<Record<string, any> | null>(null);

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/agents/status").then(setData).catch(() => {});
  }, [router]);

  async function toggleKillSwitch() {
    const next = !(data?.kill_switch?.active);
    const res = await apiRequest("/api/agents/kill-switch", {
      method: "POST",
      body: JSON.stringify({ active: next }),
    });
    setData((prev) => (prev ? { ...prev, kill_switch: res.kill_switch } : prev));
  }

  if (!data) return <div className="card">Loading AI Multi-Agent Swarm...</div>;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>AI Multi-Agent Quant Swarm</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Kill Switch: <strong>{data.kill_switch?.active ? "ACTIVE (HALTED)" : "OFF (NORMAL)"}</strong>
          </div>
        </div>
        <button type="button" className="btn btn-gold" onClick={toggleKillSwitch}>
          {data.kill_switch?.active ? "Deactivate Kill Switch" : "Activate Kill Switch"}
        </button>
      </div>

      <div className="grid-cards">
        {(data.agents || []).map((a: any) => (
          <div key={a.name} className="card">
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
              <strong>{a.name}</strong>
              <span className={`badge ${a.status === "ACTIVE" ? "badge-buy" : "badge-sell"}`}>{a.status}</span>
            </div>
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>{a.role}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
