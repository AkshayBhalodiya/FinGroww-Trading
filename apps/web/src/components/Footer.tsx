import Link from "next/link";

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="container">
        <div className="footer-grid">
          <div>
            <img src="/img/fingroww-logo-dark.png" alt="FinGroww" className="brand-logo-img brand-logo-dark" style={{ marginBottom: 10 }} />
            <img src="/img/fingroww-logo.png" alt="FinGroww" className="brand-logo-img brand-logo-light" style={{ marginBottom: 10 }} />
            <p style={{ maxWidth: 380, lineHeight: 1.6 }}>
              Institutional-grade Indian equity &amp; options intelligence terminal. Practice risk-free with ₹1,00,000 virtual capital or deploy autonomous multi-agent execution.
            </p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <strong style={{ color: "var(--text-main)", marginBottom: 4 }}>Platform</strong>
            <Link href="/ai-auto-paper-trading">AI Paper Trading</Link>
            <Link href="/terminal">Live NSE Arena</Link>
            <Link href="/options">Options Chain</Link>
            <Link href="/today-options">Today&apos;s Options</Link>
            <Link href="/trades">Stock Radar</Link>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <strong style={{ color: "var(--text-main)", marginBottom: 4 }}>Intelligence</strong>
            <Link href="/ai-agents">AI Multi-Agent Swarm</Link>
            <Link href="/backtest">Strategy Backtest</Link>
            <Link href="/accuracy">Accuracy &amp; Telemetry</Link>
            <Link href="/journal">Trading Journal</Link>
            <Link href="/pricing">Plans &amp; Academy</Link>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <strong style={{ color: "var(--text-main)", marginBottom: 4 }}>Company</strong>
            <Link href="/about">About FinGroww</Link>
            <Link href="/contact">Support Desk</Link>
            <Link href="/disclaimer">Risk Disclaimer</Link>
            <Link href="/auth">Account / Sign In</Link>
          </div>
        </div>
        <div style={{ marginTop: 24, paddingTop: 14, borderTop: "1px solid var(--border-subtle)", fontSize: 12, color: "var(--text-dim)" }}>
          © {new Date().getFullYear()} FinGroww Technologies. Educational &amp; quantitative research terminal; market investments are subject to market risks.
        </div>
      </div>
    </footer>
  );
}
