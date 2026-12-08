export default function AboutPage() {
  return (
    <div className="card" style={{ maxWidth: 820, margin: "0 auto", padding: 28 }}>
      <h1 style={{ fontSize: 26, fontWeight: 900, marginBottom: 12 }}>About FinGroww Trading Intelligence</h1>
      <p style={{ color: "var(--text-muted)", lineHeight: 1.7 }}>
        FinGroww is built for disciplined, mathematics-driven Indian equity, futures, and options trading.
        Our platform combines a 3-timeframe quantitative confluence engine (1H + 15M + 5M), autonomous AI paper trading with realistic Indian brokerage/STT/slippage modeling, a multi-agent risk supervisor, and secure integrations with 14 Indian brokers.
      </p>
    </div>
  );
}
