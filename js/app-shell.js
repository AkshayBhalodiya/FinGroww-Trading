/* FinGroww app shell — shown ONLY after login, on every signed-in page.
 * 1) Status strip under the header: breadcrumb + Mode / Market / Prices / Portfolio chips.
 * 2) "About this page" panel: what the page is, how to use it, what happens behind it.
 * Every chip is a button that explains itself, so users always know what is going on.
 * Read-only: calls GET /api/market-status and GET /api/paper/session/state only. */
(function () {
  'use strict';
  if (window.__fgShell) return;
  window.__fgShell = true;

  var TOKEN_KEY = 'fg_access_token', USER_KEY = 'fg_auth_user';
  var token = '', user = null;
  try { token = localStorage.getItem(TOKEN_KEY) || ''; user = JSON.parse(localStorage.getItem(USER_KEY) || 'null'); } catch (e) {}
  if (!token || !user) return; // signed-out visitors never see the shell

  var slug = ((location.pathname || '').split('/').pop() || 'index').toLowerCase().replace(/\.html$/, '');
  if (slug === 'auth' || slug === 'admin' || slug === 'index' || slug === '' ) return;

  /* ---- What each page is, how to use it, what happens behind it ---- */
  var PAGES = {
    desk: { n: 'My Desk', i: 'fa-table-columns',
      what: 'Your home base after login: balance, today\'s profit or loss, open trades, recent orders and what the AI did.',
      how: ['Check the 4 numbers at the top first.', 'Open trades show live profit or loss with the reason they were taken.', 'Use "Next step" buttons when a section is empty.'],
      behind: 'Reads your own virtual account every 10 seconds. Nothing here places an order.' },
    dashboard: { n: 'Trader Workspace', i: 'fa-gauge-high',
      what: 'Your account area: positions, watchlists, saved signals, alerts, preferences, Academy and billing.',
      how: ['Use the left menu to switch sections.', 'Preferences control your default risk and style.', 'Billing shows your plan and what it unlocks.'],
      behind: 'Account data is stored on the FinGroww server, linked to your login only.' },
    'fingroww_trading_intelligence_nse': { n: 'Live Trading Arena', i: 'fa-chart-line',
      what: 'The main terminal: live NSE charts, indicators and a paper order ticket.',
      how: ['Search a symbol and pick a timeframe.', 'Read the signal and its reasons.', 'Place a practice order with a stop-loss and target.'],
      behind: 'Prices come from NSE and Yahoo Finance feeds. Orders go to your virtual account, never to a broker.' },
    'ai-auto-paper-trading': { n: 'AI Paper Trading', i: 'fa-robot',
      what: 'An AI engine that scans setups and places practice trades with your virtual \u20B91,00,000.',
      how: ['Choose style and risk, then press Start.', 'Watch scans, entries and exits in the log.', 'Use the daily loss limit to pause trading automatically.'],
      behind: 'Auto entries cover cash equities only and only while the market is open. When a safety limit is hit, new entries stop.' },
    'ai-agents': { n: 'AI Agents', i: 'fa-microchip',
      what: 'A team of AI agents that each check one angle (trend, risk, news, execution) before a signal is allowed.',
      how: ['Open an agent to see its reasoning.', 'In Approve mode you confirm each signal yourself.', 'Check the audit trail to see why a signal passed or failed.'],
      behind: 'The risk agent can veto any trade. All decisions are logged in the audit trail.' },
    'today-options': { n: "Today's Options Radar", i: 'fa-bolt',
      what: 'Option ideas for today built from 15-minute candles, with entry, stop-loss and targets.',
      how: ['Open a card to see the reasons.', 'Compare the risk-reward before practising it.', 'Treat each as a study example, not advice.'],
      behind: 'Calculated from live candles. Sample ideas are educational and carry no guarantee.' },
    options: { n: 'Options Chain', i: 'fa-layer-group',
      what: 'Calls and puts by strike with open interest, volume, IV and Greeks.',
      how: ['Pick an index or stock and an expiry.', 'High open interest strikes act as support or resistance.', 'Use Greeks to see how price and time change an option.'],
      behind: 'Chain data is fetched from NSE and refreshed on demand.' },
    trades: { n: 'Stock Radar', i: 'fa-crosshairs',
      what: 'A scanner that ranks stocks by trend, momentum and volume.',
      how: ['Pick a universe and press Scan.', 'Open a row to see its levels.', 'Send a setup to the paper terminal to practise it.'],
      behind: 'Scans run on the server. Results are cached for a short time to stay fast.' },
    journal: { n: 'Journal & AI Coach', i: 'fa-book-open',
      what: 'Your trade diary. The coach finds habits such as late exits or oversized trades.',
      how: ['Add a note after each trade.', 'Read the coach summary weekly.', 'Fix one habit at a time.'],
      behind: 'Notes are private to your account.' },
    accuracy: { n: 'Signal Accuracy', i: 'fa-bullseye',
      what: 'How past signals actually performed: wins, losses and averages.',
      how: ['Check the sample size before trusting any number.', 'Compare by setup and by timeframe.'],
      behind: 'Past results do not predict future results.' },
    backtest: { n: 'Backtest', i: 'fa-clock-rotate-left',
      what: 'Replays a strategy on past data to see how it would have behaved.',
      how: ['Pick symbol, period and rules.', 'Look at drawdown, not only profit.'],
      behind: 'Uses historical candles. Costs and slippage are estimates.' }
  };
  var meta = PAGES[slug] || { n: (document.title || 'This page').split('|')[0].replace(/FinGroww/i, '').replace(/[\u2014\-:]+\s*$/, '').trim() || 'This page', i: 'fa-circle-info',
    what: 'A FinGroww tool. Use the menu to move between tools.', how: ['Read the labels on each card.', 'Everything here uses practice money.'], behind: 'No real orders are placed from this site.' };

  var chips = {
    mode: { label: 'Practice mode', val: 'PAPER', tone: 'ok', ico: 'fa-flask',
      title: 'Practice mode', body: 'Every order here uses virtual \u20B91,00,000. No real money moves and no broker is connected.' },
    market: { label: 'Market', val: 'Checking\u2026', tone: 'mute', ico: 'fa-clock', title: 'Market status', body: 'Whether the NSE cash market is open (9:15 am to 3:30 pm IST, Monday to Friday, except holidays).' },
    prices: { label: 'Prices', val: 'Checking\u2026', tone: 'mute', ico: 'fa-signal', title: 'Price feed', body: 'Live prices appear while the market is open. After the close you see the last traded price.' },
    port: { label: 'Portfolio', val: '\u2014', tone: 'mute', ico: 'fa-wallet', title: 'Your virtual portfolio', body: 'This is your own practice account. It starts at \u20B91,00,000 and is separate from every other user.' }
  };

  function el(t, c, h) { var e = document.createElement(t); if (c) e.className = c; if (h != null) e.innerHTML = h; return e; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function inr(n) { var v = Number(n) || 0; return '\u20B9' + v.toLocaleString('en-IN', { maximumFractionDigits: 0 }); }

  function mount() {
    var hdr = document.querySelector('header.site-header');
    if (!hdr || document.getElementById('fgShell')) return;
    var bar = el('div', 'fgs'); bar.id = 'fgShell'; bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', 'Account status');
    var inner = el('div', 'fgs-in');
    var crumb = el('nav', 'fgs-crumb'); crumb.setAttribute('aria-label', 'Breadcrumb');
    crumb.innerHTML = (slug === 'desk' ? '' : '<a href="desk.html">My Desk</a><i class="fa-solid fa-chevron-right" aria-hidden="true"></i>') + '<span aria-current="page"><i class="fa-solid ' + meta.i + '" aria-hidden="true"></i> ' + esc(meta.n) + '</span>';
    var row = el('div', 'fgs-chips');
    Object.keys(chips).forEach(function (k) {
      var c = chips[k], b = el('button', 'fgs-chip tone-' + c.tone);
      b.type = 'button'; b.dataset.k = k; b.setAttribute('aria-haspopup', 'dialog');
      b.innerHTML = '<i class="fa-solid ' + c.ico + '" aria-hidden="true"></i><span class="fgs-l">' + c.label + '</span><b class="fgs-v">' + esc(c.val) + '</b>';
      b.addEventListener('click', function () { openPanel('chip', k); });
      row.appendChild(b);
    });
    var help = el('button', 'fgs-help', '<i class="fa-solid fa-circle-question" aria-hidden="true"></i> About this page');
    help.type = 'button'; help.addEventListener('click', function () { openPanel('page'); });
    inner.appendChild(crumb); inner.appendChild(row); inner.appendChild(help);
    bar.appendChild(inner);
    hdr.insertAdjacentElement('afterend', bar);
    document.documentElement.style.setProperty('--fgs-h', '44px');
  }

  function paintChips() {
    Object.keys(chips).forEach(function (k) {
      var b = document.querySelector('.fgs-chip[data-k="' + k + '"]'); if (!b) return;
      b.className = 'fgs-chip tone-' + chips[k].tone;
      b.querySelector('.fgs-v').textContent = chips[k].val;
    });
  }

  /* ---- slide-over panel ---- */
  var lastFocus = null;
  function openPanel(kind, key) {
    closePanel();
    lastFocus = document.activeElement;
    var title, html;
    if (kind === 'chip') {
      var c = chips[key]; title = c.title;
      html = '<p class="fgs-big">' + esc(c.val) + '</p><p>' + esc(c.body) + '</p>' + (c.extra || '');
    } else {
      title = meta.n;
      html = '<h3>What this page is</h3><p>' + esc(meta.what) + '</p><h3>How to use it</h3><ol>' +
        meta.how.map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ol><h3>What happens behind the screen</h3><p>' + esc(meta.behind) + '</p>' +
        '<p class="fgs-note">FinGroww is for education and practice. Nothing here is investment advice.</p>';
    }
    var ov = el('div', 'fgs-ov'); ov.id = 'fgsOv';
    var p = el('aside', 'fgs-panel'); p.setAttribute('role', 'dialog'); p.setAttribute('aria-modal', 'true'); p.setAttribute('aria-label', title);
    p.innerHTML = '<div class="fgs-ph"><strong>' + esc(title) + '</strong><button type="button" class="fgs-x" aria-label="Close"><i class="fa-solid fa-xmark"></i></button></div><div class="fgs-pb">' + html + '</div>';
    ov.appendChild(p); document.body.appendChild(ov);
    ov.addEventListener('click', function (e) { if (e.target === ov) closePanel(); });
    p.querySelector('.fgs-x').addEventListener('click', closePanel);
    document.addEventListener('keydown', onKey);
    requestAnimationFrame(function () { ov.classList.add('on'); p.querySelector('.fgs-x').focus(); });
  }
  function onKey(e) { if (e.key === 'Escape') closePanel(); }
  function closePanel() {
    var ov = document.getElementById('fgsOv'); if (!ov) return;
    ov.remove(); document.removeEventListener('keydown', onKey);
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  window.fgShellOpenAbout = function () { openPanel('page'); };

  /* ---- data (read-only) ---- */
  function api(path) {
    var A = window.FinGrowwApi;
    var opts = { headers: { Authorization: 'Bearer ' + token }, retry: true };
    if (A && A.fetch) return A.fetch(path, opts);
    var h = location.hostname || '';
    var base = (h === '127.0.0.1' || h === 'localhost') ? (location.port === '8787' ? '' : 'http://127.0.0.1:8787') : (h.indexOf('vercel.app') >= 0 ? '' : 'https://fin-groww-trading.vercel.app');
    return fetch(base + path, { headers: opts.headers }).then(function (r) { return r.json(); });
  }

  function refresh() {
    api('/api/market-status').then(function (m) {
      if (!m || typeof m !== 'object') return;
      var open = !!m.is_trading_hours;
      chips.market.val = open ? 'Open' : 'Closed'; chips.market.tone = open ? 'ok' : 'warn';
      chips.market.body = 'The NSE cash market is ' + (open ? 'open now' : 'closed right now') + '. It trades 9:15 am to 3:30 pm IST, Monday to Friday, except holidays. Time: ' + (m.time_str || '') + '.' + (m.market_status_reason ? ' Reason: ' + m.market_status_reason + '.' : '');
      chips.prices.val = open ? 'Live' : 'Paused'; chips.prices.tone = open ? 'ok' : 'mute';
      chips.prices.body = open ? 'Prices are streaming from NSE while the market is open. Orders you place fill at the latest price plus a small slippage.' : 'The market is closed, so prices are paused at the last traded price. Auto entries wait for the next session. You can still read charts and plan.';
      paintChips();
    }).catch(function () {
      chips.market.val = 'Unknown'; chips.prices.val = 'Unknown'; paintChips();
    });
    api('/api/paper/session/state').then(function (s) {
      if (!s || !s.account) return;
      var a = s.account, real = s.trading_mode === 'REAL';
      chips.mode.val = real ? 'LIVE' : 'PAPER'; chips.mode.tone = real ? 'warn' : 'ok';
      chips.mode.label = real ? 'Live broker' : 'Practice mode';
      chips.mode.body = real ? 'A broker account is connected and orders may use real money. Check every order carefully.' : 'Every order here uses virtual money. No real money moves and no broker is connected.';
      chips.port.val = (s.user_name ? String(s.user_name).split(' ')[0] + ' \u00B7 ' : '') + inr(a.account_equity);
      chips.port.tone = 'mute';
      chips.port.body = 'Account value ' + inr(a.account_equity) + ' (started with ' + inr(a.virtual_initial_capital || a.initial_capital) + '). Today\'s profit or loss: ' + inr(a.todays_pnl) + '. Open trades: ' + (s.active_positions_count || 0) + '.';
      paintChips();
    }).catch(function () {});
  }

  function init() {
    mount(); refresh();
    setInterval(function () { if (!document.hidden) refresh(); }, 30000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
