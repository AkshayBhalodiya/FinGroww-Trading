"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

const selectStyle: React.CSSProperties = {
  padding: "5px 8px",
  borderRadius: 6,
  background: "var(--bg-body)",
  color: "var(--text-main)",
  border: "1px solid var(--border-subtle)",
  fontSize: 12.5,
};

export default function AdminPage() {
  const router = useRouter();
  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [users, setUsers] = useState<Record<string, any>[]>([]);
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");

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

  async function updateUser(userId: string, patch: Record<string, any>) {
    setNotice("");
    try {
      const res = await apiRequest(`/api/v2/admin/users/${userId}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setUsers((prev) => prev.map((x) => (x.user_id === userId ? res.user : x)));
      setNotice(`Updated user ${res.user?.email || userId}`);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Failed to update user");
    }
  }

  async function toggleFlag(key: string, currentEnabled: boolean) {
    setNotice("");
    try {
      const res = await apiRequest(`/api/v2/admin/flags/${encodeURIComponent(key)}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !currentEnabled }),
      });
      const nextFlags = res.feature_flags || res.featureFlags;
      setOverview((prev) =>
        prev
          ? {
              ...prev,
              feature_flags:
                nextFlags ||
                (prev.feature_flags || prev.featureFlags || []).map((f: any) =>
                  (f.key || f.flag_key) === key ? { ...f, enabled: !currentEnabled } : f
                ),
            }
          : prev
      );
      setNotice(`Flag ${key} set to ${!currentEnabled ? "ENABLED" : "DISABLED"}`);
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Failed to toggle feature flag");
    }
  }

  if (err) return <div className="card" style={{ color: "var(--accent-red)" }}>{err}</div>;
  if (!overview) return <div className="card">Loading Admin Control Centre...</div>;

  const flags: Record<string, any>[] = overview.feature_flags || overview.featureFlags || [];
  const auditLogs: Record<string, any>[] = overview.audit_logs || overview.auditLogs || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <h1 style={{ fontSize: 22, fontWeight: 900 }}>Super Admin &amp; RBAC Control Centre</h1>
      {notice && (
        <div className="card" style={{ padding: 10, color: "var(--accent-gold)", fontSize: 13, fontWeight: 700 }}>
          {notice}
        </div>
      )}

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Total Users</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.totalUsers ?? 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Active Sessions</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.activeSessions ?? 0}</div></div>
        <div className="card"><div style={{ fontSize: 12, color: "var(--text-dim)" }}>Open Tickets</div><div style={{ fontSize: 22, fontWeight: 900 }}>{overview.stats?.openTickets ?? 0}</div></div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Users &amp; RBAC ({users.length})</h2>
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
                <td style={{ padding: 8 }}>
                  {u.role === "super_admin" ? (
                    <span className="badge badge-gold">super_admin</span>
                  ) : (
                    <select
                      value={u.role || "trader"}
                      onChange={(e) => updateUser(u.user_id, { role: e.target.value })}
                      style={selectStyle}
                    >
                      <option value="trader">trader</option>
                      <option value="analyst">analyst</option>
                      <option value="support">support</option>
                      <option value="admin">admin</option>
                    </select>
                  )}
                </td>
                <td style={{ padding: 8 }}>
                  <select
                    value={u.subscription_plan || "free"}
                    onChange={(e) => updateUser(u.user_id, { subscription_plan: e.target.value })}
                    style={selectStyle}
                  >
                    <option value="free">free</option>
                    <option value="pro_algo">pro_algo</option>
                    <option value="enterprise">enterprise</option>
                  </select>
                </td>
                <td style={{ padding: 8 }}>
                  <span className={`badge ${u.account_status === "active" ? "badge-buy" : "badge-sell"}`}>
                    {u.account_status}
                  </span>
                </td>
                <td style={{ padding: 8 }}>
                  {u.role !== "super_admin" && (
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        updateUser(u.user_id, {
                          account_status: u.account_status === "active" ? "suspended" : "active",
                        })
                      }
                    >
                      {u.account_status === "active" ? "Suspend" : "Activate"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Feature Flags */}
      <div className="card">
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Platform Feature Flags ({flags.length})</h2>
        {flags.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-dim)" }}>No feature flags configured.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {flags.map((f) => {
              const flagKey = f.key || f.flag_key;
              return (
              <div
                key={flagKey}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "8px 0",
                  borderBottom: "1px solid var(--border-subtle)",
                }}
              >
                <div>
                  <strong style={{ fontSize: 13.5 }}>{flagKey}</strong>
                  {f.description && (
                    <div style={{ fontSize: 12, color: "var(--text-dim)" }}>{f.description}</div>
                  )}
                </div>
                <button
                  type="button"
                  className={`btn ${f.enabled ? "btn-gold" : ""}`}
                  onClick={() => toggleFlag(flagKey, !!f.enabled)}
                >
                  {f.enabled ? "Enabled" : "Disabled"}
                </button>
              </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Audit Logs */}
      <div className="card" style={{ overflowX: "auto" }}>
        <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 12 }}>Recent Admin Audit Logs ({auditLogs.length})</h2>
        {auditLogs.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-dim)" }}>No audit events recorded yet.</div>
        ) : (
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border-subtle)", textAlign: "left" }}>
                <th style={{ padding: 6 }}>Action</th>
                <th style={{ padding: 6 }}>Actor</th>
                <th style={{ padding: 6 }}>Target</th>
                <th style={{ padding: 6 }}>Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {auditLogs.slice(0, 20).map((log, i) => (
                <tr key={log._id || i} style={{ borderBottom: "1px solid var(--border-subtle)" }}>
                  <td style={{ padding: 6, fontWeight: 700 }}>{log.action || log.event || "ADMIN_ACTION"}</td>
                  <td style={{ padding: 6 }}>{log.actor_email || log.actor_id || "system"}</td>
                  <td style={{ padding: 6 }}>{log.target || log.target_id || "-"}</td>
                  <td style={{ padding: 6, color: "var(--text-dim)" }}>
                    {log.created_at ? new Date(log.created_at).toLocaleString("en-IN") : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
