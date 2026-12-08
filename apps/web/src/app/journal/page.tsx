"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

export default function JournalPage() {
  const router = useRouter();
  const [entries, setEntries] = useState<Record<string, any>[]>([]);
  const [symbol, setSymbol] = useState("NIFTY 50");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!getAccessToken()) {
      router.push("/auth");
      return;
    }
    apiRequest("/api/v2/journal").then((r) => setEntries(r.entries || [])).catch(() => {});
  }, [router]);

  async function addEntry(e: React.FormEvent) {
    e.preventDefault();
    const res = await apiRequest("/api/v2/journal", {
      method: "POST",
      body: JSON.stringify({ symbol, notes }),
    });
    setEntries((prev) => [res.entry, ...prev]);
    setNotes("");
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <h1 style={{ fontSize: 22, fontWeight: 900 }}>Trading Journal</h1>
      <form onSubmit={addEntry} className="card" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <input value={symbol} onChange={(e) => setSymbol(e.target.value)} placeholder="Symbol" style={{ padding: 8, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
        <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Trade notes & setup review..." required style={{ flex: 1, minWidth: 220, padding: 8, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
        <button type="submit" className="btn btn-gold">Add Note</button>
      </form>
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {entries.map((j) => (
          <div key={j.journal_id} className="card">
            <strong>{j.symbol}</strong> · <span style={{ fontSize: 12, color: "var(--text-dim)" }}>{j.created_at}</span>
            <p style={{ marginTop: 6, fontSize: 13 }}>{j.notes}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
