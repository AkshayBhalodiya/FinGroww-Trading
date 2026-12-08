"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  apiRequest,
  clearAuthSession,
  getAccessToken,
  getApiBase,
  getAuthUser,
  saveAuthSession,
} from "@/lib/api";

const inputStyle: React.CSSProperties = {
  padding: 10,
  borderRadius: 8,
  border: "1px solid var(--border-subtle)",
  background: "var(--bg-body)",
  color: "var(--text-main)",
};

export default function AuthPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [currentUser, setCurrentUser] = useState<Record<string, any> | null>(null);

  useEffect(() => {
    fetch(`${getApiBase()}/api/health`).catch(() => {});
    if (getAccessToken()) {
      setCurrentUser(getAuthUser());
    }
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const endpoint = mode === "login" ? "/api/v2/auth/login" : "/api/v2/auth/register";
      const payload =
        mode === "login"
          ? { email, password }
          : { email, password, full_name: fullName };
      const data = await apiRequest(endpoint, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      saveAuthSession(data);
      setCurrentUser(data.user || null);
      const role = String(data.user?.role || "trader").toLowerCase();
      const isAdmin = ["super_admin", "admin", "support", "analyst"].includes(role);
      router.push(isAdmin ? "/admin" : "/ai-auto-paper-trading");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  function handleLogout() {
    clearAuthSession();
    setCurrentUser(null);
  }

  if (currentUser) {
    const isAdmin = ["super_admin", "admin", "support", "analyst"].includes(
      String(currentUser.role || "").toLowerCase()
    );
    return (
      <div style={{ maxWidth: 560, margin: "32px auto" }} className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>Signed In Profile</h1>
          <span className="badge badge-gold">{currentUser.role || "trader"}</span>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 14, color: "var(--text-muted)", marginBottom: 18 }}>
          <div><strong>Name:</strong> {currentUser.full_name || "FinGroww Trader"}</div>
          <div><strong>Email:</strong> {currentUser.email}</div>
          <div><strong>Plan:</strong> {currentUser.subscription_plan || "free"}</div>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <Link href={isAdmin ? "/admin" : "/ai-auto-paper-trading"} className="btn btn-gold">
            {isAdmin ? "Open Admin Console" : "Open AI Paper Terminal"}
          </Link>
          <Link href="/dashboard" className="btn">Trader Workspace</Link>
          <button type="button" className="btn" onClick={handleLogout}>Sign Out</button>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 20, maxWidth: 940, margin: "24px auto", alignItems: "stretch" }}>
      {/* Brand Showcase */}
      <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 16 }}>
        <div>
          <span className="badge badge-gold" style={{ marginBottom: 10, display: "inline-block" }}>
            FinGroww Trading Intelligence
          </span>
          <h1 style={{ fontSize: 26, fontWeight: 900, lineHeight: 1.2, marginBottom: 10 }}>
            Institutional NSE Setup Radar &amp; AI Paper Engine
          </h1>
          <p style={{ fontSize: 13.5, color: "var(--text-muted)", lineHeight: 1.6 }}>
            Sign in to access real-time 15-minute multi-timeframe setups, ₹1,00,000 virtual paper capital, live NSE Option Chain analytics, and encrypted Indian broker execution.
          </p>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12.5, color: "var(--text-muted)" }}>
          <div>✓ 1H / 15M / 5M Multi-Timeframe Confluence Engine</div>
          <div>✓ Autonomous 5-Agent Quant Swarm &amp; Kill Switch</div>
          <div>✓ Zerodha, Angel One, Upstox &amp; Dhan Ready</div>
        </div>
      </div>

      {/* Sign In / Create Account Form */}
      <div className="card">
        <div style={{ display: "flex", gap: 8, marginBottom: 18 }}>
          <button
            type="button"
            className={`btn ${mode === "login" ? "btn-gold" : ""}`}
            style={{ flex: 1 }}
            onClick={() => setMode("login")}
          >
            Sign In
          </button>
          <button
            type="button"
            className={`btn ${mode === "register" ? "btn-gold" : ""}`}
            style={{ flex: 1 }}
            onClick={() => setMode("register")}
          >
            Create Account
          </button>
        </div>

        {error && (
          <div className="badge badge-sell" style={{ width: "100%", padding: 10, borderRadius: 8, marginBottom: 12 }}>
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {mode === "register" && (
            <input
              type="text"
              placeholder="Full Name"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              style={inputStyle}
            />
          )}
          <input
            type="email"
            placeholder="Email Address"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={inputStyle}
          />
          <input
            type="password"
            placeholder="Password (min 8 chars)"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            style={inputStyle}
          />
          <button type="submit" className="btn btn-gold" disabled={busy}>
            {busy ? "Please wait..." : mode === "login" ? "Sign In" : "Create Free Account"}
          </button>
        </form>
      </div>
    </div>
  );
}
