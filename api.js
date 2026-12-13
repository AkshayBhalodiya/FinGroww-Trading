/**
 * FinGroww Trading Intelligence — Unified Universal API Client (v1.0.0)
 * Centralized multi-host router, failover resilience, automatic cache sanitizer,
 * and high-availability HTTP bridge for both local dev and production Render backend.
 */
(function(window) {
  'use strict';

  // Master Endpoint Registry
  const PRIMARY_RENDER_URL = "https://fingroww-trading.onrender.com";
  const CUSTOM_DOMAIN_API = "https://api.fingroww.tech";
  const VERCEL_PROXY_API = "https://fin-groww-trading.vercel.app";
  const LOCAL_DEV_API = "http://127.0.0.1:8787";
  const CACHE_STORAGE_KEY = "fingroww_active_api_host";

  // Prohibited / retired legacy domains
  const DEAD_HOST_FRAGMENTS = [
    "fingroww-trading-y3na.onrender.com"
  ];

  function isHostDead(host) {
    if (!host) return false;
    for (const dead of DEAD_HOST_FRAGMENTS) {
      if (host.includes(dead)) {
        return true;
      }
    }
    return false;
  }

  // Active host cache sanitizer
  let activeWorkingHost = (function() {
    try {
      const cached = sessionStorage.getItem(CACHE_STORAGE_KEY);
      if (cached && (cached.startsWith("http://") || cached.startsWith("https://"))) {
        if (isHostDead(cached)) {
          sessionStorage.removeItem(CACHE_STORAGE_KEY);
          return null;
        }
        return cached;
      }
    } catch (_) {}
    return null;
  })();

  function getCandidateHosts() {
    const hostname = window.location.hostname || "";
    const port = window.location.port || "";
    const protocol = window.location.protocol || "";

    const isLocalBackendServed = (hostname === "127.0.0.1" || hostname === "localhost") && port === "8787";
    const isRenderServed = hostname.includes("onrender.com");
    const isVercelServed = hostname.includes("vercel.app");
    const isLocalDev = hostname === "127.0.0.1" || hostname === "localhost" || protocol === "file:" || !hostname;

    let hosts = [VERCEL_PROXY_API, PRIMARY_RENDER_URL, CUSTOM_DOMAIN_API];
    if (isLocalBackendServed) {
      hosts = ["", LOCAL_DEV_API];
      try {
        const cached = sessionStorage.getItem(CACHE_STORAGE_KEY);
        if (cached && !cached.includes("127.0.0.1") && !cached.includes("localhost")) {
          sessionStorage.removeItem(CACHE_STORAGE_KEY);
          activeWorkingHost = null;
        }
      } catch (_) {}
    } else if (isVercelServed) {
      hosts = ["", PRIMARY_RENDER_URL, CUSTOM_DOMAIN_API];
    } else if (isRenderServed) {
      hosts = ["", PRIMARY_RENDER_URL, CUSTOM_DOMAIN_API];
    } else if (isLocalDev) {
      hosts = [LOCAL_DEV_API, VERCEL_PROXY_API, PRIMARY_RENDER_URL, CUSTOM_DOMAIN_API];
    } else {
      // Live production static domain (e.g., fingroww.tech): Vercel edge proxy first, Render fallback
      hosts = [VERCEL_PROXY_API, PRIMARY_RENDER_URL, CUSTOM_DOMAIN_API];
    }

    // Filter out any dead host
    hosts = hosts.filter(h => !isHostDead(h));

    // Place warm active host first if valid
    if (activeWorkingHost && hosts.includes(activeWorkingHost)) {
      hosts = [activeWorkingHost, ...hosts.filter(h => h !== activeWorkingHost)];
    }
    return hosts;
  }

  const RETRYABLE_STATUSES = new Set([502, 503, 504]);
  function isUnsafeMutation(path, method) {
    const m = String(method || "GET").toUpperCase();
    if (m === "GET" || m === "HEAD" || m === "OPTIONS") return false;
    return /\/(order|manual-order|place|close|square-off|create|register|pay|webhook)/i.test(path || "");
  }

  async function requestApi(path, options = {}) {
    const candidateHosts = getCandidateHosts();
    const method = (options.method || "GET").toUpperCase();
    const allowRetry = options.retry !== false && !isUnsafeMutation(path, method);

    // Smart adaptive timeout: heavy scans/backtests get 60s, normal calls get 20s
    let timeoutMs = 20000;
    if (typeof options.timeout === "number") {
      timeoutMs = options.timeout;
    } else if (path.includes("/scan") || path.includes("/backtest")) {
      timeoutMs = 60000;
    }

    for (const host of candidateHosts) {
      const maxAttempts = allowRetry ? 2 : 1;
      for (let attempt = 0; attempt < maxAttempts; attempt++) {
        if (attempt > 0) {
          await new Promise(r => setTimeout(r, 350 * Math.pow(2, attempt - 1)));
        }
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), timeoutMs);
        try {
          const url = host ? (host + path) : path;
          const fetchOptions = {
            ...options,
            signal: controller.signal,
            headers: {
              "Content-Type": "application/json",
              "Accept": "application/json, text/plain, */*",
              ...(options.headers || {})
            }
          };

          const res = await fetch(url, fetchOptions);
          clearTimeout(timer);

          if (res && (res.ok || (res.status >= 400 && res.status < 500 && res.status !== 404))) {
            if (host && !isHostDead(host)) {
              activeWorkingHost = host;
              try { sessionStorage.setItem(CACHE_STORAGE_KEY, host); } catch (_) {}
            }
            // Try parsing JSON; fallback to raw response if not JSON
            try {
              const data = await res.json();
              if (data && typeof data === "object") {
                if (typeof data.json !== "function") {
                  data.json = async () => data;
                }
                if (typeof data.text !== "function") {
                  data.text = async () => JSON.stringify(data);
                }
                if (typeof data.ok === "undefined") {
                  data.ok = res.ok;
                }
                if (typeof data.status === "undefined") {
                  data.status = res.status;
                }
              }
              return data;
            } catch (_) {
              return res;
            }
          }
          if (!res || !RETRYABLE_STATUSES.has(res.status)) {
            break;
          }
        } catch (err) {
          clearTimeout(timer);
          if (!allowRetry) break;
        }
      }
    }

    return null;
  }

  // Unified FinGroww API Object
  const FinGrowwApi = {
    PRIMARY_RENDER_URL,
    CUSTOM_DOMAIN_API,
    API_URL: CUSTOM_DOMAIN_API,
    LOCAL_DEV_API,
    fetch: requestApi,
    get: (path, opts = {}) => requestApi(path, { ...opts, method: "GET" }),
    post: (path, body, opts = {}) => requestApi(path, {
      ...opts,
      method: "POST",
      body: typeof body === "string" ? body : JSON.stringify(body || {})
    }),
    getActiveHost: () => activeWorkingHost || PRIMARY_RENDER_URL,
    buildUrl: (path) => {
      const host = activeWorkingHost || PRIMARY_RENDER_URL;
      if (!path) return host;
      if (!path.startsWith("/")) path = "/" + path;
      return host ? (host + path) : path;
    },
    clearActiveHost: () => {
      activeWorkingHost = null;
      try { sessionStorage.removeItem(CACHE_STORAGE_KEY); } catch (_) {}
    }
  };

  // Backward compatibility global exports
  window.FinGrowwApi = FinGrowwApi;
  window.PRIMARY_RENDER_URL = PRIMARY_RENDER_URL;
  window.API_URL = CUSTOM_DOMAIN_API;
  window.PRIMARY_RENDER_API = PRIMARY_RENDER_URL;
  window.CLOUD_API = CUSTOM_DOMAIN_API;
  window.LOCAL_API = LOCAL_DEV_API;

  window.fetchPaperApi = function(path, options = {}) {
    return requestApi(path, options);
  };

  if (typeof window.fetchApi !== "function") {
    window.fetchApi = function(path, options = {}) {
      return requestApi(path, options);
    };
  }

  window.agentFetch = async function(path, options = {}) {
    const candidateHosts = getCandidateHosts();
    for (const host of candidateHosts) {
      try {
        const url = host ? (host + path) : path;
        const res = await fetch(url, options);
        if (res && (res.ok || (res.status >= 400 && res.status < 500 && res.status !== 404))) {
          if (host && !isHostDead(host)) {
            activeWorkingHost = host;
            try { sessionStorage.setItem(CACHE_STORAGE_KEY, host); } catch (_) {}
          }
          return res;
        }
      } catch (_) {}
    }
    return null;
  };

})(window);
