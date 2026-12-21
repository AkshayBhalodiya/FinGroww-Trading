/* FinGroww UI helpers: Indian number format, IST time, data badge, P&L cell, page states. */
(function () {
  const inr = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const FG = window.FGUI = {
    inr: (n) => (n == null || isNaN(n)) ? '—' : '₹' + inr.format(n),
    num: (n, d = 2) => (n == null || isNaN(n)) ? '—' : new Intl.NumberFormat('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d }).format(n),
    istTime: (t) => new Date(t || Date.now()).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true }),
    esc: (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    /* kind: live | delayed | stale | paper. source and ts are optional */
    badge(kind, source, ts) {
      const label = { live: 'LIVE', delayed: 'DELAYED', stale: 'STALE', paper: 'PAPER' }[kind] || String(kind).toUpperCase();
      const extra = [source && FG.esc(source), ts && FG.istTime(ts) + ' IST'].filter(Boolean).join(' · ');
      return '<span class="fg-badge ' + FG.esc(kind) + '">' + label + (extra ? ' <small>' + extra + '</small>' : '') + '</span>';
    },
    /* Pick a badge from quote age in seconds (stale after maxAge) */
    badgeForAge(ageSec, source, ts, maxAge = 60) {
      return FG.badge(ageSec != null && ageSec > maxAge ? 'stale' : 'live', source, ts);
    },
    pnl(v, pct) {
      if (v == null || isNaN(v)) return '<span class="fg-pnl fg-flat">—</span>';
      const cls = v > 0 ? 'fg-up' : v < 0 ? 'fg-down' : 'fg-flat';
      const arr = v > 0 ? '▲' : v < 0 ? '▼' : '■';
      const sign = v > 0 ? '+' : v < 0 ? '−' : '';
      return '<span class="fg-pnl ' + cls + '"><span class="arr" aria-hidden="true">' + arr + '</span>' + sign + FG.inr(Math.abs(v)) +
        (pct != null && !isNaN(pct) ? ' <small>(' + sign + FG.num(Math.abs(pct)) + '%)</small>' : '') + '</span>';
    },
    skeleton(rows = 3) { return Array.from({ length: rows }, () => '<span class="fg-skel" style="margin:8px 0"></span>').join(''); },
    empty(title, hint, actionLabel, actionHref) {
      return '<div class="fg-state"><b>' + FG.esc(title) + '</b><span>' + FG.esc(hint || '') + '</span>' +
        (actionLabel ? '<a class="fg-btn primary" href="' + FG.esc(actionHref || '#') + '">' + FG.esc(actionLabel) + '</a>' : '') + '</div>';
    },
    error(msg, retryId) {
      return '<div class="fg-state error" role="alert"><b>Something went wrong</b><span>' + FG.esc(msg || 'Could not load data.') + '</span>' +
        (retryId ? '<button type="button" id="' + FG.esc(retryId) + '">Retry</button>' : '') + '</div>';
    },
    stale(source, ts) { return '<div class="fg-state" role="status"><b>Data is out of date</b><span>Last update ' + FG.istTime(ts) + ' IST' + (source ? ' from ' + FG.esc(source) : '') + '. Trading on this price is disabled until it refreshes.</span></div>'; },
  };
})();

/* Mobile bottom nav: Home, Markets, Trade, Learn, Account (hidden on landing, auth, legal and admin pages) */
(function () {
  const page = (location.pathname.split('/').pop() || 'index.html').replace(/\.html$/, '');
  if (['index', '', 'auth', 'admin', 'terms', 'privacy', 'disclaimer', 'about', 'contact', 'pricing', 'design-system'].indexOf(page) >= 0) return;
  const SECTIONS = [
    { label: 'Home', icon: 'fa-house', href: 'desk.html', pages: ['desk', 'dashboard'] },
    { label: 'Markets', icon: 'fa-chart-line', href: 'market-pulse.html', pages: ['market-pulse', 'options', 'today-options', 'screener', 'stock', 'trades'] },
    { label: 'Trade', icon: 'fa-right-left', href: 'portfolio.html', pages: ['portfolio', 'ai-auto-paper-trading', 'fingroww_trading_intelligence_NSE'] },
    { label: 'Learn', icon: 'fa-graduation-cap', href: 'strategy.html', pages: ['strategy', 'backtest', 'journal', 'accuracy', 'ai-agents'] },
    { label: 'Account', icon: 'fa-user', href: 'auth.html', pages: ['auth'] },
  ];
  function run() {
    return; // theme.js already renders the mobile dock; same 5 sections
    if (document.querySelector('.fg-bnav')) return;
    const nav = document.createElement('nav');
    nav.className = 'fg-bnav'; nav.setAttribute('aria-label', 'Main sections');
    nav.innerHTML = SECTIONS.map((s) => '<a href="' + s.href + '"' + (s.pages.indexOf(page) >= 0 ? ' class="active" aria-current="page"' : '') + '><i class="fa-solid ' + s.icon + '" aria-hidden="true"></i><span>' + s.label + '</span></a>').join('');
    document.body.appendChild(nav);
    document.body.classList.add('has-bnav');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();

/* Fetch with timeout + friendly error: FGUI.getJson(url, {timeout}) -> {ok, data, error} */
window.FGUI.getJson = async function (url, opts) {
  const o = opts || {}; const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), o.timeout || 10000);
  try {
    const r = await fetch(url, Object.assign({ signal: ctl.signal }, o.fetch || {}));
    if (!r.ok) return { ok: false, error: 'The server answered with an error (' + r.status + '). Please try again.' };
    return { ok: true, data: await r.json() };
  } catch (e) {
    return { ok: false, error: e.name === 'AbortError' ? 'This is taking too long. Check your connection and retry.' : 'Could not reach the server. Check your connection and retry.' };
  } finally { clearTimeout(t); }
};

/* First-run onboarding (Prompt 3): 3 skippable steps on the Desk, then a getting-started checklist. Stored on this device only. */
(function () {
  const page = (location.pathname.split('/').pop() || '').replace(/\.html$/, '');
  if (page !== 'desk') return;
  const LS = window.localStorage;
  const loggedIn = () => !!LS.getItem('fg_access_token');
  const STEPS = [
    { key: 'level', q: 'How much trading experience do you have?', opts: [['new', 'I am new to trading'], ['some', 'I have traded a little'], ['active', 'I trade options regularly']] },
    { key: 'trades', q: 'What do you want to practise?', opts: [['stocks', 'Stocks'], ['index', 'Index options (NIFTY, BANKNIFTY)'], ['stockopt', 'Stock options']] },
    { key: 'risk', q: 'How much of a loss on one trade can you take calmly?', note: 'On the ₹1,00,000 virtual account:', opts: [['low', '1% = ₹1,000 per trade (conservative)'], ['mid', '2% = ₹2,000 per trade (moderate)'], ['high', '3% = ₹3,000 per trade (aggressive)']] },
  ];
  function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
  function checklist() {
    return; // the Desk already has its own getting-started checklist
    if (LS.getItem('fg_checklist_hidden') || document.getElementById('fgChecklist')) return;
    const host = document.querySelector('main') || document.querySelector('.container') || document.body;
    const box = document.createElement('section');
    box.id = 'fgChecklist';
    box.style.cssText = 'margin:12px auto;max-width:1100px;padding:12px 14px;border:1px solid var(--border-card);border-radius:var(--radius-lg);background:var(--bg-card);color:var(--text-main)';
    box.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><b>Getting started</b><button type="button" class="fg-btn" id="fgChkHide">Hide</button></div>' +
      '<ul style="margin:8px 0 0;padding-left:18px;line-height:1.9"><li><a href="options.html">Open the option chain and place your first paper trade</a> (with a stop-loss)</li>' +
      '<li><a href="strategy.html">Try the strategy builder</a> and check the payoff</li>' +
      '<li><a href="ai-auto-paper-trading.html">Review the AI trading limits</a> before you start it</li></ul>';
    host.insertBefore(box, host.firstChild);
    document.getElementById('fgChkHide').onclick = () => { LS.setItem('fg_checklist_hidden', '1'); box.remove(); };
  }
  function start() {
    if (!loggedIn() || LS.getItem('fg_onboarded')) { if (loggedIn()) checklist(); return; }
    var host = location.hostname || '';
    var base = (host === '127.0.0.1' || host === 'localhost') ? (location.port === '8787' ? '' : 'http://127.0.0.1:8787') : (host.indexOf('vercel.app') >= 0 ? '' : 'https://fin-groww-trading.vercel.app');
    var req = (window.FinGrowwApi && window.FinGrowwApi.fetch) ? window.FinGrowwApi.fetch('/api/paper/session/state', { headers: { Authorization: 'Bearer ' + LS.getItem('fg_access_token') } })
      : fetch(base + '/api/paper/session/state', { headers: { Authorization: 'Bearer ' + LS.getItem('fg_access_token') } }).then(function (r) { return r.json(); });
    req.then(function (st) {
      var used = st && ((st.active_positions || []).length || (st.closed_trades || []).length);
      if (used) { LS.setItem('fg_onboarded', '1'); checklist(); } else show();
    }).catch(show);
    function show() {
    const prefs = {}; let i = 0;
    const wrap = document.createElement('div');
    wrap.setAttribute('role', 'dialog'); wrap.setAttribute('aria-modal', 'true'); wrap.setAttribute('aria-label', 'Set up FinGroww');
    wrap.style.cssText = 'position:fixed;inset:0;z-index:2000;background:rgba(15,23,42,.55);display:flex;align-items:center;justify-content:center;padding:12px';
    function finish(skipped) {
      LS.setItem('fg_onboarded', '1'); if (!skipped) LS.setItem('fg_prefs', JSON.stringify(prefs));
      wrap.remove(); checklist();
    }
    function paint() {
      const st = STEPS[i];
      wrap.innerHTML = '<div style="background:var(--bg-card,#fff);color:var(--text-main);border-radius:22px;padding:22px;width:100%;max-width:440px;font-family:inherit;box-shadow:0 24px 60px rgba(15,23,42,.25)">' +
        '<div style="font-size:12px;color:var(--text-muted)">Step ' + (i + 1) + ' of ' + STEPS.length + '</div>' +
        '<h2 style="margin:6px 0 4px;font-size:18px">' + esc(st.q) + '</h2>' + (st.note ? '<div style="font-size:12px;color:var(--text-muted)">' + esc(st.note) + '</div>' : '') +
        '<div style="display:grid;gap:8px;margin:12px 0">' + st.opts.map((o) => '<button type="button" class="fg-btn" data-v="' + o[0] + '" style="text-align:left">' + esc(o[1]) + '</button>').join('') + '</div>' +
        '<button type="button" class="fg-btn" data-skip="1">Skip setup</button></div>';
      wrap.onclick = (e) => {
        const t = e.target.closest('button'); if (!t) return;
        if (t.dataset.skip) return finish(true);
        prefs[STEPS[i].key] = t.dataset.v; i++; if (i >= STEPS.length) finish(false); else paint();
      };
    }
    document.body.appendChild(wrap); paint();
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

/* Plain-language tooltips for trading jargon (Prompt 16). Adds a title to short labels that exactly match a term. */
(function () {
  const G = {
    'PCR': 'Put/call ratio: total put open interest divided by call open interest. Above 1 means more puts than calls are open.',
    'IV': 'Implied volatility: how much movement the option price expects. Higher IV makes options more expensive.',
    'OI': 'Open interest: number of contracts still open (not yet closed).',
    'OI Change': 'Change in open interest since the last session.',
    'LTP': 'Last traded price.',
    'ATM': 'At the money: the strike closest to the current price.',
    'ITM': 'In the money: the option already has intrinsic value.',
    'OTM': 'Out of the money: the option has no intrinsic value yet.',
    'VIX': 'India VIX: expected market volatility over the next 30 days. Higher means bigger expected swings.',
    'India VIX': 'Expected market volatility over the next 30 days. Higher means bigger expected swings.',
    'Max Pain': 'The strike where option buyers together would lose the most at expiry.',
    'Delta': 'How much the option price moves for a ₹1 move in the underlying.',
    'Theta': 'How much value the option loses each day as expiry gets closer.',
    'Vega': 'How much the option price changes for a 1-point change in IV.',
    'Gamma': 'How fast delta changes as the underlying moves.',
    'Strike': 'The price at which the option can be exercised.',
    'Lot': 'The minimum tradable quantity. Lot size is set by the exchange.',
    'Lot Size': 'The minimum tradable quantity set by the exchange.',
    'SL': 'Stop-loss: the price at which the trade exits to limit the loss.',
    'Stop-Loss': 'The price at which the trade exits to limit the loss.',
    'Stop Loss': 'The price at which the trade exits to limit the loss.',
    'R:R': 'Reward to risk: how much you may gain for each ₹1 you risk.',
    'Drawdown': 'Fall from the highest account value to a later low.',
    'Max Drawdown': 'The biggest fall from a peak to a low.',
    'Profit Factor': 'Total profit from winning trades divided by total loss from losing trades. Above 1 means profits exceed losses.',
    'Win Rate': 'Share of closed trades that ended in profit.',
    'Margin': 'Money blocked to hold a position.',
    'VWAP': 'Volume-weighted average price for the day.',
    'RVOL': 'Relative volume: today\'s volume compared with the usual volume.',
    'Expiry': 'The date the contract ends.',
    'Premium': 'The price paid to buy an option.',
  };
  function run(root) {
    (root || document).querySelectorAll('th,label,.lbl,.mini,.dk-lbl,.metric-label,dt').forEach((el) => {
      if (el.title || el.children.length > 2) return;
      const t = (el.textContent || '').replace(/[:*]/g, '').trim();
      if (G[t]) { el.title = G[t]; el.style.cursor = el.style.cursor || 'help'; }
    });
  }
  function start() { run(); let n = 0; const iv = setInterval(() => { run(); if (++n > 6) clearInterval(iv); }, 2500); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

/* Language scaffold (Prompt 16): English default, Hindi and Gujarati for shared strings. Numbers stay in Latin digits. */
(function () {
  const D = {
    en: { paper: 'Paper trading: virtual money, no real orders are placed', disc: 'Educational only. Not investment advice. FinGroww is not a SEBI-registered adviser.', discLink: 'Read the full disclaimer',
      home: 'Home', markets: 'Markets', trade: 'Trade', learn: 'Learn', account: 'Account', skip: 'Skip setup', started: 'Getting started', hide: 'Hide', lang: 'Language' },
    hi: { paper: 'पेपर ट्रेडिंग: वर्चुअल पैसा, कोई असली ऑर्डर नहीं लगता', disc: 'केवल शिक्षा के लिए। यह निवेश सलाह नहीं है। FinGroww SEBI-पंजीकृत सलाहकार नहीं है।', discLink: 'पूरा डिस्क्लेमर पढ़ें',
      home: 'होम', markets: 'बाज़ार', trade: 'ट्रेड', learn: 'सीखें', account: 'खाता', skip: 'सेटअप छोड़ें', started: 'शुरुआत करें', hide: 'छिपाएँ', lang: 'भाषा' },
    gu: { paper: 'પેપર ટ્રેડિંગ: વર્ચ્યુઅલ પૈસા, કોઈ વાસ્તવિક ઓર્ડર મુકાતો નથી', disc: 'ફક્ત શિક્ષણ માટે. આ રોકાણ સલાહ નથી. FinGroww SEBI-નોંધાયેલ સલાહકાર નથી.', discLink: 'પૂરો ડિસ્ક્લેમર વાંચો',
      home: 'હોમ', markets: 'બજાર', trade: 'ટ્રેડ', learn: 'શીખો', account: 'ખાતું', skip: 'સેટઅપ છોડો', started: 'શરૂઆત કરો', hide: 'છુપાવો', lang: 'ભાષા' },
  };
  const get = () => 'en'; // language switch is hidden for now; strings stay in the dictionary below
  window.FGUI.lang = get;
  window.FGUI.t = (k) => (D[get()] && D[get()][k]) || D.en[k] || k;
  window.FGUI.setLang = (l) => { if (!D[l]) return; try { localStorage.setItem('fg_lang', l); } catch (_) {} location.reload(); };
  function apply() {
    const t = window.FGUI.t;
    const b = document.querySelector('.fg-paper-banner'); if (b) b.textContent = t('paper');
    const d = document.querySelector('.fg-disclaimer'); if (d) d.innerHTML = t('disc') + ' <a href="disclaimer.html">' + t('discLink') + '</a>';
    const keys = ['home', 'markets', 'trade', 'learn', 'account'];
    document.querySelectorAll('.fg-mobile-dock a span').forEach((sp, i) => { if (keys[i]) sp.textContent = t(keys[i]); });
    if (false && !document.getElementById('fgLang')) {
      const sel = document.createElement('select');
      sel.id = 'fgLang'; sel.setAttribute('aria-label', t('lang'));
      sel.style.cssText = 'position:fixed;left:8px;bottom:64px;z-index:850;font-size:12px;padding:2px 4px;border-radius:8px;border:1px solid var(--border-card);background:var(--bg-surface);color:var(--text-main);opacity:.85';
      sel.innerHTML = '<option value="en">English</option><option value="hi">हिन्दी</option><option value="gu">ગુજરાતી</option>';
      sel.value = get(); sel.onchange = () => window.FGUI.setLang(sel.value);
      if (document.body && !/^(index|auth|admin)$/.test((location.pathname.split('/').pop() || '').replace('.html', ''))) document.body.appendChild(sel);
    }
  }
  function start() { apply(); setTimeout(apply, 1200); setTimeout(apply, 3000); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
