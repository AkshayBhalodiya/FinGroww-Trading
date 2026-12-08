"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function DashboardPage() {
  const router = useRouter();
  const [data, setData] = useState<Record<string, any> | null>(null);
  const [watchlist, setWatchlist] = useState<string[]>([]);
  const [newSymbol, setNewSymbol] = useState("");
  const [wlMsg, setWlMsg] = useState("");

  async function loadDashboard() {
    try {
      const [ov, wl] = await Promise.all([
        apiRequest("/api/v2/dashboard/overview"),
        apiRequest("/api/v2/watchlists").catch(() => ({ symbols: [] })),
      ]);
      setData(ov);
      const raw = wl?.watchlists || wl?.symbols || wl?.watchlist || ov?.watchlist || [];
      const extracted = Array.isArray(raw)
        ? raw
            .flatMap((s: any) =>
              typeof s === "string"
                ? [s]
                : s?.symbol
                ? [s.symbol]
                : typeof s?.items === "string" && s.items.trim()
                ? s.items.split(",").map((x: string) => x.trim()).filter(Boolean)
                : []
            )
            .filter(Boolean)
        : [];
      setWatchlist(Array.from(new Set(extracted)));
    } catch {
      // Auth redirect handled by apiRequest
    }
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    loadDashboard();
  }, [router]);

  async function handleAddSymbol(e: React.FormEvent) {
    e.preventDefault();
    const sym = newSymbol.trim().toUpperCase();
    if (!sym) return;
    setWlMsg("");
    try {
      const res = await apiRequest("/api/v2/watchlists", {
        method: "POST",
        body: JSON.stringify({ symbol: sym }),
      });
      const raw = res?.watchlists || res?.symbols || [];
      const syms = Array.isArray(raw)
        ? raw.map((s: any) => (typeof s === "string" ? s : s?.symbol)).filter(Boolean)
        : [...watchlist, sym];
      setWatchlist(syms.length ? Array.from(new Set(syms)) : [...watchlist, sym]);
      setNewSymbol("");
      setWlMsg(`Added ${sym} to watchlist.`);
    } catch (err) {
      setWlMsg(err instanceof Error ? err.message : "Failed to add symbol");
    }
  }

  async function handleRemoveSymbol(sym: string) {
    setWlMsg("");
    try {
      const res = await apiRequest(`/api/v2/watchlists/${encodeURIComponent(sym)}`, {
        method: "DELETE",
      });
      const raw = res?.watchlists || res?.symbols;
      const syms = Array.isArray(raw)
        ? raw.map((s: any) => (typeof s === "string" ? s : s?.symbol)).filter(Boolean)
        : watchlist.filter((x) => x !== sym);
      setWatchlist(Array.from(new Set(syms)));
    } catch (err) {
      setWlMsg(err instanceof Error ? err.message : "Failed to remove symbol");
    }
  }

  if (!data) return <div className="card">Loading Trader Workspace...</div>;

  const p = data.paper || {};
  const notifications: Record<string, any>[] = data.notifications || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: 24, fontWeight: 900 }}>Trader Workspace — {data.user?.full_name}</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Role: <strong>{data.user?.role || "trader"}</strong> · Plan: <strong>{data.user?.subscription_plan || "free"}</strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Link href="/ai-auto-paper-trading" className="btn btn-gold">Open Paper Terminal</Link>
          <Link href="/terminal" className="btn">Live NSE Arena</Link>
        </div>
      </div>

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Account Equity</div><div style={{ fontSize: 22, fontWeight: 900 }}>₹{Number(p.account_equity || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Total P&amp;L</div><div style={{ fontSize: 22, fontWeight: 900, color: (p.total_pnl || 0) >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(p.total_pnl || 0).toFixed(2)}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Open Positions</div><div style={{ fontSize: 22, fontWeight: 900 }}>{data.active_positions_count || 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Win Rate</div><div style={{ fontSize: 22, fontWeight: 900 }}>{Number(p.win_rate || 0).toFixed(1)}%</div></div>
      </div>

      <section className="grid-cards">
        {/* Active Watchlist */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Active Watchlist ({watchlist.length})</h2>
          <form onSubmit={handleAddSymbol} style={{ display: "flex", gap: 8 }}>
            <input
              value={newSymbol}
              onChange={(e) => setNewSymbol(e.target.value)}
              placeholder="Add NSE symbol (e.g. TATAMOTORS)"
              style={{
                flex: 1,
                padding: "8px 10px",
                borderRadius: 8,
                background: "var(--bg-body)",
                color: "var(--text-main)",
                border: "1px solid var(--border-subtle)",
              }}
            />
            <button type="submit" className="btn btn-gold">Add</button>
          </form>
          {wlMsg && <div style={{ fontSize: 12, color: "var(--accent-gold)" }}>{wlMsg}</div>}
          {watchlist.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--text-dim)" }}>No symbols in your watchlist yet.</div>
          ) : (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {watchlist.map((sym) => (
                <div
                  key={sym}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "6px 10px",
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    background: "var(--bg-body)",
                    fontSize: 12.5,
                    fontWeight: 700,
                  }}
                >
                  <span>{sym}</span>
                  <button
                    type="button"
                    onClick={() => handleRemoveSymbol(sym)}
                    style={{ background: "transparent", border: "none", color: "var(--accent-red)", cursor: "pointer", fontWeight: 900 }}
                    aria-label={`Remove ${sym}`}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Notifications & Multi-Account Summary */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Notifications &amp; Account Summary</h2>
          <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
            Primary Account: <strong>{data.user?.email}</strong> · Available Margin: <strong>₹{Number(p.available_balance || 100000).toLocaleString("en-IN")}</strong>
          </div>
          {notifications.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--text-dim)" }}>All systems nominal. No unread alerts.</div>
          ) : (
            notifications.slice(0, 6).map((n, i) => (
              <div key={i} style={{ fontSize: 12.5, padding: "6px 0", borderBottom: "1px solid var(--border-subtle)" }}>
                <strong>{n.title || "Alert"}:</strong> {n.message}
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  );
}
