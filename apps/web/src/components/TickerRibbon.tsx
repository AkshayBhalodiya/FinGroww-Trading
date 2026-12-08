"use client";

import { useEffect, useState } from "react";
import { apiRequest, getAccessToken } from "@/lib/api";

interface TickerRow {
  symbol: string;
  ltp: number;
  pChange: number;
}

const DEFAULT_TICKER: TickerRow[] = [
  { symbol: "NIFTY 50", ltp: 25819.25, pChange: 1.85 },
  { symbol: "BANK NIFTY", ltp: 63703.25, pChange: 1.79 },
  { symbol: "SENSEX", ltp: 83938.28, pChange: 1.82 },
  { symbol: "FINNIFTY", ltp: 28764.95, pChange: 2.17 },
  { symbol: "RELIANCE", ltp: 1373.9, pChange: 1.7 },
  { symbol: "TCS", ltp: 2517.3, pChange: 2.33 },
  { symbol: "HDFCBANK", ltp: 846.2, pChange: 3.47 },
  { symbol: "INFY", ltp: 1130.0, pChange: 2.41 },
];

export function TickerRibbon() {
  const [rows, setRows] = useState<TickerRow[]>(DEFAULT_TICKER);

  useEffect(() => {
    const load = () => {
      if (document.hidden || !getAccessToken()) return;
      apiRequest<{ data?: TickerRow[] }>("/api/market/ticker")
        .then((res) => {
          if (res?.data?.length) setRows(res.data);
        })
        .catch(() => {});
    };
    load();
    const id = setInterval(load, 20000);
    return () => clearInterval(id);
  }, []);

  const items = [...rows, ...rows];

  return (
    <div className="global-ticker-bar">
      <div className="ticker-track">
        {items.map((r, i) => {
          const up = r.pChange >= 0;
          const isIdx = /NIFTY|SENSEX/i.test(r.symbol);
          return (
            <div key={`${r.symbol}-${i}`} className="t-item">
              <span className="t-val">{r.symbol}</span>
              <span>
                {isIdx ? "" : "₹"}
                {Number(r.ltp).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </span>
              <span className={up ? "up" : "down"}>
                {up ? "▲ +" : "▼ "}
                {Number(r.pChange).toFixed(2)}%
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
