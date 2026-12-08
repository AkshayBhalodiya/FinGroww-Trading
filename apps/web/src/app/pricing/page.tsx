"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";

export default function PricingPage() {
  const [plans, setPlans] = useState<Record<string, any>[]>([]);
  const [courses, setCourses] = useState<Record<string, any>[]>([]);

  useEffect(() => {
    apiRequest("/api/v2/subscriptions/plans").then((r) => setPlans(r.plans || [])).catch(() => {});
    apiRequest("/api/v2/academy/courses").then((r) => setCourses(r.courses || [])).catch(() => {});
  }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
      <section>
        <h1 style={{ fontSize: 24, fontWeight: 900, marginBottom: 14 }}>Plans & Subscriptions</h1>
        <div className="grid-cards">
          {plans.map((p) => (
            <div key={p.plan_code} className="card">
              <h2 style={{ fontSize: 18, fontWeight: 800 }}>{p.name}</h2>
              <div style={{ fontSize: 26, fontWeight: 900, margin: "8px 0", color: "var(--accent-gold)" }}>
                ₹{p.price_inr} <span style={{ fontSize: 12, color: "var(--text-dim)" }}>/ {p.billing_cycle}</span>
              </div>
              <ul style={{ paddingLeft: 18, fontSize: 13, color: "var(--text-muted)" }}>
                {(p.features || []).map((f: string) => <li key={f}>{f}</li>)}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 style={{ fontSize: 20, fontWeight: 900, marginBottom: 14 }}>FinGroww 4-Stage Academy LMS</h2>
        <div className="grid-cards">
          {courses.map((c) => (
            <div key={c.course_id} className="card">
              <span className="badge badge-gold">Stage {c.stage} · {c.level}</span>
              <h3 style={{ fontSize: 15, fontWeight: 800, marginTop: 8 }}>{c.title}</h3>
              <p style={{ fontSize: 13, color: "var(--text-muted)", marginTop: 4 }}>{c.description}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
