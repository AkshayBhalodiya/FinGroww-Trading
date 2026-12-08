"use client";

import { useState } from "react";
import { apiRequest } from "@/lib/api";

export default function ContactPage() {
  const [email, setEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");

  async function submitTicket(e: React.FormEvent) {
    e.preventDefault();
    setStatus("");
    try {
      const res = await apiRequest("/api/v2/support/ticket", {
        method: "POST",
        body: JSON.stringify({ email, subject, message }),
      });
      setStatus(`Ticket ${res.ticket?.ticket_id} submitted successfully!`);
      setSubject("");
      setMessage("");
    } catch (err) {
      setStatus(err instanceof Error ? err.message : "Could not submit ticket");
    }
  }

  return (
    <div className="card" style={{ maxWidth: 560, margin: "0 auto", padding: 28 }}>
      <h1 style={{ fontSize: 24, fontWeight: 900, marginBottom: 12 }}>Support Desk</h1>
      {status && <div className="badge badge-gold" style={{ marginBottom: 12, padding: 8, width: "100%" }}>{status}</div>}
      <form onSubmit={submitTicket} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Your Email" style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
        <input type="text" required value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Subject" style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
        <textarea required rows={4} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Describe your question or issue..." style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-body)", color: "var(--text-main)" }} />
        <button type="submit" className="btn btn-gold">Submit Support Ticket</button>
      </form>
    </div>
  );
}
