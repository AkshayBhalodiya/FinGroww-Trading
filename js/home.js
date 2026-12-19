/* FinGroww home page: live market pulse, tabs, scroll reveal, sticky CTA, sign-in aware buttons. */
(function () {
  "use strict";

  const esc = (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const num = (v) => Number(v || 0);
  const inr = (v) => "₹" + num(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const pct = (v) => (num(v) >= 0 ? "+" : "") + num(v).toFixed(2) + "%";
  const cls = (v) => (num(v) >= 0 ? "up" : "down");
  const $ = (id) => document.getElementById(id);

  function compactVolume(v) {
    const n = num(v);
    if (n >= 1e7) return (n / 1e7).toFixed(2) + " Cr";
    if (n >= 1e5) return (n / 1e5).toFixed(2) + " L";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + " K";
    return String(Math.round(n));
  }

  function row(item, mode) {
    const sub = mode === "volume"
      ? "Vol " + compactVolume(item.volume)
      : esc(item.sector || "");
    return '<div class="hm-row"><div><b>' + esc(item.symbol) + "</b><small>" + sub + "</small></div>" +
      '<div class="hm-px"><div class="p">' + inr(item.lastPrice) + '</div><div class="' + cls(item.pChange) + '">' +
      pct(item.pChange) + "</div></div></div>";
  }

  const rows = (items, mode, limit) => (items || []).slice(0, limit).map((i) => row(i, mode)).join("");
  let data = null;
  let activeTab = "gainers";

  function renderTabs() {
    const box = $("hmTabPanel");
    if (!box || !data) return;
    const list = { gainers: data.top_gainers, losers: data.top_losers, volume: data.top_volume }[activeTab];
    box.innerHTML = rows(list, activeTab === "volume" ? "volume" : "price", 6) ||
      '<p class="hm-note">No data for this list right now.</p>';
  }

  function render() {
    const br = data.market_breadth || {};
    const adv = num(br.advances), dec = num(br.declines), total = Math.max(adv + dec, 1);
    const live = $("hmLive");
    if (live) { live.className = "hm-live"; live.innerHTML = '<span class="hm-dot"></span> LIVE'; }
    const bar = $("hmBreadthBar");
    if (bar) bar.innerHTML = '<span class="adv" style="width:' + (adv / total * 100).toFixed(1) +
      '%"></span><span class="dec" style="width:' + (dec / total * 100).toFixed(1) + '%"></span>';
    const meta = $("hmBreadthMeta");
    if (meta) meta.innerHTML = '<span class="up">' + adv + " advancing</span><span>" + esc(br.sentiment || "NEUTRAL") +
      '</span><span class="down">' + dec + " declining</span>";
    const flat = [].concat(data.top_gainers || [], data.top_losers || []).every((i) => num(i.pChange) === 0);
    if (live && flat) { live.className = "hm-live off"; live.textContent = "MARKET CLOSED"; }
    const seen = new Set();
    const fresh = (list) => (list || []).filter((i) => !seen.has(i.symbol) && seen.add(i.symbol));
    const hero = $("hmHeroRows");
    if (hero) hero.innerHTML = rows(fresh(data.top_gainers), "price", 3) + (flat ? "" : rows(fresh(data.top_losers), "price", 2));
    const note = $("hmFlatNote");
    if (note) note.hidden = !flat;
    const sec = $("hmSectors");
    if (sec) sec.innerHTML = (data.top_sectors || []).slice(0, 8).map((s) =>
      '<div class="hm-sector"><b>' + esc(s.sector) + '</b><span class="' + cls(s.avg_pchange) + '">' +
      pct(s.avg_pchange) + "</span></div>").join("");
    const upd = $("hmUpdated");
    if (upd) upd.textContent = data.updated_at ? "Updated " + data.updated_at : "";
    renderTabs();
  }

  function renderOffline() {
    const live = $("hmLive");
    if (live) { live.className = "hm-live off"; live.textContent = "WAITING FOR DATA"; }
    const msg = '<p class="hm-note">Live prices are not available right now. They refresh automatically when the NSE feed responds.</p>';
    ["hmHeroRows", "hmTabPanel"].forEach((id) => { const el = $(id); if (el && !data) el.innerHTML = msg; });
  }

  async function load() {
    if (document.hidden) return;
    try {
      const res = await window.FinGrowwApi.get("/api/market/movers", { timeout: 12000 });
      if (res && res.ok && ((res.top_gainers || []).length || (res.top_losers || []).length)) {
        data = res;
        render();
        return;
      }
    } catch (_) { /* fall through */ }
    renderOffline();
  }

  function initTabs() {
    const tabs = document.querySelectorAll(".hm-tab");
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      activeTab = tab.dataset.tab;
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      renderTabs();
    }));
  }

  function initReveal() {
    const els = document.querySelectorAll(".hm-reveal");
    if (!("IntersectionObserver" in window)) { els.forEach((e) => e.classList.add("in")); return; }
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
    }), { rootMargin: "0px 0px -8% 0px" });
    els.forEach((e) => io.observe(e));
  }

  function initStickyCta() {
    const bar = $("hmSticky"), hero = $("hero");
    if (!bar || !hero || !("IntersectionObserver" in window)) return;
    new IntersectionObserver(([entry]) => bar.classList.toggle("show", !entry.isIntersecting)).observe(hero);
  }

  function initSignedInState() {
    let signedIn = false;
    try { signedIn = !!localStorage.getItem("fg_access_token"); } catch (_) {}
    if (!signedIn) return;
    document.querySelectorAll("[data-cta-label]").forEach((el) => { el.textContent = "Go to My Desk"; if (el.tagName === "A") el.setAttribute("href", "desk.html"); });
  }


  function initShowcase() {
    const tabs = Array.from(document.querySelectorAll(".hm-ft"));
    if (!tabs.length) return;
    const panels = tabs.map((t) => document.getElementById(t.getAttribute("aria-controls")));
    function select(i, focus) {
      tabs.forEach((t, k) => {
        const on = k === i;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        panels[k].classList.toggle("show", on);
      });
      if (focus) tabs[i].focus();
      if (window.matchMedia("(max-width: 899px)").matches) tabs[i].scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
    }
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => select(i));
      t.addEventListener("keydown", (e) => {
        const n = tabs.length;
        const map = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
        if (map[e.key]) { e.preventDefault(); select((i + map[e.key] + n) % n, true); }
        else if (e.key === "Home") { e.preventDefault(); select(0, true); }
        else if (e.key === "End") { e.preventDefault(); select(n - 1, true); }
      });
    });
    select(0);
  }

  function initLocalNav() {
    const nav = $("hmLocal"), hdr = $("mainHeader");
    const setTop = () => document.documentElement.style.setProperty("--hm-hdr", (hdr ? hdr.offsetHeight : 68) + "px");
    setTop();
    window.addEventListener("resize", setTop);
    if (!nav || !("IntersectionObserver" in window)) return;
    const links = Array.from(nav.querySelectorAll("ul a"));
    const map = new Map(links.map((a) => [a.getAttribute("href").slice(1), a]));
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (!e.isIntersecting) return;
      links.forEach((a) => { a.classList.remove("on"); a.removeAttribute("aria-current"); });
      const a = map.get(e.target.id);
      if (a) { a.classList.add("on"); a.setAttribute("aria-current", "true"); }
    }), { rootMargin: "-45% 0px -50% 0px" });
    map.forEach((_, id) => { const el = document.getElementById(id); if (el) io.observe(el); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTabs();
    initShowcase();
    initLocalNav();
    initReveal();
    initStickyCta();
    initSignedInState();
    load();
    setInterval(load, 30000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  });
})();
