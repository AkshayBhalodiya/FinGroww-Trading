/* Public site configuration (launch offer, displayed prices, announcement banner).
   Fetched from the API and cached for two minutes. If the API cannot be reached the page keeps the
   prices already written in its HTML, so a network problem never blanks a price. */
(function () {
  "use strict";
  var KEY = "fg_site_config_v1", TTL = 120000, pending = null;

  function bases() {
    var h = location.hostname || "";
    if (h === "127.0.0.1" || h === "localhost" || !h) return ["http://127.0.0.1:8787", "https://fingroww-trading.onrender.com"];
    if (h.indexOf("vercel.app") !== -1) return ["", "https://fingroww-trading.onrender.com"];
    return ["https://fin-groww-trading.vercel.app", "https://fingroww-trading.onrender.com"];
  }

  function fetchOne(base) {
    var ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var t = setTimeout(function () { if (ctl) ctl.abort(); }, 5000);
    return fetch(base + "/api/v2/public/site-config", { signal: ctl ? ctl.signal : undefined })
      .then(function (r) { clearTimeout(t); if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
  }

  function get() {
    try {
      var c = JSON.parse(sessionStorage.getItem(KEY) || "null");
      if (c && Date.now() - c.at < TTL) return Promise.resolve(c.data);
    } catch (_) {}
    if (pending) return pending;
    var list = bases();
    pending = list.reduce(function (p, b) { return p.catch(function () { return fetchOne(b); }); }, Promise.reject())
      .then(function (data) {
        if (!data || data.ok !== true) throw new Error("bad config");
        try { sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), data: data })); } catch (_) {}
        return data;
      })
      .catch(function () { return null; })
      .then(function (d) { pending = null; return d; });
    return pending;
  }

  function inr(n) { return "\u20B9" + Number(n || 0).toLocaleString("en-IN"); }

  function banner(cfg) {
    var b = cfg && cfg.banner;
    var old = document.getElementById("fgSiteBanner");
    if (old) old.remove();
    if (!b || !b.enabled || !b.text) return;
    var bar = document.createElement("div");
    bar.id = "fgSiteBanner";
    bar.setAttribute("role", "status");
    bar.style.cssText = "background:#17243B;color:#F5F7FB;text-align:center;padding:9px 16px;font:600 .875rem/1.4 system-ui,sans-serif;";
    var text = document.createElement("span");
    text.textContent = b.text;
    bar.appendChild(text);
    if (b.link) {
      var a = document.createElement("a");
      a.href = b.link; a.textContent = " Learn more";
      a.style.cssText = "color:#E6BC62;margin-left:6px;";
      bar.appendChild(a);
    }
    document.body.insertBefore(bar, document.body.firstChild);
  }

  window.FGSiteConfig = { get: get, banner: banner, inr: inr, bases: bases };
  get().then(banner);
})();
