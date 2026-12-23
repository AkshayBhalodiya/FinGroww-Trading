/* Package access on the page: locks pages the user's package does not include and offers the upgrade.
   The server enforces the same rules (HTTP 403 plan_required); this only explains them. */
(function () {
  if (window.FGPlan) return;
  const PAGE_FEATURE = {
    "backtest": "backtest", "strategy": "backtest",
    "today-options": "options_radar",
    "options": "options_greeks_oi",
    "ai-agents": "ai_swarm",
    "trades": "setup_alerts",
  };
  const LABELS = {
    backtest: "5-year strategy backtest", options_radar: "Intraday Options Radar", options_greeks_oi: "Options Greeks and Open-Interest view",
    ai_swarm: "12-agent AI Swarm", broker: "Broker connection", telegram_alerts: "Telegram alerts",
    setup_alerts: "15m setup alerts and Stock Radar", auto_trading: "AI Auto Paper Trading", risk_calculator: "Stop-loss and position-size calculator",
  };
  let data = null, loading = null;

  function token() { try { return localStorage.getItem("fg_access_token"); } catch (_) { return null; } }
  function apiUrl(p) { return window.FinGrowwApi && FinGrowwApi.buildUrl ? FinGrowwApi.buildUrl(p) : p; }

  function load() {
    if (data) return Promise.resolve(data);
    if (!token()) return Promise.resolve(null);
    if (loading) return loading;
    try {
      const c = JSON.parse(sessionStorage.getItem("fg_ent") || "null");
      if (c && Date.now() - c.at < 60000 && c.t === token().slice(-12)) { data = c.d; return Promise.resolve(data); }
    } catch (_) {}
    loading = fetch(apiUrl("/api/v2/me/entitlements"), { headers: { Authorization: "Bearer " + token() } })
      .then(r => r.ok ? r.json() : null)
      .then(j => {
        data = j && j.entitlements ? j.entitlements : null;
        if (data) { try { sessionStorage.setItem("fg_ent", JSON.stringify({ at: Date.now(), t: token().slice(-12), d: data })); } catch (_) {} }
        return data;
      }).catch(() => null).finally(() => { loading = null; });
    return loading;
  }

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

  function card(feature, requiredPlan, current, closable) {
    const label = LABELS[feature] || "This feature";
    const el = document.createElement("div");
    el.className = "fg-plan-lock" + (closable ? " fg-plan-lock-modal" : "");
    el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true");
    el.innerHTML = `<div class="fg-plan-card">
      <div class="fg-plan-icon"><i class="fa-solid fa-lock"></i></div>
      <h2>${esc(label)} is in ${esc(requiredPlan)}</h2>
      <p>${current ? `You are on <strong>${esc(current)}</strong>. ` : ""}Update your package to unlock it. Everything in your current package stays available.</p>
      <div class="fg-plan-actions">
        <a class="btn btn-launch" href="pricing.html">Update package</a>
        <a class="btn btn-outline" href="${closable ? "#" : "desk.html"}" data-close="1">${closable ? "Not now" : "Back to Desk"}</a>
      </div></div>`;
    if (closable) el.querySelector("[data-close]").addEventListener("click", (e) => { e.preventDefault(); el.remove(); });
    return el;
  }

  function showUpgrade(feature, requiredPlan) {
    if (document.querySelector(".fg-plan-lock-modal")) return;
    load().then(d => document.body.appendChild(card(feature, requiredPlan || (d && d.features[feature] && d.features[feature].required_plan) || "a higher package", d && d.plan_name, true)));
  }

  function lockPage() {
    const page = (location.pathname.split("/").pop() || "index.html").replace(/\.html$/, "");
    const feature = PAGE_FEATURE[page];
    if (!feature || !token()) return;
    load().then(d => {
      const f = d && d.features && d.features[feature];
      if (!f || f.allowed) return;
      document.body.appendChild(card(feature, f.required_plan, d.plan_name, false));
    });
  }

  // Parts of a page: <div data-plan-feature="x"> is covered by a small upgrade card; a button with data-plan-mode="badge"
  // gets a package tag and opens the upgrade card on click instead of doing its job.
  function lockParts() {
    const nodes = document.querySelectorAll("[data-plan-feature]");
    if (!nodes.length || !token()) return;
    load().then(d => {
      if (!d || !d.features) return;
      nodes.forEach(el => {
        const feature = el.getAttribute("data-plan-feature"), f = d.features[feature];
        if (!f || f.allowed || el.getAttribute("data-plan-done")) return;
        el.setAttribute("data-plan-done", "1");
        if (el.getAttribute("data-plan-mode") === "badge") {
          const tag = document.createElement("span"); tag.className = "fg-plan-tag"; tag.textContent = f.required_plan.replace(" Trader Algo", "").replace(" Master", "");
          el.appendChild(tag);
          el.addEventListener("click", (e) => { e.preventDefault(); e.stopImmediatePropagation(); showUpgrade(feature, f.required_plan); }, true);
        } else {
          if (getComputedStyle(el).position === "static") el.style.position = "relative";
          const cover = document.createElement("div"); cover.className = "fg-plan-cover";
          cover.innerHTML = `<div class="fg-plan-card"><div class="fg-plan-icon"><i class="fa-solid fa-lock"></i></div><h2>${esc(LABELS[feature] || "This feature")} is in ${esc(f.required_plan)}</h2><p>You are on <strong>${esc(d.plan_name)}</strong>. Update your package to unlock it.</p><div class="fg-plan-actions"><a class="btn btn-launch" href="pricing.html">Update package</a></div></div>`;
          el.appendChild(cover);
        }
      });
    });
  }

  // A button the user pressed that the server refuses for package reasons opens the upgrade card.
  // Background reads (GET) stay quiet so a page never greets people with pop-ups.
  const baseFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
    // Calls the page makes by itself (not a button press) send X-FG-Quiet so a refusal never opens the card
    const quiet = !!(init && init.headers && (init.headers["X-FG-Quiet"] || (init.headers.get && init.headers.get("X-FG-Quiet"))));
    return baseFetch(input, init).then(res => {
      if (res.status === 403 && method !== "GET" && !quiet) {
        res.clone().json().then(j => { if (j && j.error === "plan_required") showUpgrade(j.feature, j.required_plan); }).catch(() => {});
      }
      return res;
    });
  };

  window.FGPlan = {
    load, showUpgrade, refresh: lockParts,
    can: (f) => !!(data && data.features && data.features[f] && data.features[f].allowed),
    plan: () => (data ? data.plan_name : null),
    tier: () => (data ? data.tier : null),
  };

  function start() { lockPage(); lockParts(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
