export default function DisclaimerPage() {
  return (
    <div className="card" style={{ maxWidth: 820, margin: "0 auto", padding: 28 }}>
      <h1 style={{ fontSize: 24, fontWeight: 900, marginBottom: 12 }}>Risk Disclosure &amp; Disclaimer</h1>
      <p style={{ color: "var(--text-muted)", lineHeight: 1.7 }}>
        FinGroww is a quantitative research, backtesting, and paper-trading intelligence platform.
        Investments and trading in Indian securities, futures, and options are subject to market risks.
        Historical backtests and paper-trading performance do not guarantee future returns. Always validate strategies and consult a SEBI-registered advisor before live capital deployment.
      </p>
    </div>
  );
}
