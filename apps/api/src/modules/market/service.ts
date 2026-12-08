import { UNIVERSE, getIstString, type Candle } from "@fingroww/shared";

export interface LiveQuote {
  symbol: string;
  lastPrice: number;
  pChange: number;
  change: number;
  dayHigh: number;
  dayLow: number;
  source: string;
  timestamp: string;
  fetched_at: number;
}

const YAHOO_SYMBOL_MAP: Record<string, string> = {
  "NIFTY 50": "^NSEI",
  "BANK NIFTY": "^NSEBANK",
  "SENSEX": "^BSESN",
  "FINNIFTY": "NIFTY_FIN_SERVICE.NS",
  "MIDCPNIFTY": "^NSEMDCP50",
};

function toYahooSymbol(sym: string): string {
  const s = sym.trim().toUpperCase();
  if (YAHOO_SYMBOL_MAP[s]) return YAHOO_SYMBOL_MAP[s];
  if (s.endsWith(".NS") || s.endsWith(".BO") || s.startsWith("^")) return s;
  return `${s}.NS`;
}

const quoteCache = new Map<string, { ts: number; data: LiveQuote }>();
const chartCache = new Map<string, { ts: number; data: Candle[] }>();
let tickerCache: { ts: number; items: Record<string, unknown>[] } = { ts: 0, items: [] };
let tickerInFlight: Promise<Record<string, unknown>[]> | null = null;

async function fetchJsonWithTimeout(url: string, timeoutMs = 3500): Promise<any> {
  const ctrl = new AbortController();
  const id = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      signal: ctrl.signal,
      headers: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        Accept: "application/json",
      },
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  } finally {
    clearTimeout(id);
  }
}

export async function resolveQuote(symbol: string): Promise<LiveQuote | null> {
  const key = symbol.trim().toUpperCase();
  const cached = quoteCache.get(key);
  if (cached && Date.now() - cached.ts < 8000) {
    return cached.data;
  }

  const ySym = toYahooSymbol(key);
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ySym)}?interval=1m&range=1d`;
  const json = await fetchJsonWithTimeout(url, 3500);
  const meta = json?.chart?.result?.[0]?.meta;
  if (meta && Number(meta.regularMarketPrice) > 0) {
    const lp = Number(meta.regularMarketPrice);
    const prevClose = Number(meta.chartPreviousClose || meta.previousClose || lp);
    const change = Number((lp - prevClose).toFixed(2));
    const pChange = prevClose > 0 ? Number(((change / prevClose) * 100).toFixed(2)) : 0;
    const data: LiveQuote = {
      symbol: key,
      lastPrice: Number(lp.toFixed(2)),
      pChange,
      change,
      dayHigh: Number((meta.regularMarketDayHigh || lp * 1.006).toFixed(2)),
      dayLow: Number((meta.regularMarketDayLow || lp * 0.994).toFixed(2)),
      source: "Yahoo/NSE Live Feed",
      timestamp: getIstString(),
      fetched_at: Date.now() / 1000,
    };
    quoteCache.set(key, { ts: Date.now(), data });
    return data;
  }

  return cached?.data ?? null;
}

export async function resolveChart(
  symbol: string,
  interval = "15m",
  range = "5d"
): Promise<Candle[]> {
  const key = `${symbol.trim().toUpperCase()}|${interval}|${range}`;
  const cached = chartCache.get(key);
  if (cached && Date.now() - cached.ts < 20000) {
    return cached.data;
  }

  const ySym = toYahooSymbol(symbol);
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ySym)}?interval=${encodeURIComponent(interval)}&range=${encodeURIComponent(range)}`;
  const json = await fetchJsonWithTimeout(url, 4000);
  const res = json?.chart?.result?.[0];
  const timestamps: number[] = res?.timestamp || [];
  const q = res?.indicators?.quote?.[0];
  if (!timestamps.length || !q) return cached?.data ?? [];

  const candles: Candle[] = [];
  for (let i = 0; i < timestamps.length; i++) {
    const o = Number(q.open?.[i]);
    const h = Number(q.high?.[i]);
    const l = Number(q.low?.[i]);
    const c = Number(q.close?.[i]);
    const v = Number(q.volume?.[i] ?? 0);
    if (Number.isFinite(o) && Number.isFinite(h) && Number.isFinite(l) && Number.isFinite(c) && c > 0) {
      candles.push({ t: timestamps[i], o, h, l, c, v });
    }
  }
  if (candles.length) {
    chartCache.set(key, { ts: Date.now(), data: candles });
  }
  return candles;
}

export async function getMarketTickerItems(): Promise<Record<string, unknown>[]> {
  const now = Date.now();
  if (tickerCache.items.length && now - tickerCache.ts < 15000) {
    return tickerCache.items;
  }
  if (tickerInFlight) {
    return tickerCache.items.length ? tickerCache.items : tickerInFlight;
  }

  const symbols = [
    "NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY",
    "RELIANCE", "HDFCBANK", "INFY", "TCS", "ICICIBANK", "SBIN", "BHARTIARTL",
  ];

  tickerInFlight = (async () => {
    const settled = await Promise.allSettled(symbols.map((s) => resolveQuote(s)));
    const items: Record<string, unknown>[] = [];
    for (let i = 0; i < settled.length; i++) {
      const r = settled[i];
      if (r.status === "fulfilled" && r.value) {
        const q = r.value;
        items.push({
          symbol: q.symbol,
          name: q.symbol,
          lastPrice: q.lastPrice,
          ltp: q.lastPrice,
          pChange: q.pChange,
          change: q.change,
          changePct: q.pChange,
          high: q.dayHigh,
          low: q.dayLow,
          dayHigh: q.dayHigh,
          dayLow: q.dayLow,
          pChangeFormatted: `${q.pChange >= 0 ? "+" : ""}${q.pChange.toFixed(2)}%`,
          source: q.source,
          up: q.pChange >= 0,
        });
      }
    }
    if (items.length) {
      tickerCache = { ts: Date.now(), items };
    }
    return tickerCache.items;
  })().finally(() => {
    tickerInFlight = null;
  });

  return tickerInFlight;
}

export function searchUniverseSymbols(query: string) {
  const q = query.trim().toLowerCase();
  return UNIVERSE.filter(
    (u) => !q || u.symbol.toLowerCase().includes(q) || u.name.toLowerCase().includes(q)
  );
}
