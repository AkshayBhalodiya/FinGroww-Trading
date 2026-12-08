"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import CandlestickChart, { CandlePoint } from "@/components/CandlestickChart";
import { apiRequest, getAccessToken, getApiBase } from "@/lib/api";

const inputStyle: React.CSSProperties = {
  padding: "8px 10px",
  borderRadius: 8,
  background: "var(--bg-body)",
  color: "var(--text-main)",
  border: "1px solid var(--border-subtle)",
  fontSize: 13,
};

export default function AiAutoPaperTradingPage() {
  const router = useRouter();
  const [state, setState] = useState<Record<string, any> | null>(null);
  const [setups, setSetups] = useState<Record<string, any>[]>([]);
  const [noTrades, setNoTrades] = useState<Record<string, any>[]>([]);
  const [brokerStatus, setBrokerStatus] = useState<Record<string, any> | null>(null);
  const [brokerId, setBrokerId] = useState("zerodha");
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [brokerMsg, setBrokerMsg] = useState("");
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);

  // Trading Configuration Deck
  const [riskProfile, setRiskProfile] = useState("BALANCED");
  const [tradingStyle, setTradingStyle] = useState("INTRADAY");
  const [holdingMins, setHoldingMins] = useState(45);
  const [tslMode, setTslMode] = useState("STEP_LOCK");
  const [instruments, setInstruments] = useState<string[]>(["STOCKS", "OPTIONS"]);
  const [marketCaps, setMarketCaps] = useState<string[]>(["LARGE_CAP", "MID_CAP"]);
  const [configMsg, setConfigMsg] = useState("");

  // Manual Paper Order Ticket
  const [manualSymbol, setManualSymbol] = useState("RELIANCE");
  const [manualSide, setManualSide] = useState<"BUY" | "SELL">("BUY");
  const [manualInstType, setManualInstType] = useState("EQUITY");
  const [manualEntry, setManualEntry] = useState("");
  const [manualSL, setManualSL] = useState("");
  const [manualTarget, setManualTarget] = useState("");
  const [manualMsg, setManualMsg] = useState("");

  // Candlestick Chart Modal / Viewer
  const [chartTarget, setChartTarget] = useState<{
    symbol: string;
    entry?: number;
    sl?: number;
    target?: number;
  } | null>(null);
  const [chartCandles, setChartCandles] = useState<CandlePoint[]>([]);
  const [chartLoading, setChartLoading] = useState(false);

  async function loadAll() {
    try {
      const [st, sc, br] = await Promise.all([
        apiRequest("/api/paper/session/state"),
        apiRequest("/api/paper/session/scan", { method: "POST", body: JSON.stringify({ force: false }) }),
        apiRequest("/api/broker/status"),
      ]);
      setState(st.state);
      const cfg = st.state?.config;
      if (cfg) {
        if (cfg.risk_profile) setRiskProfile(cfg.risk_profile);
        if (cfg.trading_style) setTradingStyle(cfg.trading_style);
        if (cfg.holding_duration_mins) setHoldingMins(Number(cfg.holding_duration_mins));
        if (cfg.tsl_mode) setTslMode(cfg.tsl_mode);
        if (Array.isArray(cfg.instruments)) setInstruments(cfg.instruments);
        if (Array.isArray(cfg.market_caps)) setMarketCaps(cfg.market_caps);
      }
      setSetups(sc.scanned_signals || []);
      setNoTrades(sc.no_trade_decisions || []);
      setBrokerStatus(br);
    } catch {
      // Handled by auth redirect
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.push("/auth");
      return;
    }
    loadAll();

    const es = new EventSource(`${getApiBase()}/api/paper/stream?token=${encodeURIComponent(token)}`);
    es.addEventListener("tick", (ev) => {
      try {
        setState(JSON.parse((ev as MessageEvent).data));
      } catch {}
    });
    return () => es.close();
  }, [router]);

  async function handleStart() {
    const res = await apiRequest("/api/paper/start", { method: "POST" });
    setState(res.state);
  }

  async function handleControl(action: string) {
    const res = await apiRequest("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ action }),
    });
    setState(res.state);
  }

  async function handleScanNow() {
    setScanning(true);
    try {
      const res = await apiRequest("/api/paper/session/scan", {
        method: "POST",
        body: JSON.stringify({ force: true }),
      });
      setSetups(res.scanned_signals || []);
      setNoTrades(res.no_trade_decisions || []);
    } finally {
      setScanning(false);
    }
  }

  async function handleExecuteSetup(s: Record<string, any>) {
    const res = await apiRequest("/api/paper/order/execute", {
      method: "POST",
      body: JSON.stringify({ ...s, is_manual: true }),
    });
    setState(res.state);
  }

  async function handleApplyConfig(e: React.FormEvent) {
    e.preventDefault();
    setConfigMsg("");
    try {
      const res = await apiRequest("/api/paper/config", {
        method: "POST",
        body: JSON.stringify({
          risk_profile: riskProfile,
          trading_style: tradingStyle,
          holding_duration_mins: holdingMins,
          tsl_mode: tslMode,
          instruments,
          market_caps: marketCaps,
        }),
      });
      setState(res.state);
      setConfigMsg("Configuration applied to live paper engine.");
    } catch (err) {
      setConfigMsg(err instanceof Error ? err.message : "Failed to apply config");
    }
  }

  async function handleManualOrder(e: React.FormEvent) {
    e.preventDefault();
    setManualMsg("");
    try {
      const entry = Number(manualEntry);
      if (!entry || entry <= 0) {
        setManualMsg("Enter a valid positive entry price.");
        return;
      }
      const sl = Number(manualSL) || (manualSide === "BUY" ? entry * 0.988 : entry * 1.012);
      const t1 = Number(manualTarget) || (manualSide === "BUY" ? entry * 1.018 : entry * 0.982);
      const res = await apiRequest("/api/paper/order/execute", {
        method: "POST",
        body: JSON.stringify({
          symbol: manualSymbol.trim().toUpperCase(),
          side: manualSide,
          instrument_type: manualInstType,
          entry_price: entry,
          stop_loss: sl,
          t1,
          t2: t1,
          t3: t1,
          is_manual: true,
        }),
      });
      setState(res.state);
      setManualMsg(`Manual ${manualSide} order placed for ${manualSymbol.toUpperCase()}.`);
    } catch (err) {
      setManualMsg(err instanceof Error ? err.message : "Order rejected");
    }
  }

  async function openChartModal(symbol: string, entry?: number, sl?: number, target?: number) {
    setChartTarget({ symbol, entry, sl, target });
    setChartLoading(true);
    try {
      const res = await apiRequest(`/api/live?symbol=${encodeURIComponent(symbol)}&interval=15m`);
      setChartCandles(res.candles || []);
    } catch {
      setChartCandles([]);
    } finally {
      setChartLoading(false);
    }
  }

  function toggleArrayItem(arr: string[], setArr: (v: string[]) => void, item: string) {
    if (arr.includes(item)) {
      if (arr.length > 1) setArr(arr.filter((x) => x !== item));
    } else {
      setArr([...arr, item]);
    }
  }

  async function connectBroker(e: React.FormEvent) {
    e.preventDefault();
    setBrokerMsg("");
    try {
      const res = await apiRequest("/api/broker/connect", {
        method: "POST",
        body: JSON.stringify({ broker_id: brokerId, api_key: apiKey, api_secret: apiSecret, mode: "PAPER" }),
      });
      setBrokerMsg(res.message || "Connected!");
      setApiKey("");
      setApiSecret("");
      const br = await apiRequest("/api/broker/status");
      setBrokerStatus(br);
    } catch (err) {
      setBrokerMsg(err instanceof Error ? err.message : "Failed to connect broker");
    }
  }

  if (loading) return <div className="card">Loading AI Auto Paper Trading Terminal...</div>;

  const acc = state?.account || {};
  const positions: Record<string, any>[] = state?.active_positions || [];
  const closed: Record<string, any>[] = state?.closed_trades || [];
  const logs: Record<string, any>[] = state?.logs || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Header & Metrics */}
      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 900 }}>AI Auto Paper Trading &amp; Real Broker Desk</h1>
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Engine: <strong>{state?.status || "IDLE"}</strong> · Broker Mode: <strong>{brokerStatus?.mode || "PAPER"}</strong> · Style: <strong>{tradingStyle}</strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-gold" onClick={handleStart}>Start Auto Engine</button>
          <button type="button" className="btn" onClick={() => handleControl("PAUSE")}>Pause</button>
          <button type="button" className="btn" onClick={() => handleControl("RESET")}>Reset</button>
        </div>
      </div>

      <div className="grid-cards">
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Account Equity</div><div style={{ fontSize: 20, fontWeight: 900 }}>₹{Number(acc.account_equity || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Available Margin</div><div style={{ fontSize: 20, fontWeight: 900 }}>₹{Number(acc.available_balance || 100000).toLocaleString("en-IN")}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Total Net P&amp;L</div><div style={{ fontSize: 20, fontWeight: 900, color: (acc.total_pnl || 0) >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(acc.total_pnl || 0).toFixed(2)}</div></div>
        <div className="card"><div style={{ fontSize: 11, color: "var(--text-dim)" }}>Max Drawdown</div><div style={{ fontSize: 20, fontWeight: 900 }}>{Number(acc.max_drawdown_pct || 0).toFixed(2)}%</div></div>
      </div>

      {/* Trading Configuration Deck & Manual Paper Order Ticket */}
      <section className="grid-cards">
        <form onSubmit={handleApplyConfig} className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Trading Configuration Deck</h2>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Risk Profile
              <select value={riskProfile} onChange={(e) => setRiskProfile(e.target.value)} style={inputStyle}>
                <option value="CONSERVATIVE">Conservative</option>
                <option value="BALANCED">Balanced</option>
                <option value="AGGRESSIVE">Aggressive</option>
              </select>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Trading Style
              <select value={tradingStyle} onChange={(e) => setTradingStyle(e.target.value)} style={inputStyle}>
                <option value="SCALPING">Scalping (5m/15m)</option>
                <option value="INTRADAY">Intraday (15m/1H)</option>
                <option value="SWING">Swing (1D)</option>
              </select>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Holding Duration (mins)
              <input type="number" min={5} max={1440} value={holdingMins} onChange={(e) => setHoldingMins(Number(e.target.value))} style={inputStyle} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Trailing SL Mode
              <select value={tslMode} onChange={(e) => setTslMode(e.target.value)} style={inputStyle}>
                <option value="STEP_LOCK">Step Lock</option>
                <option value="ATR_TRAIL">ATR Trail</option>
                <option value="FIXED">Fixed SL</option>
              </select>
            </label>
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", fontSize: 12 }}>
            {["STOCKS", "FUTURES", "OPTIONS"].map((inst) => (
              <button
                key={inst}
                type="button"
                className={`btn ${instruments.includes(inst) ? "btn-gold" : ""}`}
                style={{ padding: "4px 10px", fontSize: 11.5 }}
                onClick={() => toggleArrayItem(instruments, setInstruments, inst)}
              >
                {inst}
              </button>
            ))}
            {["LARGE_CAP", "MID_CAP", "SMALL_CAP"].map((cap) => (
              <button
                key={cap}
                type="button"
                className={`btn ${marketCaps.includes(cap) ? "btn-gold" : ""}`}
                style={{ padding: "4px 10px", fontSize: 11.5 }}
                onClick={() => toggleArrayItem(marketCaps, setMarketCaps, cap)}
              >
                {cap.replace("_", " ")}
              </button>
            ))}
          </div>
          <button type="submit" className="btn btn-gold">Apply Config</button>
          {configMsg && <div style={{ fontSize: 12, color: "var(--accent-green)" }}>{configMsg}</div>}
        </form>

        <form onSubmit={handleManualOrder} className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Manual Paper Order Ticket</h2>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
            <input value={manualSymbol} onChange={(e) => setManualSymbol(e.target.value)} placeholder="Symbol (e.g. RELIANCE)" required style={inputStyle} />
            <select value={manualSide} onChange={(e) => setManualSide(e.target.value as "BUY" | "SELL")} style={inputStyle}>
              <option value="BUY">BUY</option>
              <option value="SELL">SELL</option>
            </select>
            <select value={manualInstType} onChange={(e) => setManualInstType(e.target.value)} style={inputStyle}>
              <option value="EQUITY">EQUITY</option>
              <option value="OPTION">OPTION</option>
              <option value="FUTURES">FUTURES</option>
            </select>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
            <input type="number" step="0.05" value={manualEntry} onChange={(e) => setManualEntry(e.target.value)} placeholder="Entry Price" required style={inputStyle} />
            <input type="number" step="0.05" value={manualSL} onChange={(e) => setManualSL(e.target.value)} placeholder="Stop Loss (opt)" style={inputStyle} />
            <input type="number" step="0.05" value={manualTarget} onChange={(e) => setManualTarget(e.target.value)} placeholder="Target (opt)" style={inputStyle} />
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="submit" className="btn btn-gold" style={{ flex: 1 }}>Place Manual Order</button>
            <button type="button" className="btn" onClick={() => openChartModal(manualSymbol.trim().toUpperCase() || "NIFTY")}>
              View 15m Chart
            </button>
          </div>
          {manualMsg && <div style={{ fontSize: 12, color: "var(--accent-gold)" }}>{manualMsg}</div>}
        </form>
      </section>

      {/* Expandable 15m Candlestick Chart Viewer */}
      {chartTarget && (
        <section className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <h2 style={{ fontSize: 16, fontWeight: 800 }}>15-Minute Candlestick Chart — {chartTarget.symbol}</h2>
            <button type="button" className="btn" onClick={() => setChartTarget(null)}>Close Chart</button>
          </div>
          {chartLoading ? (
            <div style={{ fontSize: 13, color: "var(--text-dim)" }}>Loading OHLC candles...</div>
          ) : (
            <CandlestickChart
              candles={chartCandles}
              symbol={chartTarget.symbol}
              interval="15m"
              entryPrice={chartTarget.entry}
              stopLoss={chartTarget.sl}
              targetPrice={chartTarget.target}
            />
          )}
        </section>
      )}

      {/* Confirmed 15-Minute Setups */}
      <section className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Confirmed 15-Minute Setups (Auto-Ranked High → Low)</h2>
          <button type="button" className="btn" onClick={handleScanNow} disabled={scanning}>
            {scanning ? "Scanning..." : "Scan Now"}
          </button>
        </div>
        {setups.length === 0 ? (
          <div style={{ color: "var(--text-dim)", fontSize: 13 }}>
            No setup meets every 1H/15M/5M + sideways + confluence rule right now.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {setups.map((s, idx) => (
              <div key={s.signal_id || idx} className="card" style={{ padding: 14, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="badge badge-gold">#{idx + 1}</span>
                    <span className={`badge ${s.side === "BUY" ? "badge-buy" : "badge-sell"}`}>{s.side}</span>
                    <strong>{s.symbol}</strong>
                    <span className="badge badge-gold">Score {s.confluence_score}/100</span>
                    {s.market_regime && <span className="badge">{s.market_regime}</span>}
                    {s.h1_trend && <span className="badge">1H: {s.h1_trend}</span>}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                    LTP ₹{s.entry_price} | SL ₹{s.stop_loss} | T1 ₹{s.t1} · T2 ₹{s.t2} · T3 ₹{s.t3}
                  </div>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => openChartModal(s.symbol, s.entry_price, s.stop_loss, s.t1)}
                  >
                    15m Chart
                  </button>
                  <button type="button" className="btn btn-gold" onClick={() => handleExecuteSetup(s)}>
                    Execute Paper
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        {noTrades.length > 0 && (
          <div style={{ marginTop: 12, padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", fontSize: 11.5, color: "var(--text-dim)" }}>
            <strong>No-Trade Filter ({noTrades.length} rejected):</strong>{" "}
            {noTrades.slice(0, 4).map((d) => `${d.symbol} (${d.market_regime}, ${d.confluence_score}/100): ${(d.reasons && d.reasons[0]) || "Filtered"}`).join(" · ")}
          </div>
        )}
      </section>

      {/* Active Positions + Closed Trades */}
      <section className="grid-cards">
        <div className="card">
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Active Positions ({positions.length})</h2>
          {positions.length === 0 ? <div style={{ color: "var(--text-dim)", fontSize: 13 }}>No open positions.</div> : positions.map((p) => {
            const sl = Number(p.stop_loss || 0);
            const t1 = Number(p.t1 || p.target_price || 0);
            const cur = Number(p.current_price || p.entry_price || 0);
            const span = Math.abs(t1 - sl);
            const pct = span > 0 ? Math.max(0, Math.min(100, ((cur - sl) / (t1 - sl)) * 100)) : 50;
            return (
              <div key={p.trade_id} style={{ padding: "8px 0", borderBottom: "1px solid var(--border-subtle)" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div style={{ fontSize: 13 }}>
                    <strong>{p.symbol}</strong> ({p.side}×{p.quantity}) @ ₹{p.entry_price} · LTP ₹{cur.toFixed(2)}
                  </div>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <span style={{ fontWeight: 800, color: p.unrealized_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>
                      ₹{Number(p.unrealized_pnl || 0).toFixed(2)}
                    </span>
                    <button type="button" className="btn" onClick={async () => {
                      const res = await apiRequest("/api/paper/position/close", { method: "POST", body: JSON.stringify({ trade_id: p.trade_id }) });
                      setState(res.state);
                    }}>Exit</button>
                  </div>
                </div>
                {span > 0 && (
                  <div style={{ marginTop: 6 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "var(--text-dim)" }}>
                      <span>SL ₹{sl.toFixed(1)}</span>
                      <span>T1 ₹{t1.toFixed(1)}</span>
                    </div>
                    <div style={{ height: 5, borderRadius: 4, background: "var(--bg-body)", overflow: "hidden", marginTop: 2 }}>
                      <div style={{ width: `${pct}%`, height: "100%", background: p.unrealized_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }} />
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        <div className="card">
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 10 }}>Closed Trades ({closed.length})</h2>
          {closed.length === 0 ? <div style={{ color: "var(--text-dim)", fontSize: 13 }}>No closed trades yet.</div> : closed.slice(0, 8).map((c, i) => (
            <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid var(--border-subtle)", fontSize: 12.5 }}>
              <span><strong>{c.symbol}</strong> ({c.exit_reason})</span>
              <span style={{ fontWeight: 800, color: c.net_pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}>₹{Number(c.net_pnl || 0).toFixed(2)}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Real Broker Integration + Decision Logs */}
      <section className="grid-cards">
        <form onSubmit={connectBroker} className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h2 style={{ fontSize: 16, fontWeight: 800 }}>Real Broker Connect (Encrypted)</h2>
          <select value={brokerId} onChange={(e) => setBrokerId(e.target.value)} style={inputStyle}>
            {(brokerStatus?.brokers || []).map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <input value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Broker API Key" required style={inputStyle} />
          <input type="password" value={apiSecret} onChange={(e) => setApiSecret(e.target.value)} placeholder="Broker API Secret" required style={inputStyle} />
          <button type="submit" className="btn btn-gold">Save &amp; Encrypt Credentials</button>
          {brokerMsg && <div style={{ fontSize: 12, color: "var(--accent-gold)" }}>{brokerMsg}</div>}
        </form>

        <div className="card" style={{ maxHeight: 240, overflowY: "auto" }}>
          <h2 style={{ fontSize: 16, fontWeight: 800, marginBottom: 8 }}>Live Engine Decision Logs</h2>
          {logs.map((l, i) => (
            <div key={i} style={{ fontSize: 11.5, padding: "4px 0", borderBottom: "1px solid var(--border-subtle)", color: "var(--text-muted)" }}>
              <strong>[{l.type}]</strong> {l.message}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
