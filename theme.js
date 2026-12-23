// FinGroww Global Theme, Auth Gate & Interactive Controller
(function() {
  const THEME_KEY = 'fingroww_theme';
  const ACCESS_TOKEN_KEY = 'fg_access_token';
  const REFRESH_TOKEN_KEY = 'fg_refresh_token';

  // Shared modern UI layer: always the last stylesheet so it wins over page styles.
  (function loadModernLayer() {
    try {
      let link = document.getElementById('fgModernCss');
      if (!link) {
        link = document.createElement('link');
        link.id = 'fgModernCss';
        link.rel = 'stylesheet';
        link.href = '/css/modern.css?v=17';
        document.head.appendChild(link);
      }
      document.addEventListener('DOMContentLoaded', () => document.head.appendChild(link));
    } catch (_) {}
  })();


  // App shell (signed-in only): status strip, "About this page" help, and a My Desk link.
  (function loadAppShell() {
    try {
      const tok = localStorage.getItem('fg_access_token');
      const usr = localStorage.getItem('fg_auth_user');
      if (!tok || !usr) return;
      const lk = document.createElement('link');
      lk.rel = 'stylesheet';
      lk.href = '/css/app-shell.css?v=1';
      document.head.appendChild(lk);
      const sc = document.createElement('script');
      sc.src = '/js/app-shell.js?v=3';
      sc.defer = true;
      document.head.appendChild(sc);
      document.addEventListener('DOMContentLoaded', () => {
        const ul = document.querySelector('header.site-header .nav-links');
        if (ul && !ul.querySelector('a[href="desk.html"]')) {
          const li = document.createElement('li');
          li.innerHTML = '<a href="desk.html"' + (/\/desk(\.html)?$/i.test(location.pathname) ? ' class="active"' : '') + ' title="Your balance, open trades and AI activity"><i class="fa-solid fa-table-columns" style="font-size:11px;"></i> My Desk</a>';
          ul.insertBefore(li, ul.children[1] || null);
        }
        const dr = document.querySelector('#mobileDrawer .mobile-nav-list');
        if (dr && !dr.querySelector('a[href="desk.html"]')) {
          const a = document.createElement('a');
          a.href = 'desk.html';
          a.innerHTML = '<i class="fa-solid fa-table-columns"></i> My Desk';
          dr.insertBefore(a, dr.children[1] || null);
        }
      });
    } catch (_) {}
  })();

  // Pages accessible without signing in (include both .html and Vercel cleanUrls slugs)
  const PUBLIC_PAGES = new Set([
    '',
    'index',
    'index.html',
    'auth',
    'auth.html',
    'login',
    'register',
    'account',
    'about',
    'about.html',
    'contact',
    'contact.html',
    'disclaimer',
    'disclaimer.html',
    'terms',
    'terms.html',
    'privacy',
    'privacy.html',
    'pricing',
    'pricing.html',
  ]);

  function getCurrentRouteSlug() {
    const path = (window.location.pathname || '').replace(/\/+$/, '');
    const seg = path.split('/').pop() || '';
    return seg.toLowerCase().replace(/\.html$/, '');
  }

  function isProtectedPage() {
    return !PUBLIC_PAGES.has(getCurrentRouteSlug());
  }

  function redirectToLogin() {
    if (!isProtectedPage()) return;
    const nextUrl = window.location.pathname + window.location.search + window.location.hash;
    window.location.replace('/auth.html?next=' + encodeURIComponent(nextUrl || '/'));
  }

  // Enforce strict login gate immediately on protected application pages
  if (isProtectedPage()) {
    try {
      const tok = localStorage.getItem(ACCESS_TOKEN_KEY);
      if (!tok || !tok.trim()) {
        redirectToLogin();
        return;
      }
    } catch (_) {
      redirectToLogin();
      return;
    }
  }

  // Global fetch() JWT Bearer injector + single-flight auto-refresh + 401 redirect guard
  if (typeof window.fetch === 'function' && !window.__fgFetchPatched) {
    const nativeFetch = window.fetch.bind(window);
    window.__fgFetchPatched = true;
    let refreshInFlight = null;

    async function refreshSessionTokenSingleFlight(failedWithToken, requestUrl) {
      // If another tab or request already updated the access token, reuse it immediately
      const latestTok = localStorage.getItem(ACCESS_TOKEN_KEY);
      if (latestTok && failedWithToken && latestTok !== failedWithToken) {
        return { ok: true, access_token: latestTok, authRejected: false };
      }
      if (refreshInFlight) return refreshInFlight;

      const withTabLock = (fn) => (navigator.locks && navigator.locks.request) ? navigator.locks.request('fg_token_refresh', fn) : fn();
      refreshInFlight = withTabLock(async () => {
        try {
          // Another tab may have refreshed while we waited for the lock: reuse its token instead of reusing an old refresh token
          const nowTok = localStorage.getItem(ACCESS_TOKEN_KEY);
          if (nowTok && failedWithToken && nowTok !== failedWithToken) {
            return { ok: true, access_token: nowTok, authRejected: false };
          }
          const rt = localStorage.getItem(REFRESH_TOKEN_KEY);
          if (!rt) return { ok: false, authRejected: true };

          // Resolve the refresh endpoint against the actual API host (critical when frontend
          // on fingroww.tech calls api.fingroww.tech cross-origin).
          const refreshUrls = [];
          try {
            if (requestUrl && /^https?:\/\//i.test(requestUrl)) {
              refreshUrls.push(new URL(requestUrl).origin + '/api/v2/auth/refresh');
            }
          } catch (_) {}
          try {
            const warmHost = sessionStorage.getItem('fingroww_active_api_host');
            if (warmHost && /^https?:\/\//i.test(warmHost)) {
              const u = warmHost.replace(/\/+$/, '') + '/api/v2/auth/refresh';
              if (!refreshUrls.includes(u)) refreshUrls.push(u);
            }
          } catch (_) {}
          if (!refreshUrls.includes('/api/v2/auth/refresh')) {
            refreshUrls.push('/api/v2/auth/refresh');
          }

          let sawAuthRejected = false;
          for (const refreshUrl of refreshUrls) {
            try {
              const refRes = await nativeFetch(refreshUrl, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ refresh_token: rt }),
              });
              if (refRes.ok) {
                const ct = (refRes.headers.get('content-type') || '').toLowerCase();
                if (!ct.includes('application/json')) continue;
                const refJson = await refRes.json();
                if (refJson && refJson.access_token) {
                  localStorage.setItem(ACCESS_TOKEN_KEY, refJson.access_token);
                  if (refJson.refresh_token) localStorage.setItem(REFRESH_TOKEN_KEY, refJson.refresh_token);
                  if (refJson.user) localStorage.setItem('fg_auth_user', JSON.stringify(refJson.user));
                  return { ok: true, access_token: refJson.access_token, authRejected: false };
                }
              }
              if (refRes.status === 401 || refRes.status === 403) {
                sawAuthRejected = true;
                break;
              }
            } catch (_) {
              // Try next candidate refresh URL
            }
          }
          return { ok: false, authRejected: sawAuthRejected };
        } finally {
          refreshInFlight = null;
        }
      });
      return refreshInFlight;
    }

    window.fetch = async function(input, init) {
      const urlStr = typeof input === 'string' ? input : (input && input.url ? input.url : '');
      const isApiCall = urlStr.includes('/api/');
      const isAuthEndpoint = urlStr.includes('/api/v2/auth/login') || urlStr.includes('/api/v2/auth/register') || urlStr.includes('/api/v2/auth/refresh') || urlStr.includes('/api/auth/login') || urlStr.includes('/api/auth/register');

      if (window.__fgAuthDead && isApiCall && !isAuthEndpoint) {
        return new Response(JSON.stringify({ ok: false, error: 'Session expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      const nextInit = init ? { ...init } : {};
      let usedToken = null;
      if (isApiCall && !isAuthEndpoint) {
        usedToken = localStorage.getItem(ACCESS_TOKEN_KEY);
        if (usedToken) {
          const headers = new Headers(nextInit.headers || (input instanceof Request ? input.headers : undefined) || {});
          if (!headers.has('Authorization')) {
            headers.set('Authorization', 'Bearer ' + usedToken);
          }
          nextInit.headers = headers;
        }
      }

      let response = await nativeFetch(input, nextInit);

      if (response.status === 401 && isApiCall && !isAuthEndpoint) {
        const refResult = await refreshSessionTokenSingleFlight(usedToken, urlStr);
        let retriedAfterRefresh = false;
        if (refResult && refResult.ok && refResult.access_token) {
          retriedAfterRefresh = true;
          const retryHeaders = new Headers(nextInit.headers || {});
          retryHeaders.set('Authorization', 'Bearer ' + refResult.access_token);
          nextInit.headers = retryHeaders;
          response = await nativeFetch(input, nextInit);
        }

        // Redirect if refresh explicitly rejected auth, or if retry with freshly refreshed token still 401s
        if (response.status === 401 && ((refResult && refResult.authRejected) || retriedAfterRefresh) && isProtectedPage()) {
          window.__fgAuthDead = true;
          localStorage.removeItem(ACCESS_TOKEN_KEY);
          localStorage.removeItem(REFRESH_TOKEN_KEY);
          localStorage.removeItem('fg_auth_user');
          redirectToLogin();
        }
      }

      return response;
    };
  }

  // Global EventSource SSE JWT query injector
  if (typeof window.EventSource === 'function' && !window.__fgSSEPatched) {
    const NativeES = window.EventSource;
    window.__fgSSEPatched = true;
    window.EventSource = function(url, config) {
      let targetUrl = url;
      try {
        const token = localStorage.getItem(ACCESS_TOKEN_KEY);
        if (token && typeof targetUrl === 'string' && targetUrl.includes('/api/') && !targetUrl.includes('token=')) {
          targetUrl += (targetUrl.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(token);
        }
      } catch (_) {}
      return new NativeES(targetUrl, config);
    };
    window.EventSource.prototype = NativeES.prototype;
  }
  
  // Initialize theme from storage (default: Midnight Explorer 'light')
  const PALETTE_MIGRATION_KEY = 'fg_palette_midnight_v1';
  try {
    if (!localStorage.getItem(PALETTE_MIGRATION_KEY)) {
      localStorage.setItem(THEME_KEY, 'light');
      localStorage.setItem(PALETTE_MIGRATION_KEY, '1');
    }
  } catch (_) {}

  function getPreferredTheme() {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'light' || saved === 'dark') return saved;
    return 'light';
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(THEME_KEY, theme);
    
    // Update theme toggle buttons across the page
    document.querySelectorAll('.theme-toggle-btn').forEach(btn => {
      btn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
      const icon = btn.querySelector('.theme-icon');
      if (icon) {
        icon.innerHTML = theme === 'dark'
          ? '<i class="fa-solid fa-sun" aria-hidden="true"></i>'
          : '<i class="fa-solid fa-moon" aria-hidden="true"></i>';
      }
      const label = btn.querySelector('.theme-label');
      if (label) {
        label.textContent = theme === 'dark' ? 'Light Mode' : 'Dark Mode';
      }
    });
  }

  window.toggleTheme = function() {
    const current = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = current === 'dark' ? 'light' : 'dark';
    applyTheme(next);
  };

  // Run immediately before DOM load to avoid flash
  const initialTheme = getPreferredTheme();
  applyTheme(initialTheme);

  // Global Animated Favicon Page Loader Controller
  const LOADER_START_TS = Date.now();
  const LOADER_MIN_MS = 320;
  const LOADER_MAX_MS = 1450;
  let loaderSafetyTimer = null;

  const PAGE_LOADER_LABELS = {
    '': 'Loading Market Intelligence...',
    'index.html': 'Loading Market Intelligence...',
    'ai-auto-paper-trading.html': 'Syncing AI Paper & Live Terminal...',
    'options.html': 'Loading Institutional Option Chain...',
    'today-options.html': 'Scanning Today Options Radar...',
    'fingroww_trading_intelligence_nse.html': 'Analyzing NSE Live Stock Radar...',
    'ai-agents.html': 'Waking Autonomous Quant Swarm...',
    'pricing.html': 'Loading Institutional Plans...',
    'auth.html': 'Preparing Secure Account Workspace...',
    'admin.html': 'Loading Admin Control Centre...',
    'dashboard.html': 'Loading Trader Workspace...',
    'trades.html': 'Loading Live Trade Book...',
    'journal.html': 'Opening Trading Journal...',
    'accuracy.html': 'Loading Accuracy & Telemetry...',
    'about.html': 'Loading FinGroww Platform...',
    'contact.html': 'Loading Support Desk...',
    'disclaimer.html': 'Loading Disclosures...'
  };

  function getLoaderLabelForSlug(slug) {
    const key = String(slug || '').toLowerCase();
    return PAGE_LOADER_LABELS[key] || 'Loading FinGroww Workspace...';
  }

  function ensureLoaderCriticalCss() {
    if (document.getElementById('fgLoaderCriticalCss') || !document.head) return;
    const st = document.createElement('style');
    st.id = 'fgLoaderCriticalCss';
    st.textContent =
      '.fg-page-loader{position:fixed;inset:0;z-index:99999;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;background:var(--bg-body,#F4F1EA);transition:opacity .28s ease,visibility .28s ease}' +
      '[data-theme="dark"] .fg-page-loader{background:#0B1322}' +
      '.fg-page-loader.fg-loader-hidden{opacity:0;visibility:hidden;pointer-events:none;display:none!important}' +
      '.fg-loader-icon-box{width:56px;height:56px;display:flex;align-items:center;justify-content:center}' +
      '.fg-loader-icon-box img{width:48px;height:48px;max-width:48px;max-height:48px;object-fit:contain;border-radius:12px}' +
      '.fg-skip-link{position:fixed;left:-9999px;top:8px;z-index:100000;padding:8px 14px;background:#17243B;color:#fff;border-radius:6px;font-size:13px}' +
      '.fg-skip-link:focus{left:12px}' +
      '.brand-logo-img{height:38px;width:auto;max-width:180px;object-fit:contain;display:block}' +
      '.brand-logo-light{display:none}.brand-logo-dark{display:block}' +
      '[data-theme="light"] .brand-logo-light{display:block}[data-theme="light"] .brand-logo-dark{display:none}';
    document.head.appendChild(st);
  }
  ensureLoaderCriticalCss();

  function ensureLoaderElement() {
    ensureLoaderCriticalCss();
    let loader = document.getElementById('fgPageLoader');
    if (!loader && document.body) {
      loader = document.createElement('div');
      loader.id = 'fgPageLoader';
      loader.className = 'fg-page-loader';
      loader.setAttribute('role', 'status');
      loader.setAttribute('aria-live', 'polite');
      loader.setAttribute('aria-label', 'Loading FinGroww');
      loader.innerHTML =
        '<div class="fg-loader-stage">' +
          '<div class="fg-loader-glow"></div>' +
          '<div class="fg-loader-ring-outer"></div>' +
          '<div class="fg-loader-ring-inner"></div>' +
          '<div class="fg-loader-icon-box"><img src="/static/img/fingroww-favicon.png" alt="FinGroww"></div>' +
        '</div>' +
        '<div class="fg-loader-meta">' +
          '<div class="fg-loader-brand"><span>Fin<span class="fg-loader-brand-gold">Groww</span></span><span class="fg-loader-candles" aria-hidden="true"><i></i><i></i><i></i></span></div>' +
          '<div class="fg-loader-sub" id="fgPageLoaderLabel">Initializing Trading Intelligence...</div>' +
          '<div class="fg-loader-progress" aria-hidden="true"></div>' +
        '</div>';
      document.body.insertBefore(loader, document.body.firstChild);
    }
    return loader;
  }

  function setLoaderLabel(text) {
    const el = document.getElementById('fgPageLoaderLabel');
    if (el && text) el.textContent = text;
  }

  function hidePageLoader(immediate) {
    const loader = document.getElementById('fgPageLoader');
    if (!loader) return;
    if (loaderSafetyTimer) {
      clearTimeout(loaderSafetyTimer);
      loaderSafetyTimer = null;
    }
    if (immediate) {
      loader.classList.add('fg-loader-hidden');
      loader.style.display = 'none';
      return;
    }
    const elapsed = Date.now() - LOADER_START_TS;
    const waitMs = Math.max(0, LOADER_MIN_MS - elapsed);
    setTimeout(() => {
      const current = document.getElementById('fgPageLoader');
      if (current) {
        current.classList.add('fg-loader-hidden');
        current.style.display = 'none';
      }
    }, waitMs);
  }

  function showPageLoader(customLabel, autoHideMs) {
    const loader = ensureLoaderElement();
    if (!loader) return;
    setLoaderLabel(customLabel || getLoaderLabelForSlug(getCurrentRouteSlug()));
    loader.style.display = 'flex';
    loader.classList.remove('fg-loader-hidden');
    if (loaderSafetyTimer) clearTimeout(loaderSafetyTimer);
    if (autoHideMs && autoHideMs > 0) {
      loaderSafetyTimer = setTimeout(() => hidePageLoader(true), autoHideMs);
    }
  }

  window.FinGrowwLoader = {
    show: showPageLoader,
    hide: hidePageLoader
  };

  setLoaderLabel(getLoaderLabelForSlug(getCurrentRouteSlug()));
  loaderSafetyTimer = setTimeout(() => hidePageLoader(true), LOADER_MAX_MS);
  if (document.readyState === 'complete') {
    hidePageLoader(false);
  } else {
    window.addEventListener('load', () => hidePageLoader(false), { once: true });
    document.addEventListener('DOMContentLoaded', () => {
      setLoaderLabel(getLoaderLabelForSlug(getCurrentRouteSlug()));
      setTimeout(() => hidePageLoader(false), 650);
    }, { once: true });
  }
  window.addEventListener('pageshow', (e) => {
    if (e.persisted || document.readyState === 'complete') {
      hidePageLoader(true);
    }
  });

  // Seamless Favicon Page Transition on internal link navigation
  document.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const anchor = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!anchor) return;
    const rawHref = (anchor.getAttribute('href') || '').trim();
    if (!rawHref || rawHref.startsWith('#') || rawHref.startsWith('javascript:') || rawHref.startsWith('mailto:') || rawHref.startsWith('tel:')) return;
    if (anchor.hasAttribute('download') || (anchor.getAttribute('target') && anchor.getAttribute('target') !== '_self')) return;
    try {
      const targetUrl = new URL(anchor.href, window.location.href);
      if (targetUrl.origin !== window.location.origin) return;
      if (targetUrl.pathname === window.location.pathname && targetUrl.search === window.location.search) return;
      const targetSlug = (targetUrl.pathname.replace(/\/+$/, '').split('/').pop() || '').toLowerCase();
      showPageLoader(getLoaderLabelForSlug(targetSlug), 2600);
    } catch (_) {}
  }, false);

  // Setup DOM elements once ready
  document.addEventListener('DOMContentLoaded', () => {
    applyTheme(getPreferredTheme());

    // Accessibility Skip Link & main landmark hook
    const mainLandmark = document.querySelector('main') || document.querySelector('.container');
    if (mainLandmark && !mainLandmark.id) {
      mainLandmark.id = 'main-content';
    }
    if (mainLandmark && !document.querySelector('.fg-skip-link')) {
      const skip = document.createElement('a');
      skip.href = '#' + mainLandmark.id;
      skip.className = 'fg-skip-link';
      skip.textContent = 'Skip to main content';
      document.body.insertBefore(skip, document.body.firstChild);
    }

    // Header elevation on scroll + active link + Account / Super Admin sync
    try {
      if ('caches' in window) {
        caches.keys().then(keys => keys.forEach(k => { if (k.startsWith('fingroww-') && k !== 'fingroww-v2.33') caches.delete(k); })).catch(() => {});
      }
      if ('serviceWorker' in navigator) {
        navigator.serviceWorker.getRegistrations().then(regs => regs.forEach(r => r.update())).catch(() => {});
      }
    } catch (_) {}

    const currentSlug = getCurrentRouteSlug() || 'index.html';
    document.querySelectorAll('header.site-header .nav-links li, #mobileDrawer a').forEach(el => {
      const link = el.tagName === 'A' ? el : el.querySelector('a');
      const href = ((link && link.getAttribute('href')) || '').split('#')[0].split('?')[0].toLowerCase();
      if (href === 'backtest.html') {
        el.remove();
      }
    });
    document.querySelectorAll('header.site-header .nav-links a, #mobileDrawer a').forEach(a => {
      const href = (a.getAttribute('href') || '').split('#')[0].split('?')[0].toLowerCase();
      if (!href) return;
      if (href === currentSlug) {
        a.classList.add('active');
      } else {
        a.classList.remove('active');
      }
    });

    // Canonical Before-Login / After-Login Header & Mobile Drawer Auth Sync
    window.fgGlobalSignOut = async function() {
      const tok = localStorage.getItem(ACCESS_TOKEN_KEY);
      if (tok) {
        try {
          if (window.FinGrowwApi && typeof window.FinGrowwApi.fetch === 'function') {
            await window.FinGrowwApi.fetch('/api/v2/auth/logout', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok },
            });
          } else {
            const h = window.location.hostname || '';
            const p = window.location.port || '';
            const base = ((h === '127.0.0.1' || h === 'localhost') && p === '8787')
              ? ''
              : ((h === '127.0.0.1' || h === 'localhost' || !h)
                ? 'http://127.0.0.1:8787'
                : (h.includes('vercel.app') ? '' : 'https://fin-groww-trading.vercel.app'));
            await fetch(base + '/api/v2/auth/logout', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok },
            });
          }
        } catch (_) {}
      }
      try {
        localStorage.removeItem(ACCESS_TOKEN_KEY);
        localStorage.removeItem(REFRESH_TOKEN_KEY);
        localStorage.removeItem('fg_auth_user');
        localStorage.removeItem('fingroww_paper_user');
      } catch (_) {}
      if (typeof window.syncFinGrowwAuthHeader === 'function') {
        window.syncFinGrowwAuthHeader();
      }
      window.location.href = 'auth.html';
    };

    window.syncFinGrowwAuthHeader = function() {
      const siteHdr = document.querySelector('header.site-header');
      const mobileDrawerEl = document.getElementById('mobileDrawer');
      let u = null;
      let tok = '';
      try {
        tok = localStorage.getItem(ACCESS_TOKEN_KEY) || '';
        const rawUser = localStorage.getItem('fg_auth_user');
        u = rawUser ? JSON.parse(rawUser) : null;
      } catch (_) {
        u = null;
      }
      const isLoggedIn = Boolean(u && tok);
      const role = isLoggedIn ? String(u.role || 'trader').toLowerCase() : '';
      const isAdm = isLoggedIn && ['super_admin', 'admin', 'support', 'analyst', 'content_manager'].includes(role);
      const firstName = isLoggedIn
        ? String(u.full_name || u.trading_profile_name || u.username || 'Trader').trim().split(/\s+/)[0]
        : '';

      if (siteHdr) {
        const navActs = siteHdr.querySelector('.nav-actions');
        const hasMainLinks = Boolean(siteHdr.querySelector('.nav-links'));
        if (navActs) {
          let authLink = document.getElementById('headerAuthBtn');
          if (!authLink && hasMainLinks) {
            authLink = document.createElement('a');
            authLink.id = 'headerAuthBtn';
            authLink.href = 'auth.html';
            authLink.className = 'btn btn-sm btn-outline';
            navActs.insertBefore(authLink, navActs.querySelector('.btn-launch') || navActs.querySelector('.mobile-toggle'));
          }

          let existingAdm = document.getElementById('headerAdminLinkBtn');
          if (isAdm && !siteHdr.classList.contains('adm-header')) {
            if (!existingAdm) {
              existingAdm = document.createElement('a');
              existingAdm.id = 'headerAdminLinkBtn';
              existingAdm.href = 'admin.html';
              existingAdm.className = 'btn btn-sm btn-primary fg-admin-nav-btn';
              navActs.insertBefore(existingAdm, authLink || navActs.querySelector('.btn-launch') || navActs.querySelector('.mobile-toggle'));
            }
            existingAdm.dataset.role = role;
            existingAdm.innerHTML = `<i class="fa-solid fa-shield-halved"></i> <span>${role === 'super_admin' ? 'Super Admin' : 'Admin Panel'}</span>`;
            existingAdm.title = role === 'super_admin' ? 'Open Super Admin Control Centre' : 'Open Admin Panel';
          } else if (existingAdm) {
            existingAdm.remove();
          }

          if (authLink) {
            if (isLoggedIn) {
              authLink.href = 'auth.html';
              authLink.innerHTML = `<i class="fa-solid fa-user-pen" style="color:var(--accent-green);"></i> <span></span>`;
              authLink.querySelector('span').textContent = firstName;
              authLink.title = `Account & Profile (${u.email || ''})`;
            } else {
              authLink.href = 'auth.html';
              authLink.innerHTML = '<i class="fa-solid fa-right-to-bracket"></i> <span>Sign In</span>';
              authLink.title = 'Sign In or Create FinGroww Account';
            }
          }
        }
      }

      if (mobileDrawerEl) {
        const drawerList = mobileDrawerEl.querySelector('.mobile-nav-list');
        const drawerActs = mobileDrawerEl.querySelector('.mobile-drawer-actions');
        const drawerAuth = document.getElementById('drawerAuthBtn');

        // Hide dashboard.html link for guest & normal traders; keep visible for Admins
        const dashDrawerLink = drawerList ? drawerList.querySelector('a[href="dashboard.html"]') : null;
        if (dashDrawerLink) {
          dashDrawerLink.style.display = isAdm ? '' : 'none';
        }

        let drawerAdmLink = document.getElementById('drawerAdminLink');
        if (isAdm && drawerList) {
          if (!drawerAdmLink) {
            drawerAdmLink = document.createElement('a');
            drawerAdmLink.id = 'drawerAdminLink';
            drawerAdmLink.href = 'admin.html';
            drawerAdmLink.className = 'fg-drawer-admin-link';
            drawerList.insertBefore(drawerAdmLink, drawerList.firstChild);
          }
          drawerAdmLink.innerHTML = `<i class="fa-solid fa-shield-halved"></i> <span>${role === 'super_admin' ? 'Super Admin Panel' : 'Admin Panel'}</span>`;
        } else if (drawerAdmLink) {
          drawerAdmLink.remove();
        }

        if (drawerAuth) {
          if (isLoggedIn) {
            drawerAuth.href = 'auth.html';
            drawerAuth.innerHTML = '<i class="fa-solid fa-user-pen" style="color:var(--accent-green);"></i> <span></span>';
            drawerAuth.querySelector('span').textContent = firstName;
          } else {
            drawerAuth.href = 'auth.html';
            drawerAuth.innerHTML = '<i class="fa-solid fa-right-to-bracket"></i> <span>Sign In</span>';
          }
        }

        let drawerSignOut = document.getElementById('drawerSignOutBtn');
        if (isLoggedIn && drawerActs) {
          if (!drawerSignOut) {
            drawerSignOut = document.createElement('button');
            drawerSignOut.type = 'button';
            drawerSignOut.id = 'drawerSignOutBtn';
            drawerSignOut.className = 'btn btn-sm btn-outline mobile-drawer-signout';
            drawerSignOut.innerHTML = '<i class="fa-solid fa-right-from-bracket"></i> Sign Out';
            drawerSignOut.addEventListener('click', window.fgGlobalSignOut);
            drawerActs.appendChild(drawerSignOut);
          }
        } else if (drawerSignOut) {
          drawerSignOut.remove();
        }
      }
    };

    const siteHdr = document.querySelector('header.site-header');
    if (siteHdr) {
      const onScroll = () => siteHdr.classList.toggle('is-scrolled', window.scrollY > 12);
      window.addEventListener('scroll', onScroll, { passive: true });
      onScroll();
    }
    window.syncFinGrowwAuthHeader();
    window.addEventListener('storage', (ev) => {
      if (!ev.key || ev.key === ACCESS_TOKEN_KEY || ev.key === 'fg_auth_user') {
        window.syncFinGrowwAuthHeader();
      }
    });

    // Mobile menu drawer toggle
    const mobileBtn = document.getElementById('mobileMenuBtn');
    const mobileDrawer = document.getElementById('mobileDrawer');
    if (mobileBtn && mobileDrawer) {
      const closeDrawer = () => {
        mobileDrawer.classList.remove('open');
        mobileDrawer.setAttribute('aria-hidden', 'true');
        mobileBtn.setAttribute('aria-expanded', 'false');
        mobileBtn.innerHTML = '<i class="fa-solid fa-bars"></i>';
      };
      mobileBtn.addEventListener('click', () => {
        const isOpen = mobileDrawer.classList.contains('open');
        if (isOpen) {
          closeDrawer();
        } else {
          mobileDrawer.classList.add('open');
          mobileDrawer.setAttribute('aria-hidden', 'false');
          mobileBtn.setAttribute('aria-expanded', 'true');
          mobileBtn.innerHTML = '<i class="fa-solid fa-xmark"></i>';
        }
      });
      mobileDrawer.querySelectorAll('a').forEach(a => a.addEventListener('click', closeDrawer));
      window.addEventListener('keydown', e => {
        if (e.key === 'Escape' && mobileDrawer.classList.contains('open')) closeDrawer();
      });
      window.addEventListener('resize', () => {
        if (window.innerWidth > 1120 && mobileDrawer.classList.contains('open')) closeDrawer();
      });
    }

    // FAQ accordions
    document.querySelectorAll('.faq-item').forEach(item => {
      const q = item.querySelector('.faq-q') || item.querySelector('.faq-question');
      if (q) {
        q.addEventListener('click', () => {
          const wasActive = item.classList.contains('active');
          document.querySelectorAll('.faq-item').forEach(i => i.classList.remove('active'));
          if (!wasActive) item.classList.add('active');
        });
      }
    });
  });

  // Global Toast Notification Helper
  // showToast(msg, duration) or showToast(msg, "success" | "error" | "info", duration)
  window.showToast = function(msg, kind, duration) {
    if (typeof kind === 'number') { duration = kind; kind = 'success'; }
    kind = ['success', 'error', 'info'].includes(kind) ? kind : 'success';
    duration = Number(duration) || (kind === 'error' ? 6000 : 4000);
    let toast = document.getElementById('fingrowwToast');
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'fingrowwToast';
      toast.className = 'global-toast';
      document.body.appendChild(toast);
    }
    toast.textContent = '';
    const icon = document.createElement('span');
    icon.className = 'toast-check';
    icon.textContent = kind === 'error' ? '✖' : (kind === 'info' ? 'ℹ' : '✔');
    const text = document.createElement('span');
    text.textContent = String(msg == null ? '' : msg);
    toast.append(icon, document.createTextNode(' '), text);
    toast.classList.add('show');
    clearTimeout(window.__toastTimer);
    window.__toastTimer = setTimeout(() => {
      toast.classList.remove('show');
    }, duration);
  };

  // ==========================================================================
  // FinGroww Multi-Instrument Live Signal Alert & Web Push Notification Engine
  // ==========================================================================
  const ALERT_STORAGE_KEY = 'fingroww_alerts_config';
  const DEFAULT_CONFIG = {
    soundEnabled: true,
    browserNotify: true,
    minConfluence: 60,
    symbols: ['ALL'], // 'ALL' or specific symbols: 'NIFTY 50', 'BANK NIFTY', etc.
    onlyAplus: false
  };

  function loadAlertConfig() {
    try {
      const raw = localStorage.getItem(ALERT_STORAGE_KEY);
      return raw ? { ...DEFAULT_CONFIG, ...JSON.parse(raw) } : { ...DEFAULT_CONFIG };
    } catch(e) {
      return { ...DEFAULT_CONFIG };
    }
  }

  function saveAlertConfig(cfg) {
    localStorage.setItem(ALERT_STORAGE_KEY, JSON.stringify(cfg));
  }

  // Web Audio Synthesizer (Generates studio chimes with zero external audio assets)
  let audioCtx = null;
  function getAudioContext() {
    if (!audioCtx) {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (AudioContext) audioCtx = new AudioContext();
    }
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume();
    }
    return audioCtx;
  }

  function playChime(type = 'BUY') {
    try {
      const ctx = getAudioContext();
      if (!ctx) return;
      const now = ctx.currentTime;

      if (type === 'BUY') {
        // High ascending major triad (C5, E5, G5)
        const notes = [523.25, 659.25, 783.99];
        notes.forEach((freq, idx) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = 'sine';
          osc.frequency.setValueAtTime(freq, now + idx * 0.1);
          gain.gain.setValueAtTime(0, now + idx * 0.1);
          gain.gain.linearRampToValueAtTime(0.22, now + idx * 0.1 + 0.03);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.1 + 0.45);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(now + idx * 0.1);
          osc.stop(now + idx * 0.1 + 0.45);
        });
      } else if (type === 'SELL') {
        // Warning descending chord (F5, D5, Bb4)
        const notes = [698.46, 587.33, 466.16];
        notes.forEach((freq, idx) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = 'triangle';
          osc.frequency.setValueAtTime(freq, now + idx * 0.11);
          gain.gain.setValueAtTime(0, now + idx * 0.11);
          gain.gain.linearRampToValueAtTime(0.24, now + idx * 0.11 + 0.03);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.11 + 0.48);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(now + idx * 0.11);
          osc.stop(now + idx * 0.11 + 0.48);
        });
      } else {
        // High double alert ping
        const notes = [783.99, 1046.50];
        notes.forEach((freq, idx) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = 'sine';
          osc.frequency.setValueAtTime(freq, now + idx * 0.12);
          gain.gain.setValueAtTime(0.18, now + idx * 0.12);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.12 + 0.35);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(now + idx * 0.12);
          osc.stop(now + idx * 0.12 + 0.35);
        });
      }
    } catch(e) {
      console.warn("Audio chime note error:", e);
    }
  }

  // Deduplication cache: stores symbol+signal to prevent duplicate alerts within 3 minutes
  const recentAlerts = new Map();

  // Floating On-Screen Banner Alert
  function showFloatingSignalBanner(data) {
    let container = document.getElementById('signalAlertContainer');
    if (!container) {
      container = document.createElement('div');
      container.id = 'signalAlertContainer';
      container.className = 'signal-alert-container';
      document.body.appendChild(container);
    }

    const banner = document.createElement('div');
    const isBuy = data.sig === 'BUY';
    banner.className = `signal-alert-banner ${isBuy ? 'sab-buy' : 'sab-sell'}`;

    const formattedPrice = typeof data.price === 'number' ? `₹${data.price.toFixed(2)}` : data.price;
    const formattedSl = typeof data.sl === 'number' ? `₹${data.sl.toFixed(2)}` : data.sl;
    const formattedT1 = typeof data.t1 === 'number' ? `₹${data.t1.toFixed(2)}` : data.t1;
    const formattedT2 = typeof data.t2 === 'number' ? `₹${data.t2.toFixed(2)}` : data.t2;

    const timeStr = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });

    banner.innerHTML = `
      <div class="sab-top">
        <div class="sab-sym">
          <i class="fa-solid fa-bolt" style="color:${isBuy ? 'var(--accent-green)' : 'var(--accent-red)'}"></i>
          <span>${data.symbol}</span>
          <span class="sab-badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${data.sig} • ${data.quality || 'A+'}</span>
        </div>
        <button class="sab-close" title="Dismiss">&times;</button>
      </div>

      <div class="sab-levels">
        <div>
          <div class="sab-lvl-lbl">Entry (LTP)</div>
          <div class="sab-lvl-val">${formattedPrice}</div>
        </div>
        <div>
          <div class="sab-lvl-lbl">Stop Loss</div>
          <div class="sab-lvl-val" style="color:var(--accent-red)">${formattedSl}</div>
        </div>
        <div>
          <div class="sab-lvl-lbl">Target 1</div>
          <div class="sab-lvl-val" style="color:var(--accent-green)">${formattedT1}</div>
        </div>
      </div>

      <div class="sab-footer">
        <div class="sab-time">
          <i class="fa-regular fa-clock"></i> ${timeStr} • ${data.score || 95}% Confluence
        </div>
        <a href="fingroww_trading_intelligence_NSE.html" class="sab-action-btn">
          View Setup &rarr;
        </a>
      </div>
    `;

    container.appendChild(banner);

    // Slide in
    requestAnimationFrame(() => {
      banner.classList.add('show');
    });

    const closeBtn = banner.querySelector('.sab-close');
    const dismiss = () => {
      banner.classList.remove('show');
      setTimeout(() => banner.remove(), 400);
    };

    if (closeBtn) closeBtn.addEventListener('click', dismiss);
    setTimeout(dismiss, 9000);
  }

  // Browser System Web Notification (Works across tabs & when browser is minimized)
  function sendSystemNotification(data) {
    if (!('Notification' in window)) return;
    if (Notification.permission !== 'granted') return;

    try {
      const isBuy = data.sig === 'BUY';
      const title = `⚡ FinGroww 95% ${data.sig} Signal: ${data.symbol}`;
      const body = `Price: ₹${data.price} | T1: ₹${data.t1} | SL: ₹${data.sl} (${data.score || 95}% Confluence)`;
      
      const notif = new Notification(title, {
        body: body,
        icon: 'https://cdn-icons-png.flaticon.com/512/2953/2953363.png',
        badge: 'https://cdn-icons-png.flaticon.com/512/2953/2953363.png',
        tag: `fingroww-${data.symbol}-${data.sig}`,
        renotify: true
      });

      notif.onclick = function() {
        window.focus();
        window.location.href = 'fingroww_trading_intelligence_NSE.html';
        this.close();
      };
    } catch(e) {
      console.warn("Browser notification dispatch error:", e);
    }
  }

  // FinGroww Alert Settings Modal UI
  const POPULAR_SYMBOLS = ['NIFTY 50', 'BANK NIFTY', 'FINNIFTY', 'RELIANCE', 'HDFCBANK', 'TATA MOTORS', 'SBIN', 'INFY', 'TCS', 'ICICIBANK'];

  function createSettingsModal() {
    let overlay = document.getElementById('fingrowwAlertModal');
    if (overlay) return overlay;

    overlay = document.createElement('div');
    overlay.id = 'fingrowwAlertModal';
    overlay.className = 'alert-modal-overlay';

    overlay.innerHTML = `
      <div class="alert-modal-card">
        <div class="alert-modal-head">
          <div class="alert-modal-title">
            <i class="fa-solid fa-bell" style="color:var(--accent-gold)"></i>
            <span>Live Signal Notification Settings</span>
          </div>
          <button type="button" class="sab-close" id="closeAlertModalBtn" style="font-size:18px;">&times;</button>
        </div>

        <!-- Sound Chimes -->
        <div class="alert-row">
          <div class="alert-row-text">
            <h5>Audio Sound Chimes</h5>
            <p>Play instant professional tone when a BUY or SELL signal generates.</p>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            <button type="button" class="btn btn-outline btn-sm" id="testSoundBtn" style="padding:4px 8px;font-size:11px;">
              <i class="fa-solid fa-play"></i> Test Sound
            </button>
            <div class="switch-ui active" id="swSound"><div class="switch-handle"></div></div>
          </div>
        </div>

        <!-- Browser System Notification -->
        <div class="alert-row">
          <div class="alert-row-text">
            <h5>Browser Push Notifications</h5>
            <p>Receive notifications on your device even if you are on another tab.</p>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            <button type="button" class="btn btn-primary btn-sm" id="requestPermBtn" style="padding:4px 8px;font-size:11px;">
              Enable Permission
            </button>
            <div class="switch-ui active" id="swPush"><div class="switch-handle"></div></div>
          </div>
        </div>

        <!-- Minimum Confluence Threshold -->
        <div class="alert-row">
          <div class="alert-row-text">
            <h5>Minimum Confluence Filter</h5>
            <p>Only alert on high-probability institutional grade setups.</p>
          </div>
          <select id="selConfluence" class="form-control" style="width:130px;padding:6px 10px;font-size:12px;font-weight:700;">
            <option value="58">58%+ (Standard)</option>
            <option value="70">70%+ (High Confidence)</option>
            <option value="80">Score 80+ (highest-ranked setups only)</option>
          </select>
        </div>

        <!-- Instrument Selection -->
        <div>
          <div style="font-size:13px;font-weight:800;color:var(--text-main);margin-bottom:6px;">
            Select Instruments to Alert On:
          </div>
          <div class="watchlist-chips-grid" id="wlChipsGrid">
            <button type="button" class="wl-chip active" data-sym="ALL">✔ All Scanned Instruments</button>
            ${POPULAR_SYMBOLS.map(sym => `<button type="button" class="wl-chip" data-sym="${sym}">${sym}</button>`).join('')}
          </div>
        </div>

        <!-- Modal Footer Actions -->
        <div style="display:flex;justify-content:space-between;align-items:center;padding-top:10px;border-top:1px solid var(--border-subtle)">
          <button type="button" class="btn btn-outline btn-sm" id="testLiveAlertBtn">
            <i class="fa-solid fa-bolt"></i> Test Trigger Alert
          </button>
          <button type="button" class="btn btn-primary btn-sm" id="saveAlertModalBtn">
            Save Alert Preferences
          </button>
        </div>
      </div>
    `;

    document.body.appendChild(overlay);

    // Event handlers for modal
    const closeBtn = overlay.querySelector('#closeAlertModalBtn');
    const saveBtn = overlay.querySelector('#saveAlertModalBtn');
    const testSoundBtn = overlay.querySelector('#testSoundBtn');
    const requestPermBtn = overlay.querySelector('#requestPermBtn');
    const testLiveAlertBtn = overlay.querySelector('#testLiveAlertBtn');

    const swSound = overlay.querySelector('#swSound');
    const swPush = overlay.querySelector('#swPush');
    const selConfluence = overlay.querySelector('#selConfluence');
    const wlChipsGrid = overlay.querySelector('#wlChipsGrid');

    // Load initial values
    let cfg = loadAlertConfig();
    if (!cfg.soundEnabled) swSound.classList.remove('active');
    if (!cfg.browserNotify) swPush.classList.remove('active');
    selConfluence.value = String(cfg.minConfluence || 60);

    if ('Notification' in window && Notification.permission === 'granted') {
      requestPermBtn.textContent = 'Permission Granted ✔';
      requestPermBtn.style.background = 'var(--accent-green)';
    }

    const updateChipActive = () => {
      wlChipsGrid.querySelectorAll('.wl-chip').forEach(chip => {
        const sym = chip.dataset.sym;
        if (cfg.symbols.includes(sym)) {
          chip.classList.add('active');
        } else {
          chip.classList.remove('active');
        }
      });
    };
    updateChipActive();

    // Toggle sound
    swSound.addEventListener('click', () => {
      swSound.classList.toggle('active');
      cfg.soundEnabled = swSound.classList.contains('active');
      saveAlertConfig(cfg);
    });

    // Toggle push
    swPush.addEventListener('click', () => {
      swPush.classList.toggle('active');
      cfg.browserNotify = swPush.classList.contains('active');
      saveAlertConfig(cfg);
    });

    // Test sound
    testSoundBtn.addEventListener('click', () => {
      playChime('BUY');
    });

    // Request browser permission
    requestPermBtn.addEventListener('click', async () => {
      if ('Notification' in window) {
        const perm = await Notification.requestPermission();
        if (perm === 'granted') {
          showToast("Browser push notification permission GRANTED! ✔");
          requestPermBtn.textContent = 'Permission Granted ✔';
          requestPermBtn.style.background = 'var(--accent-green)';
        } else {
          showToast("Browser notification permission denied or dismissed.");
        }
      } else {
        alert("Your browser does not support HTML5 desktop notifications.");
      }
    });

    // Watchlist chip clicks
    wlChipsGrid.querySelectorAll('.wl-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        const sym = chip.dataset.sym;
        if (sym === 'ALL') {
          cfg.symbols = ['ALL'];
        } else {
          cfg.symbols = cfg.symbols.filter(s => s !== 'ALL');
          if (cfg.symbols.includes(sym)) {
            cfg.symbols = cfg.symbols.filter(s => s !== sym);
            if (cfg.symbols.length === 0) cfg.symbols = ['ALL'];
          } else {
            cfg.symbols.push(sym);
          }
        }
        updateChipActive();
      });
    });

    // Test Live Alert
    testLiveAlertBtn.addEventListener('click', () => {
      window.FinGrowwAlerts.triggerSignal({
        symbol: 'NIFTY 50',
        sig: 'BUY',
        quality: 'A+ Sniper',
        price: 24682.40,
        sl: 24610.00,
        t1: 24765.00,
        t2: 24820.00,
        score: 95
      }, true);
    });

    // Save & Close
    const closeModal = () => overlay.classList.remove('open');
    closeBtn.addEventListener('click', closeModal);
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) closeModal();
    });

    saveBtn.addEventListener('click', () => {
      cfg.minConfluence = parseInt(selConfluence.value, 10);
      saveAlertConfig(cfg);
      showToast("Alert preferences saved successfully! ✔");
      closeModal();
    });

    return overlay;
  }

  // Public Interface for FinGrowwAlerts
  window.FinGrowwAlerts = {
    playChime: playChime,
    openSettings: function() {
      const modal = createSettingsModal();
      modal.classList.add('open');
    },
    triggerSignal: function(data, force = false) {
      if (!data || !data.symbol || !data.sig) return;
      if (data.sig === 'WAIT') return;

      const cfg = loadAlertConfig();

      // Check symbol filter
      if (!force && !cfg.symbols.includes('ALL') && !cfg.symbols.includes(data.symbol)) {
        return;
      }

      // Check confluence filter
      if (!force && (data.score || 0) < cfg.minConfluence) {
        return;
      }

      // Check deduplication (throttle same signal on same symbol within 3 mins)
      const key = `${data.symbol}_${data.sig}`;
      const now = Date.now();
      if (!force && recentAlerts.has(key)) {
        const lastTime = recentAlerts.get(key);
        if (now - lastTime < 180000) return; // 3 minutes
      }
      recentAlerts.set(key, now);

      // Play audio chime
      if (cfg.soundEnabled) {
        playChime(data.sig);
      }

      // Show on-screen animated banner
      showFloatingSignalBanner(data);

      // Show system desktop/mobile push notification
      if (cfg.browserNotify) {
        sendSystemNotification(data);
      }
    }
  };

  // Automatically inject Alert Button into header navigation actions
  function injectAlertNavBtn() {
    const target = document.querySelector('.nav-actions') || document.querySelector('.status-hud');
    if (target && !document.getElementById('navAlertSettingsBtn')) {
      const alertBtn = document.createElement('button');
      alertBtn.type = 'button';
      alertBtn.id = 'navAlertSettingsBtn';
      alertBtn.className = 'nav-alert-btn active-pulse';
      alertBtn.title = 'Live Signal Notification Alerts (Sound & Push)';
      alertBtn.setAttribute('aria-label', 'Live Signal Notification Alerts');
      alertBtn.innerHTML = '<i class="fa-solid fa-bell" aria-hidden="true"></i>';
      alertBtn.addEventListener('click', (e) => {
        e.preventDefault();
        window.FinGrowwAlerts.openSettings();
      });

      if (target.classList.contains('status-hud')) {
        alertBtn.style.width = '32px';
        alertBtn.style.height = '32px';
        alertBtn.style.borderRadius = '999px';
        alertBtn.style.fontSize = '14px';
        alertBtn.style.marginLeft = '4px';
        target.appendChild(alertBtn);
      } else {
        target.insertBefore(alertBtn, target.firstChild);
      }
    }
  }

  // Legal links in every page footer (Terms, Privacy, Grievance contact)
  (function addLegalFooterLinks() {
    function run() {
      const f = document.getElementById('mainFooter') || document.querySelector('.site-footer');
      if (!f || f.querySelector('[data-fg-legal]')) return;
      const bar = document.createElement('div');
      bar.setAttribute('data-fg-legal', '1');
      bar.style.cssText = 'text-align:center;font-size:12px;padding:10px 12px;display:flex;gap:14px;justify-content:center;flex-wrap:wrap;';
      bar.innerHTML = '<a href="terms.html">Terms of Service</a><a href="privacy.html">Privacy Policy</a><a href="disclaimer.html">Risk Disclosure</a><a href="mailto:support@fingroww.tech?subject=Grievance">Grievance: support@fingroww.tech</a><a href="https://wa.me/917984116859?text=Hi%2C%20I%20have%20a%20question%20about%20FinGroww" target="_blank" rel="noopener">Help on WhatsApp</a>';
      f.appendChild(bar);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
  })();

  // Shared UI kit (badges, P&L cell, page states) on every page; paper banner + SEBI line on trading/AI pages
  (function loadUiKit() {
    if (!document.querySelector('link[href^="fg-ui.css"]')) {
      const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = 'fg-ui.css?v=5'; document.head.appendChild(l);
    }
    if (!window.FGUI && !document.querySelector('script[src^="fg-ui.js"]')) {
      const sc = document.createElement('script'); sc.src = 'fg-ui.js?v=8'; document.head.appendChild(sc);
    }
    if (!window.FGPlan && !document.querySelector('script[src^="js/entitlements.js"]') && !/admin\.html$/.test(location.pathname)) {
      const se = document.createElement('script'); se.src = 'js/entitlements.js?v=3'; document.head.appendChild(se);
    }

    const page = (location.pathname.split('/').pop() || 'index.html').replace(/\.html$/, '');
    const TRADING = ['desk', 'options', 'today-options', 'trades', 'portfolio', 'ai-auto-paper-trading', 'strategy', 'stock', 'fingroww_trading_intelligence_NSE', 'screener'];
    const ADVISORY = TRADING.concat(['ai-agents', 'backtest', 'journal', 'accuracy', 'market-pulse']);
    function run() {
      if (TRADING.indexOf(page) >= 0 && !document.querySelector('.fg-paper-banner')) {
        const b = document.createElement('div');
        b.className = 'fg-paper-banner'; b.setAttribute('role', 'note');
        b.textContent = 'Paper trading: virtual money, no real orders are placed';
        const nav = document.querySelector('header, nav');
        if (nav && nav.parentNode) nav.parentNode.insertBefore(b, nav.nextSibling); else document.body.insertBefore(b, document.body.firstChild);
      }
      if (ADVISORY.indexOf(page) >= 0 && !document.querySelector('.fg-disclaimer')) {
        const f = document.getElementById('mainFooter') || document.querySelector('.site-footer');
        const d = document.createElement('p');
        d.className = 'fg-disclaimer'; d.style.textAlign = 'center';
        d.innerHTML = 'Educational only. Not investment advice. FinGroww is not a SEBI-registered adviser. <a href="disclaimer.html">Read the full disclaimer</a>';
        if (f) f.insertBefore(d, f.firstChild); else document.body.appendChild(d);
      }
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
  })();

  // Shared market-status helper: LIVE / DELAYED / CLOSED from the feed's own metadata + IST hours
  window.FGMarketStatus = window.FGMarketStatus || (function () {
    function istParts() {
      const d = new Date(Date.now() + new Date().getTimezoneOffset() * 60000 + 330 * 60000);
      return { day: d.getDay(), mins: d.getHours() * 60 + d.getMinutes() };
    }
    function isOpenHours() { const t = istParts(); return t.day >= 1 && t.day <= 5 && t.mins >= 555 && t.mins <= 930; }
    function hhmm(ms) { try { return new Date(ms).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' }); } catch (_) { return ''; } }
    // meta: { as_of (epoch s), delayed (bool) }  ->  { state, label, title, cls }
    function describe(meta, fetchOk) {
      const asOfMs = meta && meta.as_of ? meta.as_of * 1000 : 0;
      const ageS = asOfMs ? Math.max(0, (Date.now() - asOfMs) / 1000) : null;
      const stamp = asOfMs ? hhmm(asOfMs) + ' IST' : '';
      if (fetchOk === false) return { state: 'delayed', label: 'DELAYED', title: 'Could not refresh prices just now. ' + (stamp ? 'Showing data from ' + stamp + '.' : ''), stamp: stamp };
      if (!isOpenHours()) return { state: 'closed', label: 'MARKET CLOSED', title: 'Outside NSE hours (Mon-Fri 09:15-15:30 IST) or an exchange holiday. Prices are the last available close.' + (stamp ? ' Fetched ' + stamp + '.' : ''), stamp: stamp };
      if ((meta && meta.delayed) || (ageS != null && ageS > 120)) return { state: 'delayed', label: 'DELAYED', title: (meta && meta.delayed ? 'This quote comes from a delayed source (up to ~15 min behind).' : 'Last refresh was over 2 minutes ago.') + (stamp ? ' Fetched ' + stamp + '.' : ''), stamp: stamp };
      return { state: 'live', label: 'LIVE', title: 'Fetched from the live feed' + (stamp ? ' at ' + stamp : '') + '. Refreshes every few seconds; not tick-by-tick.', stamp: stamp };
    }
    function badgeHtml(meta, fetchOk) {
      const d = describe(meta, fetchOk);
      const col = d.state === 'live' ? '#16a34a' : (d.state === 'delayed' ? '#d97706' : '#64748b');
      return '<span class="fg-feed-badge" title="' + d.title.replace(/"/g, '&quot;') + '" style="display:inline-flex;align-items:center;gap:5px;font-size:10px;font-weight:800;letter-spacing:.04em;padding:2px 8px;border-radius:999px;border:1px solid ' + col + ';color:' + col + '"><span style="width:6px;height:6px;border-radius:50%;background:' + col + '"></span>' + d.label + (d.stamp ? ' · ' + d.stamp : '') + '</span>';
    }
    return { describe: describe, badgeHtml: badgeHtml, isOpenHours: isOpenHours };
  })();

  // Live Global Market Ticker Hydrator
  async function hydrateGlobalTicker() {
    if (document.hidden) return;
    const track = document.querySelector('.global-ticker-bar .ticker-track');
    if (!track) return;
    const token = window.FinGrowwAuth && typeof window.FinGrowwAuth.getAccessToken === 'function'
      ? window.FinGrowwAuth.getAccessToken()
      : '';
    if (!token) { track.innerHTML = '<div class="t-item"><span class="t-val">LIVE PRICES</span> <a href="auth.html" style="color:inherit;text-decoration:underline">Sign in to see the live market ticker</a></div>'; return; }
    try {
      let tickerData = null;
      let _tkOk = true;
      if (typeof FinGrowwAPI !== 'undefined' && typeof FinGrowwAPI.getMarketTicker === 'function') {
        tickerData = await FinGrowwAPI.getMarketTicker();
      } else {
        const base = (window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost')
          ? 'http://127.0.0.1:8787'
          : ((window.location.hostname || '').includes('vercel.app') ? '' : 'https://fin-groww-trading.vercel.app');
        const res = await fetch(base + '/api/market/ticker', {
          headers: { 'Authorization': 'Bearer ' + token }
        });
        if (!res.ok) throw new Error('ticker ' + res.status);
        tickerData = await res.json();
      }
      const rows = (tickerData && (tickerData.rows || tickerData.data)) || [];
      if (!rows.length) throw new Error('empty ticker');
      window.__fgFeedMeta = { as_of: tickerData.as_of, delayed: !!tickerData.delayed };
      const isIndex = (sym) => /NIFTY|SENSEX/i.test(sym || '');
      const fmtPrice = (val, sym) => {
        const num = Number(val);
        if (!isFinite(num) || num <= 0) return '--';
        const formatted = num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        return isIndex(sym) ? formatted : ('₹' + formatted);
      };
      const itemsHtml = rows.map(row => {
        const sym = row.name || row.symbol || '';
        const ltp = fmtPrice(row.ltp || row.lastPrice, sym);
        const pchg = Number(row.pChange ?? row.changePct ?? 0);
        const isUp = pchg >= 0;
        const cls = isUp ? 'up' : 'down';
        const arrow = isUp ? '▲' : '▼';
        const sign = isUp ? '+' : '';
        return `<div class="t-item"><span class="t-val">${sym}</span> ${ltp} <span class="${cls}">${arrow} ${sign}${pchg.toFixed(2)}%</span></div>`;
      }).join('') + `<div class="t-item">${window.FGMarketStatus.badgeHtml(window.__fgFeedMeta, true)}</div>`;
      track.innerHTML = itemsHtml + itemsHtml;
    } catch (_) {
      if (track.children.length && !track.querySelector('.fg-feed-stale')) {
        const badge = window.FGMarketStatus.badgeHtml(window.__fgFeedMeta, false);
        track.querySelectorAll('.fg-feed-badge').forEach(b => { b.outerHTML = badge; });
      }
    }
  }

  function injectAgencyUxLayer() {
    if (document.getElementById('fgCmdOverlay')) return;
    const routes = [
      { label: 'Home & Market Overview', url: 'index.html', tag: 'Page' },
      { label: 'Live Market Movers & Sectors', url: 'index.html#marketMovers', tag: 'Live' },
      { label: 'AI Auto Paper & Real Trading', url: 'ai-auto-paper-trading.html', tag: 'Core' },
      { label: 'Market Pulse (regime, breadth, sectors)', url: 'market-pulse.html', tag: 'Live' },
      { label: 'Stock Screener (filter F&O stocks)', url: 'screener.html', tag: 'Live' },
      { label: 'Options Strategy Builder (payoff chart)', url: 'strategy.html', tag: 'Options' },
      { label: 'Portfolio Intelligence (exposure, concentration)', url: 'portfolio.html', tag: 'Account' },
      { label: "Today's Options & Movers Radar", url: 'today-options.html', tag: 'Options' },
      { label: 'Trader Dashboard & Accounts', url: 'dashboard.html', tag: 'Account' },
      { label: 'Trade Journal & Analytics', url: 'journal.html', tag: 'Journal' },
      { label: '5-Year Strategy Backtest', url: 'backtest.html', tag: 'Backtest' },
      { label: '12-Agent AI Swarm', url: 'ai-agents.html', tag: 'AI' },
      { label: 'Plans & Pricing', url: 'pricing.html', tag: 'Plans' },
    ];

    const overlay = document.createElement('div');
    overlay.id = 'fgCmdOverlay';
    overlay.className = 'fg-cmd-overlay';
    overlay.innerHTML = `
      <div class="fg-cmd-box" role="dialog" aria-modal="true" aria-label="Quick Navigation">
        <div class="fg-cmd-input-wrap">
          <i class="fa-solid fa-magnifying-glass" style="color:#D5A64A;"></i>
          <input type="text" id="fgCmdInput" class="fg-cmd-input" placeholder="Jump to any page or action... (Esc to close)">
          <span class="fg-cmd-hint">ESC</span>
        </div>
        <div class="fg-cmd-list" id="fgCmdList"></div>
      </div>`;
    overlay.addEventListener('click', (e) => { if (e.target === overlay) overlay.classList.remove('open'); });
    document.body.appendChild(overlay);

    const renderCmd = (q = '') => {
      const list = document.getElementById('fgCmdList');
      if (!list) return;
      const needle = q.trim().toLowerCase();
      const matched = routes.filter(r => !needle || r.label.toLowerCase().includes(needle) || r.tag.toLowerCase().includes(needle));
      list.innerHTML = matched.map(r => `
        <button type="button" class="fg-cmd-item" onclick="window.location.href='${r.url}'">
          <span>${r.label}</span>
          <span class="fg-cmd-hint">${r.tag}</span>
        </button>`).join('') || '<div style="padding:12px;font-size:12px;color:var(--text-muted);">No matching pages.</div>';
    };
    renderCmd('');

    const inp = document.getElementById('fgCmdInput');
    if (inp) inp.addEventListener('input', (e) => renderCmd(e.target.value));

    const openCmdPalette = () => {
      overlay.classList.add('open');
      if (inp) { inp.value = ''; renderCmd(''); inp.focus(); }
    };

    // Inject uniform 36x36 Quick Jump icon button in header actions
    const navActions = document.querySelector('header.site-header .nav-actions, .nav-actions, .header-actions');
    if (navActions && !document.getElementById('fgCmdTriggerBtn')) {
      const qBtn = document.createElement('button');
      qBtn.id = 'fgCmdTriggerBtn';
      qBtn.type = 'button';
      qBtn.className = 'fg-cmd-trigger-pill';
      qBtn.title = 'Quick Jump (Ctrl+K)';
      qBtn.setAttribute('aria-label', 'Quick Jump (Ctrl+K)');
      qBtn.innerHTML = '<i class="fa-solid fa-magnifying-glass" style="color:#D5A64A;"></i>';
      qBtn.onclick = openCmdPalette;
      navActions.insertBefore(qBtn, navActions.firstChild);
    }

    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (overlay.classList.contains('open')) overlay.classList.remove('open');
        else openCmdPalette();
      } else if (e.key === 'Escape' && overlay.classList.contains('open')) {
        overlay.classList.remove('open');
      }
    });

    // Scroll-to-Top button
    const topBtn = document.createElement('button');
    topBtn.type = 'button';
    topBtn.className = 'fg-scroll-top-btn';
    topBtn.setAttribute('aria-label', 'Scroll to top');
    topBtn.innerHTML = '<i class="fa-solid fa-arrow-up"></i>';
    topBtn.onclick = () => window.scrollTo({ top: 0, behavior: 'smooth' });
    document.body.appendChild(topBtn);

    // Mobile Bottom Quick-Action Dock (includes Admin / Super Admin slot when logged in with admin role)
    const curSlug = getCurrentRouteSlug();
    const dock = document.createElement('nav');
    dock.className = 'fg-mobile-dock';
    dock.setAttribute('aria-label', 'Mobile Quick Navigation');
    function renderMobileDock() {
      let role = '';
      let isAdm = false;
      try {
        const tok = localStorage.getItem(ACCESS_TOKEN_KEY) || '';
        const u = JSON.parse(localStorage.getItem('fg_auth_user') || 'null');
        role = (u && tok) ? String(u.role || 'trader').toLowerCase() : '';
        isAdm = Boolean(u && tok && ['super_admin', 'admin', 'support', 'analyst', 'content_manager'].includes(role));
      } catch (_) {}
      const dockItems = [
        { url: 'desk.html', icon: 'fa-house', label: 'Home', pages: ['desk', 'dashboard', 'index'] },
        { url: 'market-pulse.html', icon: 'fa-chart-line', label: 'Markets', pages: ['market-pulse', 'options', 'today-options', 'screener', 'stock', 'trades'] },
        { url: 'portfolio.html', icon: 'fa-right-left', label: 'Trade', pages: ['portfolio', 'ai-auto-paper-trading', 'fingroww_trading_intelligence_NSE'] },
        isAdm
          ? { url: 'admin.html', icon: 'fa-shield-halved', label: role === 'super_admin' ? 'Super Admin' : 'Admin', pages: ['admin'] }
          : { url: 'strategy.html', icon: 'fa-graduation-cap', label: 'Learn', pages: ['strategy', 'backtest', 'journal', 'accuracy', 'ai-agents'] },
        { url: 'auth.html', icon: 'fa-user', label: 'Account', pages: ['auth'] },
      ];
      dock.innerHTML = dockItems.map(it => `<a href="${it.url}" class="${it.pages.indexOf(curSlug) >= 0 ? 'active' : ''}${it.url === 'admin.html' ? ' fg-dock-admin' : ''}"><i class="fa-solid ${it.icon}"></i><span>${it.label}</span></a>`).join('');
    }
    renderMobileDock();
    window.addEventListener('storage', (ev) => {
      if (!ev.key || ev.key === ACCESS_TOKEN_KEY || ev.key === 'fg_auth_user') renderMobileDock();
    });
    document.body.appendChild(dock);

    window.addEventListener('scroll', () => {
      const hdr = document.querySelector('header, .site-header, nav.navbar');
      if (hdr) hdr.classList.toggle('fg-scrolled', window.scrollY > 12);
      topBtn.classList.toggle('visible', window.scrollY > 360);
    }, { passive: true });
  }

  function initThemeEnhancements() {
    injectAlertNavBtn();
    hydrateGlobalTicker();
    setInterval(hydrateGlobalTicker, 20000);
    injectAgencyUxLayer();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initThemeEnhancements);
  } else {
    initThemeEnhancements();
  }

})();

