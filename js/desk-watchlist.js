/* Desk watchlist: add symbols, drag to reorder, live price with source and time. Saved on this device. */
(function () {
  var LS = window.localStorage, KEY = 'fg_watchlist';
  var token = LS.getItem('fg_access_token'); if (!token) return;
  var host = location.hostname || '';
  var base = (host === '127.0.0.1' || host === 'localhost') ? (location.port === '8787' ? '' : 'http://127.0.0.1:8787') : (host.indexOf('vercel.app') >= 0 ? '' : 'https://fin-groww-trading.vercel.app');
  function api(path) {
    var A = window.FinGrowwApi, h = { Authorization: 'Bearer ' + token };
    if (A && A.fetch) return A.fetch(path, { headers: h });
    return fetch(base + path, { headers: h }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function load() { try { var v = JSON.parse(LS.getItem(KEY) || 'null'); if (Array.isArray(v)) return v; } catch (e) {} return ['NIFTY 50', 'RELIANCE', 'HDFCBANK']; }
  function save(l) { LS.setItem(KEY, JSON.stringify(l.slice(0, 20))); }
  var list = load(), quotes = {}, dragFrom = -1;

  var sec = document.createElement('section');
  sec.className = 'dk-sec'; sec.setAttribute('aria-labelledby', 'dkWlH');
  sec.innerHTML = '<h2 id="dkWlH">Watchlist</h2><p class="dk-why">Symbols you follow. Drag a row to reorder. Each price shows its source and time; if no live price is available it says so instead of guessing.</p>' +
    '<form id="dkWlForm" style="display:flex;gap:8px;margin:8px 0"><input id="dkWlIn" aria-label="Add symbol" placeholder="Add symbol, e.g. TCS" maxlength="30" style="flex:1;padding:10px 16px;border-radius:999px;border:1px solid var(--border-subtle);background:var(--bg-surface);color:var(--text-main);font-size:16px"><button class="fg-btn primary" type="submit">Add</button></form>' +
    '<div class="dk-tblw"><table class="dk-tbl"><thead><tr><th>Symbol</th><th class="n">Price</th><th class="n">Change</th><th></th></tr></thead><tbody id="dkWlBody"></tbody></table></div>';
  var anchor = document.getElementById('dkKpiH');
  var host2 = anchor && anchor.closest('section');
  if (host2 && host2.parentNode) host2.parentNode.insertBefore(sec, host2); else document.body.appendChild(sec);

  function paint() {
    var body = document.getElementById('dkWlBody');
    if (!list.length) { body.innerHTML = '<tr><td colspan="4" style="padding:16px">Your watchlist is empty. Add a symbol above.</td></tr>'; return; }
    body.innerHTML = list.map(function (sym, i) {
      var q = quotes[sym], price = '<span class="fg-skel" style="width:70px;display:inline-block"></span>', chg = '';
      if (q === null) { price = '<span title="No live price right now">No live price</span>'; }
      else if (q) {
        var p = Number(q.lastPrice), c = Number(q.change != null ? q.change : q.pChange), pc = Number(q.pChange != null ? q.pChange : q.changePercent);
        price = (window.FGUI ? FGUI.inr(p) : p) + '<small>' + esc(q.source || 'live') + ' · ' + (window.FGUI ? FGUI.istTime() : '') + ' IST</small>';
        if (!isNaN(pc)) chg = '<span class="' + (pc > 0 ? 'up' : pc < 0 ? 'dn' : '') + '"><b>' + (pc > 0 ? '\u25B2 +' : pc < 0 ? '\u25BC \u2212' : '') + Math.abs(pc).toFixed(2) + '%</b>' + (isNaN(c) ? '' : '<small>' + (c > 0 ? '+' : c < 0 ? '\u2212' : '') + FGUI.inr(Math.abs(c)) + '</small>') + '</span>';
      }
      return '<tr draggable="true" data-i="' + i + '"><td><b>' + esc(sym) + '</b></td><td class="n">' + price + '</td><td class="n">' + chg + '</td><td class="n"><button class="fg-btn" data-rm="' + i + '" aria-label="Remove ' + esc(sym) + '">&times;</button></td></tr>';
    }).join('');
  }
  function refresh() {
    list.forEach(function (sym) {
      api('/api/quote?symbol=' + encodeURIComponent(sym)).then(function (q) { quotes[sym] = (q && q.lastPrice != null && !q.error) ? q : null; paint(); }).catch(function () { quotes[sym] = null; paint(); });
    });
  }
  sec.addEventListener('submit', function (e) {
    e.preventDefault();
    var inp = document.getElementById('dkWlIn'), v = inp.value.trim().toUpperCase();
    if (v && list.indexOf(v) < 0) { list.push(v); save(list); paint(); refresh(); }
    inp.value = '';
  });
  sec.addEventListener('click', function (e) {
    var b = e.target.closest('[data-rm]'); if (!b) return;
    list.splice(Number(b.getAttribute('data-rm')), 1); save(list); paint();
  });
  sec.addEventListener('dragstart', function (e) { var tr = e.target.closest('tr[data-i]'); if (tr) { dragFrom = Number(tr.dataset.i); e.dataTransfer.effectAllowed = 'move'; } });
  sec.addEventListener('dragover', function (e) { if (dragFrom >= 0) e.preventDefault(); });
  sec.addEventListener('drop', function (e) {
    var tr = e.target.closest('tr[data-i]'); if (!tr || dragFrom < 0) return;
    e.preventDefault(); var to = Number(tr.dataset.i), it = list.splice(dragFrom, 1)[0]; list.splice(to, 0, it); dragFrom = -1; save(list); paint();
  });
  paint(); refresh(); setInterval(function () { if (!document.hidden) refresh(); }, 30000);
})();
