"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getApiBase, saveAuthSession } from "@/lib/api";

export default function AuthPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${getApiBase()}/api/health`).catch(() => {});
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
      const role = String(data.user?.role || "trader").toLowerCase();
      const isAdmin = ["super_admin", "admin", "support", "analyst"].includes(role);
      router.push(isAdmin ? "/admin" : "/ai-auto-paper-trading");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ maxWidth: 440, margin: "32px auto" }} className="card">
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
            style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }}
          />
        )}
        <input
          type="email"
          placeholder="Email Address"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }}
        />
        <input
          type="password"
          placeholder="Password (min 8 chars)"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }}
        />
        <button type="submit" className="btn btn-gold" disabled={busy}>
          {busy ? "Please wait..." : mode === "login" ? "Sign In" : "Create Free Account"}
        </button>
      </form>
    </div>
  );
}
