"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function AdminPage() {
  const router = useRouter();
  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [users, setUsers] = useState<Record<string, any>[]>([]);
  const [err, setErr] = useState("");

  async function load() {
    try {
      const [ov, us] = await Promise.all([
        apiRequest("/api/v2/admin/overview"),
        apiRequest("/api/v2/admin/users"),
      ]);
      setOverview(ov);
      setUsers(us.users || []);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Admin access required");
    }
  }

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    load();
  }, [router]);

  async function toggleStatus(u: Record<string, any>) {
    const next = u.account_status === "active" ? "suspended" : "active";
    const res = await apiRequest(`/api/v2/admin/users/${u.user_id}`, {
      method: "PATCH",
      body: JSON.stringify({ account_status: next }),
    });
    setUsers((prev) => prev.map((x) => (x.user_id === u.user_id ? res.user : x)));
  }

  if (err) return <div className="card" style={{ color: "var(--accent-red)" }}>{err}</div>;
  if (!overview) return <div className="card">Loading Admin Control Centre...</div>;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <h1 style={{ fontSize: 22, fontWeight: 900 }}>Super Admin & RBAC Control Centre</h1>
      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Total Users</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.totalUsers ?? 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Active Sessions</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.activeSessions ?? 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Open Tickets</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.openTickets ?? 0}</div></div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Users ({users.length})</h2>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
              <th style={{ padding: 8 }}>Name</th>
              <th style={{ padding: 8 }}>Email</th>
              <th style={{ padding: 8 }}>Role</th>
              <th style={{ padding: 8 }}>Plan</th>
              <th style={{ padding: 8 }}>Status</th>
              <th style={{ padding: 8 }}>Action</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.user_id} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                <td style={{ padding: 8, fontWeight: 700 }}>{u.full_name}</td>
                <td style={{ padding: 8 }}>{u.email}</td>
                <td style={{ padding: 8 }}><span className="badge badge-gold">{u.role}</span></td>
                <td style={{ padding: 8 }}>{u.subscription_plan}</td>
                <td style={{ padding: 8 }}><span className={`badge ${u.account_status === "active" ? "badge-buy" : "badge-sell"}`}>{u.account_status}</span></td>
                <td style={{ padding: 8 }}>
                  {u.role !== "super_admin" && (
                    <button type="button" className="btn" onClick={() => toggleStatus(u)}>
                      {u.account_status === "active" ? "Suspend" : "Activate"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
