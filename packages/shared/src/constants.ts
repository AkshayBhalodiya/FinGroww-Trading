export const LOT_SIZES: Record<string, number> = {
  "NIFTY 50": 75,
  "BANK NIFTY": 30,
  "FINNIFTY": 65,
  "MIDCPNIFTY": 120,
  "SENSEX": 20,
  RELIANCE: 250,
  HDFCBANK: 550,
  ICICIBANK: 700,
  INFY: 400,
  TCS: 175,
  SBIN: 750,
  AXISBANK: 625,
  KOTAKBANK: 400,
  BHARTIARTL: 475,
  TATAMOTORS: 550,
  LT: 150,
  ITC: 1600,
  BAJFINANCE: 125,
  MARUTI: 50,
  SUNPHARMA: 350,
  TITAN: 175,
  WIPRO: 1500,
  HCLTECH: 350,
  ADANIENT: 300,
  TATASTEEL: 5500,
};

export const BANK_SECTOR_SYMBOLS = new Set([
  "HDFCBANK",
  "ICICIBANK",
  "SBIN",
  "AXISBANK",
  "KOTAKBANK",
  "INDUSINDBK",
  "BANKBARODA",
  "PNB",
]);

export interface UniverseItem {
  symbol: string;
  name: string;
  type: "INDEX" | "STOCK";
  market_cap: "LARGE_CAP" | "MID_CAP" | "SMALL_CAP";
}

export const UNIVERSE: UniverseItem[] = [
  { symbol: "NIFTY 50", name: "Nifty 50 Index", type: "INDEX", market_cap: "LARGE_CAP" },
  { symbol: "BANK NIFTY", name: "Nifty Bank Index", type: "INDEX", market_cap: "LARGE_CAP" },
  { symbol: "FINNIFTY", name: "Nifty Financial Services", type: "INDEX", market_cap: "LARGE_CAP" },
  { symbol: "RELIANCE", name: "Reliance Industries", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "HDFCBANK", name: "HDFC Bank", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "ICICIBANK", name: "ICICI Bank", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "INFY", name: "Infosys", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "TCS", name: "Tata Consultancy Services", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "SBIN", name: "State Bank of India", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "AXISBANK", name: "Axis Bank", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "BHARTIARTL", name: "Bharti Airtel", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "TATAMOTORS", name: "Tata Motors", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "LT", name: "Larsen & Toubro", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "BAJFINANCE", name: "Bajaj Finance", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "ITC", name: "ITC Ltd", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "KOTAKBANK", name: "Kotak Mahindra Bank", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "HCLTECH", name: "HCL Technologies", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "WIPRO", name: "Wipro", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "TATASTEEL", name: "Tata Steel", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "SUNPHARMA", name: "Sun Pharma", type: "STOCK", market_cap: "LARGE_CAP" },
  { symbol: "DIXON", name: "Dixon Technologies", type: "STOCK", market_cap: "MID_CAP" },
  { symbol: "PERSISTENT", name: "Persistent Systems", type: "STOCK", market_cap: "MID_CAP" },
  { symbol: "COFORGE", name: "Coforge", type: "STOCK", market_cap: "MID_CAP" },
  { symbol: "TRENT", name: "Trent", type: "STOCK", market_cap: "MID_CAP" },
  { symbol: "CDSL", name: "CDSL", type: "STOCK", market_cap: "SMALL_CAP" },
  { symbol: "BSE", name: "BSE Ltd", type: "STOCK", market_cap: "SMALL_CAP" },
];

export const ROLE_PERMISSIONS: Record<string, string[]> = {
  super_admin: [
    "users:read", "users:write", "users:delete", "users:role_manage",
    "paper:read", "paper:trade", "agents:manage", "brokers:manage",
    "admin:panel", "admin:flags", "admin:audit", "billing:manage", "academy:manage",
  ],
  admin: [
    "users:read", "users:write", "paper:read", "paper:trade",
    "agents:manage", "admin:panel", "admin:flags", "admin:audit", "billing:manage",
  ],
  support: ["users:read", "admin:panel", "support:resolve"],
  analyst: ["paper:read", "signals:write", "admin:panel"],
  content_manager: ["academy:manage", "admin:panel"],
  trader: ["paper:read", "paper:trade", "journal:write", "brokers:manage"],
};

export interface MarketStatus {
  is_trading_hours: boolean;
  status: "OPEN" | "CLOSED";
  ist_time: string;
  weekday: number;
}

export function getIstNow(): Date {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
  return new Date(utcMs + 5.5 * 3600 * 1000);
}

export function getIstString(): string {
  const d = getIstNow();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())} IST`;
}

export function getNseMarketStatus(): MarketStatus {
  const ist = getIstNow();
  const day = ist.getDay(); // 0=Sun, 6=Sat
  const mins = ist.getHours() * 60 + ist.getMinutes();
  const isOpen = day >= 1 && day <= 5 && mins >= 555 && mins < 915; // 09:15 - 15:15 IST
  return {
    is_trading_hours: isOpen,
    status: isOpen ? "OPEN" : "CLOSED",
    ist_time: getIstString(),
    weekday: day,
  };
}
