export default function AccuracyPage() {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <h1 style={{ fontSize: 24, fontWeight: 900 }}>Accuracy &amp; Signal Telemetry</h1>
      <div className="grid-cards">
        <div className="card">
          <strong>3-Timeframe Confluence</strong>
          <p style={{ fontSize: 13, color: "var(--text-muted)", marginTop: 6 }}>
            Every setup is scored 0–100 across 1H Trend (20), EMA Alignment (15), VWAP (10), Volume (15), RSI (10), ADX (10), Breakout/Retest (15), and R:R (5).
          </p>
        </div>
        <div className="card">
          <strong>No-Repainting &amp; Sideways Guard</strong>
          <p style={{ fontSize: 13, color: "var(--text-muted)", marginTop: 6 }}>
            Signals evaluate only closed 15m candles and automatically reject sideways chop, low relative volume, and extended entries.
          </p>
        </div>
      </div>
    </div>
  );
}
