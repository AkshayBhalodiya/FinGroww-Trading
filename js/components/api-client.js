/**
 * FinGroww API Client
 * Unified HTTP interface for real-time market data, AI scans, and paper execution.
 */
const FinGrowwAPI = (() => {
  const isLocal = window.location.hostname === "127.0.0.1" || 
                  window.location.hostname === "localhost" || 
                  window.location.protocol === "file:" || 
                  !window.location.hostname;
                  
  const isVercel = (window.location.hostname || "").includes("vercel.app");
  const API_CLIENT_BASE_URLS = Array.from(new Set([
    isLocal ? "http://127.0.0.1:8787" : (isVercel ? "" : "https://fingroww-trading.onrender.com"),
    "https://fingroww-trading.onrender.com",
    "https://fin-groww-trading.vercel.app",
    "https://api.fingroww.tech"
  ].filter(v => v !== null && v !== undefined)));

  let activeBase = API_CLIENT_BASE_URLS[0] || "";
  const _inFlightGet = new Map();
  const _shortGetCache = new Map();
  const PUBLIC_PATHS = new Set(["/api/health", "/api/ping", "/api/v2/health"]);

  function _getToken() {
    try { return localStorage.getItem("fg_access_token") || ""; } catch (_) { return ""; }
  }

  async function request(endpoint, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const token = _getToken();
    const isPublic = PUBLIC_PATHS.has(endpoint.split("?")[0]);
    if (!token && !isPublic) {
      return null;
    }

    if (method === "GET") {
      const cached = _shortGetCache.get(endpoint);
      if (cached && (Date.now() - cached.ts < 5000)) {
        return cached.data;
      }
      if (_inFlightGet.has(endpoint)) {
        return _inFlightGet.get(endpoint);
      }
    }

    const defaultHeaders = {
      "Accept": "application/json",
      "Content-Type": "application/json"
    };
    if (token) {
      defaultHeaders["Authorization"] = `Bearer ${token}`;
    }

    const config = {
      ...options,
      headers: { ...defaultHeaders, ...(options.headers || {}) }
    };

    const exec = async () => {
      for (const base of API_CLIENT_BASE_URLS) {
        try {
          const fullUrl = `${base}${endpoint}`;
          const controller = new AbortController();
          const timeoutId = setTimeout(() => controller.abort(), 8000);

          const response = await fetch(fullUrl, {
            ...config,
            signal: controller.signal
          });
          clearTimeout(timeoutId);

          if (response.ok) {
            activeBase = base;
            const data = await response.json();
            if (method === "GET") {
              _shortGetCache.set(endpoint, { ts: Date.now(), data });
            }
            return data;
          }
          // Do not retry on client/auth errors (401/403/404/422)
          if (response.status >= 400 && response.status < 500) {
            return null;
          }
        } catch (err) {
          // Try next fallback URL only on network/5xx error
        }
      }
      return null;
    };

    if (method === "GET") {
      const p = exec().finally(() => _inFlightGet.delete(endpoint));
      _inFlightGet.set(endpoint, p);
      return p;
    }
    return exec();
  }

  return {
    getBaseUrl: () => activeBase,
    getMarketStatus: () => request("/api/market-status"),
    getMarketTicker: () => request("/api/market/ticker"),
    getQuote: (symbol) => request(`/api/quote?symbol=${encodeURIComponent(symbol)}`),
    getSignals: () => request("/api/signals"),
    getInstitutional: () => request("/api/skills/institutional"),
    getSessionScan: () => request("/api/paper/session/scan"),
    getSkillsSuite: (symbol) => request(`/api/skills/suite?symbol=${encodeURIComponent(symbol)}`),
    getSwarmStatus: () => request("/api/agents/status"),
    getBrokerStatus: (user = "Akshay") => request(`/api/broker/status?user=${encodeURIComponent(user)}`),
    getLeaderboard: () => request("/api/paper/leaderboard"),
    getAnalytics: (user = "Akshay") => request(`/api/paper/analytics?user=${encodeURIComponent(user)}`),
    executePaperOrder: (orderPayload) => request("/api/paper/order/execute", {
      method: "POST",
      body: JSON.stringify(orderPayload)
    })
  };
})();
