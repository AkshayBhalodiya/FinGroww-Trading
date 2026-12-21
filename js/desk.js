/* My Desk: read-only overview. Uses GET /api/paper/session/state and GET /api/market/ticker only. */
(function () {
  'use strict';
  var token = '', user = null;
  try { token = localStorage.getItem('fg_access_token') || ''; user = JSON.parse(localStorage.getItem('fg_auth_user') || 'null'); } catch (e) {}
  var $ = function (id) { return document.getElementById(id); };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function inr(n, d) { var v = Number(n) || 0; return (v < 0 ? '-' : '') + '\u20B9' + Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function sgn(n, d) { var v = Number(n) || 0; return (v > 0 ? '+' : '') + inr(v, d); }
  function cls(n) { return Number(n) > 0 ? 'up' : (Number(n) < 0 ? 'dn' : ''); }

  function api(path) {
    var A = window.FinGrowwApi, h = { Authorization: 'Bearer ' + token };
    if (A && A.fetch) return A.fetch(path, { headers: h });
    var host = location.hostname || '';
    var base = (host === '127.0.0.1' || host === 'localhost') ? (location.port === '8787' ? '' : 'http://127.0.0.1:8787') : (host.indexOf('vercel.app') >= 0 ? '' : 'https://fin-groww-trading.vercel.app');
    return fetch(base + path, { headers: h }).then(function (r) { return r.json(); });
  }

  var REASON = { TARGET: 'Target hit', TP: 'Target hit', SL: 'Stop-loss', STOP: 'Stop-loss', TIME: 'Time exit', EOD: 'End of day', MANUAL: 'Closed by you', TRAIL: 'Trailing stop' };
  function reasonText(r) {
    var u = String(r || '').toUpperCase();
    for (var k in REASON) if (u.indexOf(k) >= 0) return REASON[k];
    return r ? String(r).replace(/_/g, ' ').toLowerCase().replace(/^./, function (c) { return c.toUpperCase(); }) : 'Closed';
  }
  function source(t) { return String(t.execution_type || '').toUpperCase() === 'MANUAL' ? '<span class="tag man">Manual</span>' : '<span class="tag ai">AI</span>'; }
  function why(t) { return esc(t.strategy || 'Strategy') + (t.signal_rationale ? '<small>' + esc(String(t.signal_rationale).slice(0, 140)) + '</small>' : ''); }

  function hello() {
    var h = (new Date(Date.now() + (new Date().getTimezoneOffset() + 330) * 60000)).getHours(), g = h < 12 ? 'Good morning' : (h < 17 ? 'Good afternoon' : 'Good evening');
    var n = user ? String(user.full_name || user.trading_profile_name || user.username || '').trim().split(/\s+/)[0] : '';
    $('dkHello').textContent = g + (n ? ', ' + n : '');
  }

  function renderIdx(items) {
    var want = ['NIFTY 50', 'BANK NIFTY', 'SENSEX', 'FINNIFTY', 'MIDCPNIFTY'], by = {};
    (items || []).forEach(function (i) { by[i.symbol] = i; });
    $('dkIdx').innerHTML = want.map(function (s) {
      var i = by[s];
      if (!i) return '<div class="dk-card dk-idx"><div class="l">' + s + '</div><div class="v">\u2014</div><div class="e">No price right now</div></div>';
      var p = Number(i.pChange) || 0;
      return '<div class="dk-card dk-idx"><div class="l">' + esc(s) + '</div><div class="v">' + Number(i.lastPrice).toLocaleString('en-IN', { maximumFractionDigits: 2 }) + '</div><div class="e ' + cls(p) + '">' + (p >= 0 ? '\u25B2 ' : '\u25BC ') + Math.abs(p).toFixed(2) + '% today</div></div>';
    }).join('');
  }

  function kpi(l, v, e, c) { return '<div class="dk-card"><div class="l">' + l + '</div><div class="v ' + (c || '') + '">' + v + '</div><div class="e">' + e + '</div></div>'; }

  function renderState(s) {
    var a = s.account || {};
    $('dkKpi').innerHTML =
      kpi('Account value', inr(a.account_equity), 'Cash plus the value of open trades. Started at ' + inr(a.virtual_initial_capital || a.initial_capital) + '.') +
      kpi('Cash available', inr(a.available_balance), 'Free money you can still use. ' + inr(a.allocated_margin) + ' is locked in open trades.') +
      kpi('Total profit / loss', sgn(a.total_pnl), 'Since you started: ' + (a.overall_return_pct >= 0 ? '+' : '') + (a.overall_return_pct || 0) + '% after ' + inr(a.total_charges) + ' estimated charges.', cls(a.total_pnl)) +
      kpi('Today', sgn(a.todays_pnl), 'Profit or loss made since today\'s open, including open trades.', cls(a.todays_pnl));

    // risk limit
    var cb = s.circuit_breaker || {}, maxPct = Number(cb.max_daily_drawdown_pct) || 0, cap = Number(a.virtual_initial_capital || a.initial_capital) || 0;
    var loss = Math.max(0, -(Number(a.todays_pnl) || 0)), limit = cap * maxPct / 100, used = limit > 0 ? Math.min(100, loss / limit * 100) : 0;
    var tone = cb.is_triggered || used >= 100 ? 'bad' : (used >= 60 ? 'warn' : '');
    $('dkRisk').innerHTML =
      '<div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap"><strong>' + (cb.is_triggered ? 'Safety stop is ON: new entries are paused' : 'Safety stop is OFF: trading is allowed') + '</strong><span class="e">' + inr(loss) + ' lost today of ' + (limit ? inr(limit) : 'no limit') + ' allowed</span></div>' +
      '<div class="dk-bar" role="img" aria-label="' + Math.round(used) + ' percent of the daily loss limit used"><i class="' + tone + '" style="width:' + used.toFixed(0) + '%"></i></div>' +
      '<div class="e">' + (maxPct ? 'If your loss today reaches ' + maxPct + '% of your starting capital, the engine stops opening new trades for the day. ' : '') + (cb.is_triggered && cb.reason ? 'Reason: ' + esc(cb.reason) + '. ' : '') + 'This protects a practice account the same way a real one should be protected.</div>';

    // open trades
    var pos = s.active_positions || [];
    if (!pos.length) {
      $('dkOpen').innerHTML = '<div class="dk-empty"><b>No open trades</b>The engine opens trades only when a setup passes every check and the market is open. You can also place a practice order yourself.<br><a href="fingroww_trading_intelligence_NSE.html">Place a practice order \u2192</a> &nbsp; <a href="ai-auto-paper-trading.html">Start AI paper trading \u2192</a></div>';
    } else {
      $('dkOpen').innerHTML = '<table class="dk-tbl"><thead><tr><th>Symbol</th><th>Source</th><th>Why</th><th class="n">Qty</th><th class="n">Entry</th><th class="n">Now</th><th class="n">P&amp;L</th></tr></thead><tbody>' + pos.map(function (p) {
        var q = Number(p.quantity) || 0, e = Number(p.entry_price) || 0, c = Number(p.current_price) || e;
        var pnl = p.unrealized_pnl != null ? p.unrealized_pnl : ((String(p.side).toUpperCase() === 'SELL' ? e - c : c - e) * q);
        return '<tr><td><b>' + esc(p.name || p.symbol) + '</b><small>' + esc(p.side || '') + ' \u00B7 SL ' + inr(p.stop_loss, 2) + ' \u00B7 Target ' + inr(p.target_price, 2) + '</small></td><td>' + source(p) + '</td><td>' + why(p) + '</td><td class="n">' + q + '</td><td class="n">' + inr(e, 2) + '</td><td class="n">' + inr(c, 2) + '</td><td class="n ' + cls(pnl) + '"><b>' + sgn(pnl, 2) + '</b></td></tr>';
      }).join('') + '</tbody></table>';
    }

    // recent
    var cl = (s.closed_trades || []).slice(0, 8);
    if (!cl.length) {
      $('dkRecent').innerHTML = '<div class="dk-empty"><b>No closed trades yet</b>When a trade ends it appears here with the reason it ended.<br><a href="ai-auto-paper-trading.html">Start AI paper trading \u2192</a> &nbsp; <a href="journal.html">Open your journal \u2192</a></div>';
    } else {
      $('dkRecent').innerHTML = '<table class="dk-tbl"><thead><tr><th>Symbol</th><th>Source</th><th>How it ended</th><th class="n">Qty</th><th class="n">Exit</th><th class="n">Net P&amp;L</th></tr></thead><tbody>' + cl.map(function (t) {
        return '<tr><td><b>' + esc(t.name || t.symbol) + '</b><small>' + esc(String(t.exit_time || '').slice(0, 16)) + '</small></td><td>' + source(t) + '</td><td>' + esc(reasonText(t.exit_reason)) + '<small>' + esc(t.strategy || '') + '</small></td><td class="n">' + (Number(t.quantity) || 0) + '</td><td class="n">' + inr(t.exit_price, 2) + '</td><td class="n ' + cls(t.net_pnl) + '"><b>' + sgn(t.net_pnl, 2) + '</b></td></tr>';
      }).join('') + '</tbody></table>';
    }

    // feed
    // Group identical consecutive lines ("Config updated x4") so repeats do not flood the feed
    var grouped = [];
    (s.logs || []).forEach(function (l) {
      var key = String(l.type || '') + '|' + String(l.message || '');
      var last = grouped[grouped.length - 1];
      if (last && last.key === key) last.n++; else grouped.push({ key: key, l: l, n: 1 });
    });
    var logs = grouped.slice(0, 12);
    $('dkFeed').innerHTML = logs.length ? logs.map(function (g) {
      var l = g.l, tm = String(l.timestamp || '').slice(11, 16);
      return '<li><time>' + esc(tm) + '</time><span><span class="k">' + esc(String(l.type || '').replace(/_/g, ' ')) + '</span>' + esc(l.message || '') + (g.n > 1 ? ' <small>(repeated ' + g.n + ' times)</small>' : '') + '</span></li>';
    }).join('') : '<li><span>No activity yet. When you start AI paper trading, every scan, entry, exit and skipped setup is listed here with the reason.</span></li>';
  }

  var market = null, lastState = null;
  var STATUS = { RUNNING: 'AI engine is running', PAUSED: 'AI engine is paused', IDLE: 'AI engine is off', STOPPED_NEW_TRADES: 'New entries stopped' };

  function renderNext() {
    var s = lastState; if (!s) return;
    var a = s.account || {}, pos = s.active_positions || [], cl = s.closed_trades || [];
    var all = pos.concat(cl), usedManual = all.some(function (t) { return String(t.execution_type).toUpperCase() === 'MANUAL'; });
    var usedAi = all.some(function (t) { return String(t.execution_type).toUpperCase() !== 'MANUAL'; });
    var open = market && market.is_trading_hours, st = String(s.status || 'IDLE').toUpperCase(); if (!STATUS[st]) st = 'IDLE';
    var cb = (s.circuit_breaker || {}).is_triggered;
    var act;
    if (cb) act = { l: 'Needs attention', h: 'Your daily safety stop is on', p: 'Losses reached today\'s limit, so new entries are paused until tomorrow. Use the time to review what happened.', b: 'Review in Journal', u: 'journal.html' };
    else if (pos.length) act = { l: 'Next step', h: 'You have ' + pos.length + ' open trade' + (pos.length > 1 ? 's' : ''), p: 'Check the stop-loss and target of each one. Open the terminal to adjust or close them.', b: 'Open live arena', u: 'fingroww_trading_intelligence_NSE.html' };
    else if (!all.length && open) act = { l: 'Start here', h: 'Place your first practice order', p: 'The market is open. Pick a stock, set a stop-loss and a target, and see how a trade works with virtual money.', b: 'Open live arena', u: 'fingroww_trading_intelligence_NSE.html' };
    else if (!all.length) act = { l: 'Start here', h: 'The market is closed. Plan your first trade', p: 'Explore the option chain and the stock radar now. Orders fill again when the market opens at 9:15 am IST.', b: 'Explore Stock Radar', u: 'trades.html' };
    else if (st !== 'RUNNING' && open) act = { l: 'Next step', h: 'Let the AI practise for you', p: 'The AI engine is off. Start it to scan setups and place practice trades within your risk limits.', b: 'Start AI paper trading', u: 'ai-auto-paper-trading.html' };
    else if (cl.length) act = { l: 'Next step', h: 'Learn from your last trades', p: 'Write what you expected and what happened. The AI coach finds habits that repeat.', b: 'Open Journal', u: 'journal.html' };
    else act = { l: 'Next step', h: 'Check the market', p: 'See which strikes hold open interest today.', b: 'Open Options Chain', u: 'options.html' };

    var steps = [
      { t: 'Create your account and sign in', d: true, u: 'auth.html' },
      { t: 'Place a practice order yourself', d: usedManual, u: 'fingroww_trading_intelligence_NSE.html' },
      { t: 'Start AI paper trading and see its first trade', d: usedAi, u: 'ai-auto-paper-trading.html' },
      { t: 'Close a trade and read why it ended', d: cl.length > 0, u: 'journal.html' }
    ];
    var done = steps.filter(function (x) { return x.d; }).length, welcome = /welcome=1/.test(location.search);
    $('dkNext').innerHTML = '<div class="dk-next"><div class="dk-act"><div class="l">' + act.l + '</div><h2>' + esc(act.h) + '</h2><p>' + esc(act.p) + '</p><a class="dk-btn" href="' + act.u + '">' + esc(act.b) + '</a>' +
      '<div class="dk-engine"><i class="fa-solid fa-microchip" aria-hidden="true"></i> <b>' + esc(STATUS[st] || st) + '</b> \u00B7 market ' + (market ? (open ? 'open' : 'closed') : '\u2026') + '</div>' + (st === 'RUNNING' && s.last_skip_reason ? '<div class="dk-engine" style="margin-top:6px">No new trade right now: ' + esc(String(s.last_skip_reason).slice(0, 140)) + '</div>' : '') + '</div>' +
      (done < steps.length ? '<div class="dk-card"><div class="l">' + (welcome ? 'Welcome to FinGroww' : 'Getting started') + ' \u00B7 ' + done + ' of ' + steps.length + ' done</div><ul class="dk-check">' + steps.map(function (x) {
        return '<li class="' + (x.d ? 'done' : '') + '"><i class="fa-solid ' + (x.d ? 'fa-circle-check' : 'fa-circle') + '" aria-hidden="true"></i><span><a href="' + x.u + '">' + esc(x.t) + '</a></span></li>';
      }).join('') + '</ul></div>' : '<div class="dk-card"><div class="l">All set</div><div class="v">' + steps.length + '/' + steps.length + '</div><div class="e">You have tried every part of the practice flow. Keep reviewing your trades in the Journal.</div></div>') + '</div>';
  }

  function load() {
    api('/api/paper/session/state').then(function (s) { if (s && s.account) { lastState = s; renderState(s); renderNext(); } else throw 0; })
      .catch(function () { $('dkKpi').innerHTML = '<div class="dk-card" style="grid-column:1/-1"><div class="e">Could not load your account. Check your connection; this page retries every 10 seconds.</div></div>'; });
    api('/api/market/ticker').then(function (r) { renderIdx((r && (r.data || r.rows)) || []); }).catch(function () { renderIdx([]); });
  }

  function loadMarket() { api('/api/market-status').then(function (m) { if (m && typeof m === 'object') { market = m; renderNext(); } }).catch(function () {}); }
  hello(); load(); loadMarket();
  setInterval(function () { if (!document.hidden) { load(); loadMarket(); } }, 10000);
})();
