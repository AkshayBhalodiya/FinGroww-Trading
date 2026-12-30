/**
 * FinGroww Super Admin & Admin Control Centre Controller
 * Complete CRUD across Users/Admins, Sessions, Paper Accounts, Signals,
 * Feature Flags, Subscription Plans, Broadcasts, Support Tickets, & Audit Trail.
 */

/* Dangerous actions: the admin must type the record name (or a keyword) to continue. */
function typedConfirm(message, required) {
  const typed = window.prompt(message + "\n\nType  " + required + "  to confirm:");
  if (typed === null) return false;
  if (typed.trim() !== required) { alert("Text did not match. Nothing was changed."); return false; }
  const reason = window.prompt("Reason for this action (saved in the audit log):");
  if (reason === null || !reason.trim()) { alert("A reason is required. Nothing was changed."); return false; }
  window.__lastAdminReason = reason.trim().slice(0, 300);
  return true;
}
/* Super Admin: typed confirm + reason. Admin: the action is only a request, so one plain confirm is enough. */
function askDangerous(message, required) {
  const role = (window.__admRole || "").toLowerCase();
  if (role === "super_admin") return typedConfirm(message, required);
  if (!window.confirm(message + "\n\nThis will be sent to a Super Admin for approval. Nothing changes until they approve.")) return false;
  const why = window.prompt("Why do you need this? (the Super Admin will see it in the audit log)");
  if (why === null || !why.trim()) { alert("A reason is required. Nothing was sent."); return false; }
  window.__lastAdminReason = why.trim().slice(0, 300);
  return true;
}
function reasonQS() { return "?admin_reason=" + encodeURIComponent(window.__lastAdminReason || ""); }

const AdminController = (() => {
  let currentActor = null;
  let currentPage = 1;
  let usersPageSize = Number(localStorage.getItem("fg_adm_ps_users")) || 20;
  let totalPages = 1;
  let cachedUsers = [];
  let cachedFlags = [];
  let cachedSignals = [];
  let cachedPlans = [];
  let cachedAuditLogs = [];

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Safe value for an inline onclick="Fn(...)" argument: a JSON string literal, HTML-escaped for the attribute.
  function ja(v) {
    return esc(JSON.stringify(String(v ?? "")));
  }

  function isSuperAdmin() {
    return (currentActor?.role || "").toLowerCase() === "super_admin";
  }

  function actorRole() {
    return (currentActor?.role || "trader").toLowerCase();
  }

  function toast(msg, kind = "info") {
    if (typeof window.showToast === "function") {
      window.showToast(msg, kind);
    }
  }

  function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  }

  // Which roles may open which tab (mirrors the server-side RBAC in routes/admin_v2_routes.py).
  const TAB_ROLES = {
    home: ["super_admin", "admin"],
    approvals: ["super_admin", "admin"],
    overview: ["super_admin", "admin", "analyst", "support", "content_manager"],
    users: ["super_admin", "admin", "support"],
    sessions: ["super_admin", "admin", "support"],
    signals: ["super_admin", "admin", "analyst"],
    plans: ["super_admin", "admin"],
    broadcasts: ["super_admin", "admin"],
    tickets: ["super_admin", "admin", "support"],
    audit: ["super_admin", "admin", "analyst"],
    roles: ["super_admin"],
    access: ["super_admin", "admin"],
    control: ["super_admin", "admin"],
  };
  const STATS_ROLES = ["super_admin", "admin", "analyst"];
  const FLAG_ROLES = ["super_admin", "admin"];
  const ROLE_INFO = {
    super_admin: { label: "Super Admin", can: "Everything: users and roles, plans, flags, broadcasts, signals, tickets, audit, and purging data.", first: "home" },
    admin: { label: "Admin", can: "Users, sessions, signals, plans, broadcasts, tickets and audit. Deleting users and changing plan prices are sent to a Super Admin for approval; creating plans, assigning roles and purging audit logs need a Super Admin.", first: "home" },
    analyst: { label: "Analyst", can: "Platform analytics, signals and the audit trail. Read-only for users and billing.", first: "overview" },
    support: { label: "Support", can: "Users (read), live sessions and the support desk. Billing, signals and flags are hidden for this role.", first: "tickets" },
    content_manager: { label: "Content Manager", can: "Academy and content only. This console has no tools for your role yet; use the Academy editor or ask a Super Admin.", first: "overview" },
  };
  let refreshTimer = null;
  let lastRefreshAt = null;

  // Tabs a custom role can open because of a permission it holds (the server enforces the same permission).
  const TAB_PERMS = { users: "users:read", sessions: "users:read", tickets: "tickets:manage", audit: "audit:read" };
  const CONSOLE_PERMS = Object.values(TAB_PERMS);
  let actorPerms = [];
  function can(tab) {
    if ((TAB_ROLES[tab] || []).includes(actorRole())) return true;
    return !!TAB_PERMS[tab] && actorPerms.includes(TAB_PERMS[tab]);
  }
  function canStats() { return STATS_ROLES.includes(actorRole()); }

  function applyRoleUI() {
    document.querySelectorAll(".dash-nav-btn[data-tab]").forEach((b) => {
      b.style.display = can(b.dataset.tab) ? "" : "none";
    });
    const hideBtn = (sel, ok) => document.querySelectorAll(sel).forEach((b) => { b.style.display = ok ? "" : "none"; });
    hideBtn('#tab-overview button[onclick*="openSignalModal"]', can("signals"));
    hideBtn('#tab-overview button[onclick*="switchTab(\'broadcasts\')"]', can("broadcasts"));
    hideBtn('#tab-overview button[onclick*="openCreateModal"]', ["super_admin", "admin"].includes(actorRole()));
    const kpi = document.querySelector("#tab-overview .dash-kpi-grid");
    if (kpi) kpi.style.display = canStats() ? "" : "none";
    const flags = document.getElementById("admFlagsList");
    if (flags && flags.closest(".dash-panel")) flags.closest(".dash-panel").style.display = FLAG_ROLES.includes(actorRole()) ? "" : "none";
    const first = ["users", "tickets", "audit", "sessions"].find(t => can(t)) || "overview";
    const info = ROLE_INFO[actorRole()] || { label: actorRole().replace(/_/g, " "), can: "Access is limited to the permissions a Super Admin gave this role.", first };
    // Hide a group heading when none of its buttons are visible for this role
    document.querySelectorAll("#adminWorkspace .dash-sidebar .dash-nav-group-title").forEach((h) => {
      let n = h.nextElementSibling, any = false;
      while (n && !n.classList.contains("dash-nav-group-title")) { if (n.style.display !== "none") any = true; n = n.nextElementSibling; }
      h.style.display = any ? "" : "none";
    });
    const card = document.getElementById("admRoleCard");
    if (card) {
      card.innerHTML = `<div><strong>${esc(info.label)}</strong> <span class="dk-sub">signed in as ${esc(currentActor?.full_name || "")}</span>` +
        `<div class="dk-sub" style="margin-top:4px;">${esc(info.can)}</div></div>` +
        `<div class="dk-sub" id="admPulse" style="text-align:right;"></div>`;
      card.style.display = "flex";
    }
    return info.first;
  }

  function renderPulse() {
    const el = document.getElementById("admPulse");
    if (!el) return;
    const t = lastRefreshAt ? lastRefreshAt.toLocaleTimeString("en-IN") : "...";
    el.innerHTML = `Updated ${esc(t)} &middot; auto-refresh every 30s ` +
      `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.refreshNow()" style="margin-left:6px;"><i class="fa-solid fa-rotate"></i> Refresh</button>` +
      (isSuperAdmin() ? `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.testEmail()" style="margin-left:6px;"><i class="fa-solid fa-envelope"></i> Test email</button>` : "");
  }

  async function refreshNow() {
    const jobs = [];
    if (canStats()) jobs.push(loadStats());
    if (can("sessions")) jobs.push(loadSessions());
    if (can("tickets")) jobs.push(loadTickets());
    if (can("signals")) jobs.push(loadSignals());
    await Promise.allSettled(jobs);
    lastRefreshAt = new Date();
    renderPulse();
  }

  function startAutoRefresh() {
    if (refreshTimer) clearInterval(refreshTimer);
    refreshTimer = setInterval(() => { if (!document.hidden) refreshNow(); }, 30000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshNow(); });
  }

  // -------------------------------------------------------------------------
  // Client-side pagination for every list/table that is not paged by the server.
  // A MutationObserver re-pages a container whenever its renderer rewrites it.
  // -------------------------------------------------------------------------
  const PAGED = {
    admSessionsTableBody: 10, admEngineDiagBody: 10, admSignalsBody: 10, admPaymentsBody: 10,
    admAuditBody: 15, admBroadcastsList: 6, admTicketsList: 6, admFlagsList: 8, admPlansGrid: 6,
    admRequestsBody: 10, admCouponsBody: 10, admApprBody: 8, admRolesGrid: 6, admHolidays: 8, admHidden: 8,
  };
  const pagerState = {};
  let pagerBusy = false;

  function pagerHost(el) {
    if (el.tagName === "TBODY") { const t = el.closest("table"); return (t && t.parentElement) || el.parentElement; }
    return el;
  }

  function applyPager(id) {
    const el = document.getElementById(id);
    if (!el) return;
    const st = pagerState[id] || (pagerState[id] = { page: 1, size: Number(localStorage.getItem("fg_adm_ps_" + id)) || PAGED[id] });
    const items = Array.from(el.children);
    const total = items.length;
    const pages = Math.max(1, Math.ceil(total / st.size));
    st.page = Math.min(Math.max(1, st.page), pages);
    const from = (st.page - 1) * st.size;
    items.forEach((it, i) => { it.style.display = (i >= from && i < from + st.size) ? "" : "none"; });
    let bar = document.getElementById("pg_" + id);
    const host = pagerHost(el);
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "pg_" + id;
      bar.className = "adm-pagination";
      host.insertAdjacentElement("afterend", bar);
    }
    if (total <= Math.min(...[5, st.size])) { bar.style.display = "none"; items.forEach((it) => { it.style.display = ""; }); return; }
    bar.style.display = "";
    const opts = [5, 10, 15, 25, 50].filter((n, i, a) => a.indexOf(n) === i).map((n) => `<option value="${n}"${n === st.size ? " selected" : ""}>${n}</option>`).join("");
    bar.innerHTML = `<span>Showing ${from + 1}-${Math.min(total, from + st.size)} of ${total}</span>` +
      `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">` +
      `<label style="font-size:12px;">Per page <select data-pg="size" aria-label="Rows per page">${opts}</select></label>` +
      `<button type="button" class="btn btn-sm btn-outline" data-pg="first" ${st.page <= 1 ? "disabled" : ""} aria-label="First page">&laquo;</button>` +
      `<button type="button" class="btn btn-sm btn-outline" data-pg="prev" ${st.page <= 1 ? "disabled" : ""}>&lsaquo; Prev</button>` +
      `<span class="mono" style="font-weight:700;">${st.page} / ${pages}</span>` +
      `<button type="button" class="btn btn-sm btn-outline" data-pg="next" ${st.page >= pages ? "disabled" : ""}>Next &rsaquo;</button>` +
      `<button type="button" class="btn btn-sm btn-outline" data-pg="last" ${st.page >= pages ? "disabled" : ""} aria-label="Last page">&raquo;</button></div>`;
    bar.onclick = (e) => {
      const b = e.target.closest("button[data-pg]");
      if (!b || b.disabled) return;
      const a = b.dataset.pg;
      if (a === "first") st.page = 1; else if (a === "prev") st.page--; else if (a === "next") st.page++; else st.page = pages;
      applyPager(id);
    };
    const sel = bar.querySelector('select[data-pg="size"]');
    if (sel) sel.onchange = () => { st.size = Number(sel.value); st.page = 1; try { localStorage.setItem("fg_adm_ps_" + id, st.size); } catch (_) {} applyPager(id); };
  }

  function initPagers() {
    Object.keys(PAGED).forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      new MutationObserver(() => {
        if (pagerBusy) return;
        pagerBusy = true;
        try { applyPager(id); } finally { setTimeout(() => { pagerBusy = false; }, 0); }
      }).observe(el, { childList: true });
      applyPager(id);
    });
  }

  let userSearchTimer = null;
  function searchUsers() { clearTimeout(userSearchTimer); userSearchTimer = setTimeout(() => loadUsers(1), 300); }
  function setUsersPageSize(n) { usersPageSize = Number(n) || 20; try { localStorage.setItem("fg_adm_ps_users", usersPageSize); } catch (_) {} loadUsers(1); }
  function gotoUsersPage(where) { loadUsers(where === "last" ? totalPages : 1); }

  async function init() {
    if (!FinGrowwAuth.getAccessToken()) {
      showAccessDenied("Please sign in with your Super Admin or Admin account to access /admin.html.");
      return;
    }

    try {
      const me = await FinGrowwAuth.request("/api/v2/users/me");
      currentActor = me.user;
      FinGrowwAuth.saveSession({ user: currentActor });
      const role = actorRole();
      window.__admRole = role;
      try { actorPerms = (await FinGrowwAuth.request("/api/v2/admin/me")).permissions || []; } catch (_) { actorPerms = []; }
      const allowed = ["super_admin", "admin", "support", "analyst", "content_manager"];
      const hasConsolePerm = actorPerms.some(p => CONSOLE_PERMS.includes(p) || p === "admin:*");
      if (!allowed.includes(role) && !hasConsolePerm) {
        showAccessDenied(`Access Denied: Your role '${role}' does not have administrative permissions.`);
        return;
      }

      document.getElementById("adminDeniedCard").style.display = "none";
      document.getElementById("adminWorkspace").style.display = "grid";
      const mobBar = document.getElementById("adminMobileBar");
      if (mobBar) mobBar.classList.add("adm-mobile-ready");
      document.body.dataset.adminRole = role;
      const cleanActorName = String(currentActor.full_name || currentActor.username || "Admin")
        .replace(/\s*\((?:super[_\s]?admin|admin|support|analyst|content[_\s]?manager)\)\s*/gi, "")
        .trim() || "Admin";
      const roleLabel = role.replace(/_/g, " ").toUpperCase();
      document.getElementById("adminActorBadge").textContent = `${cleanActorName} • ${roleLabel}`;
      const panelTitle = role === "super_admin" ? "Super Admin Panel" : "Admin Panel";
      const sbTitle = document.getElementById("adminSidebarTitle");
      const mobTitle = document.getElementById("adminMobileTitle");
      if (sbTitle) sbTitle.textContent = panelTitle;
      if (mobTitle) mobTitle.textContent = panelTitle;

      // Lock super-only controls when actor isn't super_admin
      const isSuper = isSuperAdmin();
      document.querySelectorAll('#admInpRole option[data-super-only="1"]').forEach(opt => {
        opt.disabled = !isSuper;
      });
      const purgeBtn = document.getElementById("admBtnPurgeAudit");
      if (purgeBtn) purgeBtn.style.display = isSuper ? "inline-flex" : "none";
      const newPlanBtn = document.getElementById("admBtnNewPlan");
      if (newPlanBtn) newPlanBtn.style.display = isSuper ? "inline-flex" : "none";

      const firstTab = applyRoleUI();
      const loads = [loadRbacMatrix()];
      if (["super_admin", "admin"].includes(role)) { loads.push(loadRoles()); loads.push(loadRequests()); }
      if (canStats()) loads.push(loadStats());
      if (FLAG_ROLES.includes(role)) loads.push(loadFeatureFlags());
      if (can("users")) loads.push(loadUsers(1));
      if (can("sessions")) { loads.push(loadSessions()); }
      if (STATS_ROLES.includes(role)) loads.push(loadEngineDiagnostics());
      if (can("signals")) loads.push(loadSignals());
      if (can("plans")) { loads.push(loadPlans()); loads.push(loadPayments()); loads.push(loadSiteConfig()); }
      if (can("broadcasts")) loads.push(loadBroadcasts());
      if (can("tickets")) loads.push(loadTickets());
      if (can("audit")) loads.push(loadAuditLogs());
      await Promise.allSettled(loads);
      lastRefreshAt = new Date();
      renderPulse();
      startAutoRefresh();
      initPagers();
      if (can("approvals")) loads.push(loadApprovals());
      if (firstTab && firstTab !== "overview") switchTab(firstTab);
    } catch (err) {
      showAccessDenied(err.message || "Authentication verification failed.");
    }
  }

  function showAccessDenied(msg) {
    document.getElementById("adminWorkspace").style.display = "none";
    const mobBar = document.getElementById("adminMobileBar");
    if (mobBar) mobBar.classList.remove("adm-mobile-ready");
    const card = document.getElementById("adminDeniedCard");
    card.style.display = "block";
    document.getElementById("adminDeniedMsg").textContent = msg;
  }

  function toggleSidebar() {
    const sb = document.getElementById("adminSidebar");
    const bd = document.getElementById("adminSidebarBackdrop");
    if (!sb) return;
    const isOpen = sb.classList.toggle("adm-sidebar-open");
    if (bd) bd.classList.toggle("open", isOpen);
  }

  function closeSidebar() {
    const sb = document.getElementById("adminSidebar");
    const bd = document.getElementById("adminSidebarBackdrop");
    if (sb) sb.classList.remove("adm-sidebar-open");
    if (bd) bd.classList.remove("open");
  }

  function switchTab(tabId, btnEl) {
    if (!can(tabId)) { toast("Your role cannot open this section.", "error"); return; }
    closeSidebar();
    document.querySelectorAll(".dash-tab-panel").forEach(p => p.classList.remove("active"));
    const target = document.getElementById("tab-" + tabId);
    if (target) target.classList.add("active");
    document.querySelectorAll(".dash-nav-btn").forEach(b => b.classList.remove("active"));
    if (btnEl) {
      btnEl.classList.add("active");
    } else {
      document.querySelectorAll(`.dash-nav-btn[data-tab="${tabId}"]`).forEach(b => b.classList.add("active"));
    }
    if (tabId === "sessions") { loadSessions(); loadEngineDiagnostics(); }
    if (tabId === "users") loadUsers(currentPage);
    if (tabId === "signals") loadSignals();
    if (tabId === "plans") Promise.all([loadPlans(), loadPayments(), loadSiteConfig()]);
    if (tabId === "broadcasts") loadBroadcasts();
    if (tabId === "tickets") loadTickets();
    if (tabId === "audit") loadAuditLogs();
    if (tabId === "roles") loadRoles();
    if (tabId === "access") { loadRequests(); loadCoupons(); }
    if (tabId === "control") loadControls();
    if (tabId === "home") loadHome();
    if (tabId === "approvals") loadApprovals();
  }

  async function signOut() {
    await FinGrowwAuth.logout();
    window.location.href = "auth.html";
  }

  async function loadStats() {
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/stats");
      const k = res.kpis || {};
      const h = res.platform_health || {};
      const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };

      setTxt("admTotalUsers", k.total_users ?? 0);
      setTxt("admBadgeUsers", k.total_users ?? 0);
      setTxt("admNewReg7d", `New (7d): ${k.new_registrations_7d ?? 0} • 24h: ${k.new_registrations_24h ?? 0}`);
      setTxt("admDauMau", `${k.dau_24h ?? 0} / ${k.active_sessions ?? 0}`);
      setTxt("admActiveSessions", `MAU (30d): ${k.mau_30d ?? 0} • Live JWT Sessions: ${k.active_sessions ?? 0}`);
      setTxt("admFreePro", `${k.free_users ?? 0} / ${k.pro_users ?? 0}`);
      setTxt("admConvChurn", `Conv: ${k.conversion_rate_pct ?? 0}% • Churn: ${k.churn_rate_pct ?? 0}%`);
      setTxt("admRevenue", `₹${Number(k.total_revenue_inr || 0).toLocaleString("en-IN", { minimumFractionDigits: 2 })}`);
      setTxt("admTicketsCount", `Open Support Tickets: ${k.open_support_tickets ?? 0}`);
      setTxt("admHealthMeta", `Status: ${(h.status || "healthy").toUpperCase()} • DB: ${h.db_mode || "local"}`);

      // Dynamic High (Green) / Low (Red) card tones
      const cardFP = document.getElementById("admCardFreePro");
      if (cardFP) {
        const conv = Number(k.conversion_rate_pct || 0);
        const churn = Number(k.churn_rate_pct || 0);
        cardFP.classList.remove("adm-kpi-blue", "adm-kpi-green", "adm-kpi-red");
        cardFP.classList.add(churn > conv ? "adm-kpi-red" : (conv > 0 ? "adm-kpi-green" : "adm-kpi-blue"));
      }
      const cardRev = document.getElementById("admCardRevenue");
      if (cardRev) {
        const rev = Number(k.total_revenue_inr || 0);
        cardRev.classList.remove("adm-kpi-gold", "adm-kpi-green", "adm-kpi-red");
        cardRev.classList.add(rev > 0 ? "adm-kpi-green" : "adm-kpi-gold");
      }
    } catch (_) {}
  }

  async function loadRbacMatrix() {
    const box = document.getElementById("admRbacMatrixBox");
    if (!box) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/rbac-matrix");
      const m = res.matrix || {};
      box.innerHTML = Object.entries(m).map(([role, perms]) => `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:9px 12px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:8px;margin-bottom:6px;flex-wrap:wrap;">
          <span class="adm-badge ${role === 'super_admin' ? 'adm-badge-super' : role === 'admin' ? 'adm-badge-admin' : ['support','analyst','content_manager'].includes(role) ? 'adm-badge-staff' : 'adm-badge-trader'}">${esc(role.toUpperCase())}</span>
          <div style="flex:1;display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;">
            ${(perms || []).map(p => `<span class="mono" style="font-size:10.5px;padding:2px 6px;border-radius:6px;background:var(--bg-card);border:1px solid var(--border-subtle);color:var(--text-muted);">${esc(p)}</span>`).join("")}
          </div>
        </div>
      `).join("");
    } catch (_) {
      box.innerHTML = `<div style="color:var(--text-dim);">RBAC matrix unavailable for this role.</div>`;
    }
  }

  // -------------------------------------------------------------------------
  // SITE CONFIG: launch offer, displayed prices, banner
  // -------------------------------------------------------------------------
  async function loadSiteConfig() {
    const panel = document.getElementById("admSitePanel");
    if (!panel) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/site-config");
      const c = res.config, set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v ?? ""; };
      document.getElementById("admOfferOn").checked = !!c.launch_offer.enabled;
      set("admOfferLabel", c.launch_offer.label); set("admOfferEnds", c.launch_offer.ends_on);
      set("admPxProM", c.prices.pro_monthly); set("admPxProA", c.prices.pro_annual);
      set("admPxEliteM", c.prices.elite_monthly); set("admPxEliteA", c.prices.elite_annual);
      document.getElementById("admBannerOn").checked = !!c.banner.enabled;
      set("admBannerText", c.banner.text); set("admBannerLink", c.banner.link);
      document.getElementById("admSiteStatus").textContent = res.public.offer_active ? "Visitors see: free during launch" : "Visitors see the prices below";
      panel.style.display = "";
    } catch (_) { panel.style.display = "none"; }
  }

  async function saveSiteConfig(e) {
    e.preventDefault();
    const n = (id) => Number(document.getElementById(id).value || 0);
    const body = {
      launch_offer: { enabled: document.getElementById("admOfferOn").checked, label: document.getElementById("admOfferLabel").value, ends_on: document.getElementById("admOfferEnds").value },
      prices: { pro_monthly: n("admPxProM"), pro_annual: n("admPxProA"), elite_monthly: n("admPxEliteM"), elite_annual: n("admPxEliteA") },
      banner: { enabled: document.getElementById("admBannerOn").checked, text: document.getElementById("admBannerText").value, link: document.getElementById("admBannerLink").value },
    };
    try {
      await FinGrowwAuth.request("/api/v2/admin/site-config", { method: "PUT", body: JSON.stringify(body) });
      try { sessionStorage.removeItem("fg_site_config_v1"); } catch (_) {}
      toast("Saved. The public pages update within about a minute.", "success");
      loadSiteConfig();
    } catch (err) { toast(err.message, "error"); }
  }

  // -------------------------------------------------------------------------
  // ACCESS: PLAN REQUESTS, COUPONS, PLAN GRANTS
  // -------------------------------------------------------------------------
  let cachedCoupons = [];

  async function loadRequests() {
    const body = document.getElementById("admRequestsBody");
    if (!body) return;
    try {
      const status = document.getElementById("admReqFilter")?.value ?? "pending";
      const res = await FinGrowwAuth.request("/api/v2/admin/plan-requests?status=" + encodeURIComponent(status));
      const rows = res.requests || [];
      const badge = document.getElementById("admBadgeRequests");
      if (badge && status === "pending") badge.textContent = rows.length;
      body.innerHTML = rows.map(r => `<tr>
        <td class="mono" style="font-size:11px;">${r.created_at ? new Date(r.created_at).toLocaleString() : "-"}</td>
        <td><strong>${esc(r.full_name || r.email)}</strong><div class="dk-sub">${esc(r.email)} • <span class="mono">${esc(r.user_id)}</span></div></td>
        <td class="mono">${esc(r.plan_code)}</td>
        <td style="max-width:240px;">${esc(r.note || "")}${r.review_note ? `<div class="dk-sub">Reply: ${esc(r.review_note)}</div>` : ""}</td>
        <td class="td-center"><span class="adm-badge ${r.status === "approved" ? "adm-badge-green" : r.status === "rejected" ? "adm-badge-red" : "adm-badge-staff"}">${esc(r.status)}</span></td>
        <td class="td-center">${r.status === "pending" ? `<button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:11px;color:var(--accent-green);" onclick="AdminController.reviewRequest(${ja(r.request_id)}, true)">Approve</button>
          <button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:11px;color:var(--accent-red);" onclick="AdminController.reviewRequest(${ja(r.request_id)}, false)">Reject</button>` : ""}</td>
      </tr>`).join("") || `<tr><td colspan="6" style="text-align:center;padding:20px;color:var(--text-dim);">Nothing here.</td></tr>`;
    } catch (_) { body.innerHTML = `<tr><td colspan="6" style="padding:16px;color:var(--text-dim);">Requests are visible to Admin and Super Admin.</td></tr>`; }
  }

  async function reviewRequest(id, approve) {
    let days = null, note = "";
    if (approve) {
      const d = prompt("How many days of access? (leave empty for no end date)", "30");
      if (d === null) return;
      if (d.trim()) { days = Number(d); if (!(days >= 1 && days <= 3650)) { toast("Days must be between 1 and 3650.", "error"); return; } }
    } else {
      note = prompt("Reason shown to the user (optional):") || "";
    }
    try {
      await FinGrowwAuth.request(`/api/v2/admin/plan-requests/${encodeURIComponent(id)}/review`, { method: "POST", body: JSON.stringify({ approve, days, note }) });
      toast(approve ? "Request approved. The plan is active." : "Request rejected.", "success");
      loadRequests();
    } catch (err) { toast(err.message, "error"); }
  }

  async function loadCoupons() {
    const body = document.getElementById("admCouponsBody");
    if (!body) return;
    try {
      cachedCoupons = (await FinGrowwAuth.request("/api/v2/admin/coupons")).coupons || [];
      body.innerHTML = cachedCoupons.map(c => `<tr>
        <td class="mono"><strong>${esc(c.code)}</strong>${c.note ? `<div class="dk-sub">${esc(c.note)}</div>` : ""}</td>
        <td>${esc(c.plan_code)} • ${c.days} day${c.days === 1 ? "" : "s"}</td>
        <td class="td-center mono">${c.used_count || 0}${c.max_uses ? ` / ${c.max_uses}` : " / ∞"}</td>
        <td class="mono" style="font-size:11px;">${esc(c.valid_until || "no end")}</td>
        <td class="td-center"><span class="adm-badge ${c.is_active === false ? "adm-badge-red" : "adm-badge-green"}">${c.is_active === false ? "OFF" : "ON"}</span></td>
        <td class="td-center"><div class="adm-action-row">
          <button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:11px;" onclick="AdminController.toggleCoupon(${ja(c.code)}, ${c.is_active === false})">${c.is_active === false ? "Turn on" : "Turn off"}</button>
          <button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:11px;" onclick="AdminController.openCouponModal(${ja(c.code)})"><i class="fa-solid fa-pen"></i></button>
          <button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteCoupon(${ja(c.code)})"><i class="fa-solid fa-trash"></i></button>
        </div></td></tr>`).join("") || `<tr><td colspan="6" style="text-align:center;padding:20px;color:var(--text-dim);">No coupons yet. Create one to give people time-limited access.</td></tr>`;
    } catch (_) { body.innerHTML = `<tr><td colspan="6" style="padding:16px;color:var(--text-dim);">Coupons are visible to Admin and Super Admin.</td></tr>`; }
  }

  async function openCouponModal(code = "") {
    if (!cachedPlans.length) { try { await loadPlans(); } catch (_) {} }
    const c = cachedCoupons.find(x => x.code === code);
    document.getElementById("admCouponTitle").textContent = c ? `Edit ${c.code}` : "New Coupon";
    document.getElementById("admCouponEdit").value = c ? c.code : "";
    const codeEl = document.getElementById("admCouponCode"); codeEl.value = c ? c.code : ""; codeEl.disabled = !!c;
    document.getElementById("admCouponPlan").innerHTML = cachedPlans.filter(p => p.plan_code !== "free" && p.is_active !== false).map(p => `<option value="${esc(p.plan_code)}">${esc(p.name)}</option>`).join("");
    if (c) document.getElementById("admCouponPlan").value = c.plan_code;
    document.getElementById("admCouponDays").value = c ? c.days : 30;
    document.getElementById("admCouponMax").value = c ? (c.max_uses || 0) : 0;
    document.getElementById("admCouponUntil").value = c ? (c.valid_until || "") : "";
    document.getElementById("admCouponNote").value = c ? (c.note || "") : "";
    document.getElementById("admCouponModal").classList.add("open");
  }

  async function submitCouponForm(e) {
    e.preventDefault();
    const edit = document.getElementById("admCouponEdit").value;
    const body = {
      plan_code: document.getElementById("admCouponPlan").value, days: Number(document.getElementById("admCouponDays").value),
      max_uses: Number(document.getElementById("admCouponMax").value || 0), valid_until: document.getElementById("admCouponUntil").value, note: document.getElementById("admCouponNote").value,
    };
    try {
      if (edit) await FinGrowwAuth.request("/api/v2/admin/coupons/" + encodeURIComponent(edit), { method: "PUT", body: JSON.stringify(body) });
      else await FinGrowwAuth.request("/api/v2/admin/coupons", { method: "POST", body: JSON.stringify({ ...body, code: document.getElementById("admCouponCode").value.trim() }) });
      toast("Coupon saved.", "success"); closeModal("admCouponModal"); loadCoupons();
    } catch (err) { toast(err.message, "error"); }
  }

  async function toggleCoupon(code, on) {
    try { await FinGrowwAuth.request("/api/v2/admin/coupons/" + encodeURIComponent(code), { method: "PUT", body: JSON.stringify({ is_active: on }) }); loadCoupons(); }
    catch (err) { toast(err.message, "error"); }
  }

  async function deleteCoupon(code) {
    if (!confirm(`Delete coupon ${code}? People who already used it keep their access.`)) return;
    try { await FinGrowwAuth.request("/api/v2/admin/coupons/" + encodeURIComponent(code), { method: "DELETE" }); loadCoupons(); }
    catch (err) { toast(err.message, "error"); }
  }

  async function grantPlan(uid) {
    const plan = document.getElementById("admGrantPlan").value;
    const daysRaw = document.getElementById("admGrantDays").value.trim();
    const reason = document.getElementById("admGrantReason").value.trim();
    if (reason.length < 3) { toast("Add a short reason for the audit trail.", "error"); return; }
    try {
      await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}/subscription`, { method: "PUT", body: JSON.stringify({ plan_code: plan, reason, days: daysRaw ? Number(daysRaw) : null }) });
      toast(daysRaw ? `Plan set for ${daysRaw} days.` : "Plan set with no end date.", "success");
      inspectUser(uid); loadUsers(currentPage);
    } catch (err) { toast(err.message, "error"); }
  }

  // -------------------------------------------------------------------------
  // ROLES & PERMISSIONS (Super Admin)
  // -------------------------------------------------------------------------
  let cachedRoles = [];
  let permCatalog = {};

  async function loadRoles() {
    const grid = document.getElementById("admRolesGrid");
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/roles");
      cachedRoles = res.roles || [];
      permCatalog = res.catalog || {};
      fillRoleSelect();
      if (!grid) return;
      const superUser = isSuperAdmin();
      grid.innerHTML = cachedRoles.map(r => `
        <div class="adm-plan-card">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
              <strong style="color:var(--text-main);font-size:14.5px;">${esc(r.label)}</strong>
              <span class="adm-badge ${r.is_locked ? 'adm-badge-super' : r.is_custom ? 'adm-badge-green' : 'adm-badge-staff'}">${r.is_locked ? 'LOCKED' : r.is_custom ? 'CUSTOM' : r.customized ? 'EDITED' : 'BUILT-IN'}</span>
            </div>
            <div class="mono" style="font-size:11px;color:var(--text-dim);margin-bottom:6px;">${esc(r.role)} • ${r.user_count} user${r.user_count === 1 ? '' : 's'}</div>
            ${r.description ? `<div style="font-size:12px;color:var(--text-muted);margin-bottom:8px;">${esc(r.description)}</div>` : ''}
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              ${r.permissions.map(p => `<span class="mono" style="font-size:10.5px;padding:2px 6px;border-radius:6px;background:var(--bg-surface);border:1px solid var(--border-subtle);color:var(--text-muted);" title="${esc(permCatalog[p] || 'Full access')}">${esc(p)}</span>`).join("")}
            </div>
          </div>
          <div style="display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;">
            ${superUser && !r.is_locked ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;" onclick="AdminController.openRoleModal(${ja(r.role)})"><i class="fa-solid fa-pen"></i> Edit</button>` : ''}
            ${superUser && !r.is_locked && !r.is_custom && r.customized ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;" onclick="AdminController.resetRole(${ja(r.role)})">Reset</button>` : ''}
            ${superUser && r.is_custom ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteRole(${ja(r.role)})"><i class="fa-solid fa-trash"></i></button>` : ''}
          </div>
        </div>`).join("");
    } catch (_) {
      if (grid) grid.innerHTML = `<div style="color:var(--text-dim);font-size:12px;">Roles are visible to Admin and Super Admin only.</div>`;
    }
  }

  // The role dropdown in the user form follows the real role list, so a new role is assignable straight away.
  function fillRoleSelect() {
    const sel = document.getElementById("admInpRole");
    if (!cachedRoles.length) return;
    const keep = sel ? sel.value : "";
    const superUser = isSuperAdmin();
    if (sel) sel.innerHTML = cachedRoles.map(r => {
      const heavy = r.role === "super_admin" || r.role === "admin";
      return `<option value="${esc(r.role)}"${heavy && !superUser ? " disabled" : ""}>${esc(r.label)}${heavy && !superUser ? " (Super Admin only)" : ""}</option>`;
    }).join("");
    if (sel && keep && cachedRoles.some(r => r.role === keep)) sel.value = keep;
    const flt = document.getElementById("admRoleFilter");
    if (flt) {
      const cur = flt.value;
      flt.innerHTML = `<option value="">All Roles</option>` + cachedRoles.map(r => `<option value="${esc(r.role)}">${esc(r.label)}</option>`).join("");
      flt.value = cachedRoles.some(r => r.role === cur) ? cur : "";
    }
  }

  function openRoleModal(key = "") {
    const r = cachedRoles.find(x => x.role === key);
    document.getElementById("admRoleModalTitle").textContent = r ? `Edit Role: ${r.label}` : "Create Role";
    document.getElementById("admRoleEditKey").value = r ? r.role : "";
    const keyEl = document.getElementById("admRoleKey");
    keyEl.value = r ? r.role : "";
    keyEl.disabled = !!r;
    document.getElementById("admRoleLabel").value = r ? r.label : "";
    document.getElementById("admRoleDesc").value = r ? (r.description || "") : "";
    const have = new Set(r ? r.permissions : []);
    document.getElementById("admRolePerms").innerHTML = Object.entries(permCatalog).map(([p, d]) => `
      <label class="adm-check-row"><input type="checkbox" value="${esc(p)}" ${have.has(p) ? "checked" : ""}>
        <span><span class="mono">${esc(p)}</span> <span style="color:var(--text-dim);font-size:11.5px;">${esc(d)}</span></span></label>`).join("");
    document.getElementById("admRoleModal").classList.add("open");
  }

  async function submitRoleForm(e) {
    e.preventDefault();
    const editKey = document.getElementById("admRoleEditKey").value;
    const perms = [...document.querySelectorAll("#admRolePerms input:checked")].map(i => i.value);
    const body = {
      label: document.getElementById("admRoleLabel").value.trim() || null,
      description: document.getElementById("admRoleDesc").value.trim() || null,
      permissions: perms,
    };
    try {
      if (editKey) {
        await FinGrowwAuth.request("/api/v2/admin/roles/" + encodeURIComponent(editKey), { method: "PUT", body: JSON.stringify(body) });
        toast("Role updated. It takes effect within about 15 seconds.", "success");
      } else {
        body.role = document.getElementById("admRoleKey").value.trim().toLowerCase();
        await FinGrowwAuth.request("/api/v2/admin/roles", { method: "POST", body: JSON.stringify(body) });
        toast("Role created.", "success");
      }
      closeModal("admRoleModal");
      await loadRoles();
      loadRbacMatrix();
    } catch (err) { toast(err.message, "error"); }
  }

  async function deleteRole(key) {
    if (!confirm(`Delete the role '${key}'? This cannot be undone.`)) return;
    try {
      await FinGrowwAuth.request("/api/v2/admin/roles/" + encodeURIComponent(key), { method: "DELETE" });
      toast("Role deleted.", "success");
      await loadRoles();
      loadRbacMatrix();
    } catch (err) { toast(err.message, "error"); }
  }

  async function resetRole(key) {
    if (!confirm(`Reset '${key}' to its built-in permissions?`)) return;
    try {
      await FinGrowwAuth.request("/api/v2/admin/roles/" + encodeURIComponent(key) + "/reset", { method: "POST" });
      toast("Role reset to built-in permissions.", "success");
      await loadRoles();
      loadRbacMatrix();
    } catch (err) { toast(err.message, "error"); }
  }

  // -------------------------------------------------------------------------
  // FEATURE FLAGS FULL CRUD
  // -------------------------------------------------------------------------
  async function loadFeatureFlags() {
    const box = document.getElementById("admFlagsList");
    if (!box) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/feature-flags");
      cachedFlags = res.flags || [];
      if (!cachedFlags.length) {
        box.innerHTML = `<div style="color:var(--text-dim);font-size:12px;">No feature flags configured.</div>`;
        return;
      }
      const isSuper = isSuperAdmin();
      box.innerHTML = cachedFlags.map(f => `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:8px;margin-bottom:8px;flex-wrap:wrap;">
          <div>
            <strong class="mono" style="font-size:12.5px;color:var(--text-main);">${esc(f.key)}</strong>
            <div style="font-size:11px;color:var(--text-dim);">${esc(f.description || '')}</div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;">
            <button type="button" class="btn btn-sm ${f.enabled ? 'btn-launch' : 'btn-outline'}" style="padding:4px 12px;font-size:11px;" onclick="AdminController.toggleFlag(${ja(f.key)}, ${!f.enabled})">
              ${f.enabled ? 'ENABLED' : 'DISABLED'}
            </button>
            <button type="button" class="btn btn-sm btn-outline" style="padding:4px 8px;font-size:11px;" onclick="AdminController.openFlagModal(${ja(f.key)})" title="Edit Flag"><i class="fa-solid fa-pen"></i></button>
            ${isSuper ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 8px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteFlag(${ja(f.key)})" title="Delete Flag"><i class="fa-solid fa-trash"></i></button>` : ''}
          </div>
        </div>
      `).join("");
    } catch (_) {
      box.innerHTML = `<div style="color:var(--text-dim);font-size:12px;">Feature flag controls require Admin or Super Admin role.</div>`;
    }
  }

  function openFlagModal(editKey = "") {
    const existing = cachedFlags.find(f => f.key === editKey);
    document.getElementById("admFlagModalTitle").textContent = existing ? `Edit Flag: ${existing.key}` : "Create Feature Flag";
    document.getElementById("admFlagEditKey").value = existing ? existing.key : "";
    const keyEl = document.getElementById("admFlagKey");
    keyEl.value = existing ? existing.key : "";
    keyEl.disabled = !!existing;
    document.getElementById("admFlagDesc").value = existing ? (existing.description || "") : "";
    document.getElementById("admFlagEnabled").checked = existing ? !!existing.enabled : true;
    document.getElementById("admFlagModal").classList.add("open");
  }

  async function submitFlagForm(e) {
    e.preventDefault();
    const editKey = document.getElementById("admFlagEditKey").value.trim();
    const key = document.getElementById("admFlagKey").value.trim();
    const description = document.getElementById("admFlagDesc").value.trim();
    const enabled = document.getElementById("admFlagEnabled").checked;
    try {
      if (editKey) {
        await FinGrowwAuth.request(`/api/v2/admin/feature-flags/${encodeURIComponent(editKey)}`, {
          method: "PUT",
          body: JSON.stringify({ enabled, description }),
        });
        toast(`Feature flag '${editKey}' updated!`);
      } else {
        await FinGrowwAuth.request("/api/v2/admin/feature-flags", {
          method: "POST",
          body: JSON.stringify({ key, enabled, description }),
        });
        toast(`Feature flag '${key}' created!`);
      }
      closeModal("admFlagModal");
      await Promise.all([loadFeatureFlags(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function toggleFlag(key, enabled) {
    try {
      await FinGrowwAuth.request(`/api/v2/admin/feature-flags/${encodeURIComponent(key)}`, {
        method: "PUT",
        body: JSON.stringify({ enabled }),
      });
      await Promise.all([loadFeatureFlags(), loadAuditLogs()]);
      toast(`Flag '${key}' ${enabled ? 'enabled' : 'disabled'}!`);
    } catch (err) {
      alert(err.message);
    }
  }

  async function deleteFlag(key) {
    if (!confirm(`Delete feature flag '${key}'?`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/feature-flags/${encodeURIComponent(key)}`, { method: "DELETE" });
      toast(`Flag '${key}' deleted.`);
      await Promise.all([loadFeatureFlags(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // USERS & ADMINS FULL CRUD + PAGINATION
  // -------------------------------------------------------------------------
  // Saved views for the Users tab (search + role + status), kept in this browser
  const VIEWS_KEY = "fg_adm_views_users";
  function readViews() { try { return JSON.parse(localStorage.getItem(VIEWS_KEY) || "{}") || {}; } catch (_) { return {}; } }
  function paintViews(selected) {
    const sel = document.getElementById("admUserViews"); if (!sel) return;
    const v = readViews();
    sel.innerHTML = '<option value="">Saved views</option>' + Object.keys(v).map(n => `<option value="${esc(n)}"${n === selected ? " selected" : ""}>${esc(n)}</option>`).join("");
  }
  function saveUserView() {
    const name = (window.prompt("Name for this view (search, role and status are saved):") || "").trim().slice(0, 40);
    if (!name) return;
    const v = readViews();
    v[name] = { search: document.getElementById("admUserSearch")?.value || "", role: document.getElementById("admRoleFilter")?.value || "", status: document.getElementById("admStatusFilter")?.value || "" };
    localStorage.setItem(VIEWS_KEY, JSON.stringify(v));
    paintViews(name); toast(`View '${name}' saved.`, "success");
  }
  function applyUserView(name) {
    const v = readViews()[name]; if (!v) return;
    document.getElementById("admUserSearch").value = v.search || "";
    document.getElementById("admRoleFilter").value = v.role || "";
    document.getElementById("admStatusFilter").value = v.status || "";
    loadUsers(1);
  }
  function deleteUserView() {
    const sel = document.getElementById("admUserViews"); const name = sel && sel.value;
    if (!name) { toast("Pick a saved view first.", "error"); return; }
    const v = readViews(); delete v[name]; localStorage.setItem(VIEWS_KEY, JSON.stringify(v)); paintViews(""); toast(`View '${name}' deleted.`, "success");
  }
  document.addEventListener("DOMContentLoaded", () => paintViews(""));

  async function loadUsers(page = 1) {
    currentPage = Math.max(1, page);
    const pageSize = usersPageSize;
    const search = encodeURIComponent(document.getElementById("admUserSearch")?.value || "");
    const role = encodeURIComponent(document.getElementById("admRoleFilter")?.value || "");
    const status = encodeURIComponent(document.getElementById("admStatusFilter")?.value || "");
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/users?search=${search}&role=${role}&status=${status}&page=${currentPage}&page_size=${pageSize}&sort=${usersSort.key}&dir=${usersSort.dir}`);
      const tbody = document.getElementById("admUsersTableBody");
      if (!tbody) return;
      cachedUsers = res.users || [];
      const total = Number(res.total ?? cachedUsers.length);
      totalPages = Math.max(1, Math.ceil(total / pageSize));

      const badgeEl = document.getElementById("admBadgeUsers");
      if (badgeEl && !search && !role && !status) badgeEl.textContent = total;

      const infoEl = document.getElementById("admUsersPageInfo");
      const indEl = document.getElementById("admUsersPageInd");
      const prevBtn = document.getElementById("admUsersPrevBtn");
      const nextBtn = document.getElementById("admUsersNextBtn");
      const szEl = document.getElementById("admUsersSize");
      if (szEl && Number(szEl.value) !== usersPageSize) szEl.value = String(usersPageSize);
      const fromN = total ? (currentPage - 1) * pageSize + 1 : 0;
      if (infoEl) infoEl.textContent = `Showing ${fromN}-${fromN + cachedUsers.length - (total ? 1 : 0)} of ${total} user(s)`;
      if (indEl) indEl.textContent = `${currentPage} / ${totalPages}`;
      if (prevBtn) prevBtn.disabled = currentPage <= 1;
      if (nextBtn) nextBtn.disabled = currentPage >= totalPages;

      if (!cachedUsers.length) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;padding:24px;color:var(--text-dim);">No users match your filters.</td></tr>`;
        return;
      }

      const superUser = isSuperAdmin();
      const canWrite = ["super_admin", "admin"].includes(actorRole());
      tbody.innerHTML = cachedUsers.map(u => {
        const isSusp = u.account_status === "suspended" || u.account_status === "banned";
        const isPending = u.account_status === "pending";
        const isSelf = currentActor && u.user_id === currentActor.user_id;
        const uRole = (u.role || "trader").toLowerCase();
        const canDelete = !isSelf && (superUser || (canWrite && !["super_admin", "admin"].includes(uRole)));
        const canEdit = superUser || (canWrite && uRole !== "super_admin");
        const canSuspend = !isSelf && canWrite && (superUser || uRole !== "super_admin");

        const roleCls =
          uRole === "super_admin" ? "adm-badge-super"
            : uRole === "admin" ? "adm-badge-admin"
              : ["support", "analyst", "content_manager"].includes(uRole) ? "adm-badge-staff"
                : "adm-badge-trader";

        return `
          <tr>
            <td><input type="checkbox" class="adm-rowsel" value="${esc(u.user_id)}" aria-label="Select ${esc(u.email)}" ${selectedUsers.has(u.user_id) ? "checked" : ""} ${isSelf ? "disabled" : ""} onchange="AdminController.toggleSelect(this.value, this.checked)"></td>
            <td>
              <strong style="color:var(--text-main);">${esc(u.full_name)}</strong>
              ${isSelf ? '<span class="adm-badge adm-badge-staff" style="margin-left:6px;">YOU</span>' : ''}
              <div style="font-size:11px;color:var(--text-dim);">${esc(u.email)} • <span class="mono">${esc(u.user_id)}</span></div>
              <div style="font-size:11px;color:var(--accent-blue);margin-top:2px;">
                <i class="fa-solid fa-id-badge"></i> Trading Profile: <strong>${esc(u.trading_profile_name || u.full_name)}</strong>
                ${u.mobile_number ? `• ${esc(u.mobile_number)}` : ''}
              </div>
            </td>
            <td class="td-center"><span class="adm-badge ${roleCls}">${esc(uRole)}</span></td>
            <td class="td-center">
              ${u.is_online
                ? `<span class="adm-online-pill"><span class="fg-live-dot"></span> ONLINE (${u.active_sessions_count || 1})</span>`
                : `<span class="adm-offline-pill">OFFLINE</span>`}
            </td>
            <td class="td-center mono" style="font-size:11.5px;">
              <div>${esc(u.subscription_plan)}</div>
              <div style="color:var(--accent-green);">₹${Number(u.paper_balance ?? 100000).toLocaleString("en-IN")}</div>
            </td>
            <td class="td-center">
              <span class="adm-badge ${isSusp ? 'adm-badge-red' : isPending ? 'adm-badge-staff' : 'adm-badge-green'}">${esc(u.account_status)}</span>
            </td>
            <td class="td-center">
              <div class="adm-action-row">
                <button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;" onclick="AdminController.inspectUser(${ja(u.user_id)})" title="Inspect details"><i class="fa-solid fa-eye"></i></button>
                ${canEdit ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:var(--accent-blue);" onclick="AdminController.openEditModal(${ja(u.user_id)})" title="Edit user"><i class="fa-solid fa-pen"></i> Edit</button>` : ''}
                ${canSuspend && isPending ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:var(--accent-green);" onclick="AdminController.setStatus(${ja(u.user_id)}, 'active')"><i class="fa-solid fa-check"></i> Approve</button>` : ''}
                ${canSuspend && !isPending ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:${isSusp ? 'var(--accent-green)' : 'var(--accent-gold)'};" onclick="AdminController.setStatus(${ja(u.user_id)}, '${isSusp ? 'active' : 'suspended'}')">${isSusp ? 'Activate' : 'Suspend'}</button>` : ''}
                ${canDelete ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteUser(${ja(u.user_id)}, ${ja(u.email)})" title="Delete user"><i class="fa-solid fa-trash"></i></button>` : ''}
              </div>
            </td>
          </tr>
        `;
      }).join("");
      refreshBulkBar();
    } catch (err) {
      console.error("Admin users error:", err);
    }
  }

  // -------------------------------------------------------------------------
  // SORTING, BULK ACTIONS AND CSV EXPORT (users)
  // -------------------------------------------------------------------------
  const selectedUsers = new Set();
  const usersSort = { key: "registered_at", dir: "desc" };

  function sortUsers(key) {
    usersSort.dir = usersSort.key === key && usersSort.dir === "asc" ? "desc" : "asc";
    usersSort.key = key;
    document.querySelectorAll(".adm-sort").forEach(b => { if (b.dataset.sort === key) b.dataset.dir = usersSort.dir; else delete b.dataset.dir; });
    loadUsers(1);
  }

  function refreshBulkBar() {
    const bar = document.getElementById("admBulkBar");
    if (!bar) return;
    const n = selectedUsers.size;
    bar.style.display = n ? "flex" : "none";
    document.getElementById("admBulkCount").textContent = `${n} selected`;
    const all = document.getElementById("admSelectAll");
    const boxes = [...document.querySelectorAll(".adm-rowsel:not(:disabled)")];
    if (all) all.checked = boxes.length > 0 && boxes.every(b => b.checked);
    const roleSel = document.getElementById("admBulkRole");
    if (roleSel && !roleSel.options.length) {
      roleSel.innerHTML = (cachedRoles.length ? cachedRoles : [{ role: "trader", label: "Trader" }]).map(r => `<option value="${esc(r.role)}">${esc(r.label)}</option>`).join("");
    }
    const planSel = document.getElementById("admBulkPlan");
    if (planSel && !planSel.options.length) {
      planSel.innerHTML = (cachedPlans.length ? cachedPlans : [{ plan_code: "free", name: "Free" }]).map(p => `<option value="${esc(p.plan_code)}">${esc(p.name)}</option>`).join("");
    }
    const delBtn = document.getElementById("admBulkDelete");
    if (delBtn) delBtn.style.display = ["super_admin", "admin"].includes(actorRole()) ? "" : "none";
    const roleBtn = document.getElementById("admBulkRoleBtn");
    if (roleBtn) { roleBtn.style.display = isSuperAdmin() ? "" : "none"; roleSel.style.display = isSuperAdmin() ? "" : "none"; }
  }

  function toggleSelect(uid, on) { if (on) selectedUsers.add(uid); else selectedUsers.delete(uid); refreshBulkBar(); }
  function toggleSelectAll(on) {
    document.querySelectorAll(".adm-rowsel:not(:disabled)").forEach(b => { b.checked = on; if (on) selectedUsers.add(b.value); else selectedUsers.delete(b.value); });
    refreshBulkBar();
  }
  function clearSelection() { selectedUsers.clear(); document.querySelectorAll(".adm-rowsel").forEach(b => { b.checked = false; }); refreshBulkBar(); }

  async function bulkAction(action) {
    const ids = [...selectedUsers];
    if (!ids.length) return;
    let value = "", reason = "";
    if (action === "set_role") value = document.getElementById("admBulkRole").value;
    if (action === "set_plan") value = document.getElementById("admBulkPlan").value;
    if (action === "suspend") {
      reason = prompt(`Reason for suspending ${ids.length} user(s) (at least 5 characters):`) || "";
      if (reason.trim().length < 5) { toast("A reason of at least 5 characters is required.", "error"); return; }
    }
    const label = { suspend: "Suspend", activate: "Activate", set_role: `Set role '${value}' for`, set_plan: `Set plan '${value}' for`, delete: "PERMANENTLY DELETE" }[action];
    if (action === "delete" ? !askDangerous(`Delete ${ids.length} user(s). This cannot be undone.`, "DELETE") : !confirm(`${label} ${ids.length} user(s)?`)) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/users/bulk" + (action === "delete" ? reasonQS() : ""), { method: "POST", body: JSON.stringify({ user_ids: ids, action, value, reason }) });
      if (res && res.approval_required) { toast("Sent for Super Admin approval. Nothing was changed yet.", "success"); selectedUsers.clear(); refreshBulkBar(); loadApprovals(); loadHome(); return; }
      const failed = (res.results || []).filter(r => !r.ok);
      toast(`${res.succeeded} of ${res.requested} done.` + (failed.length ? ` ${failed.length} skipped: ${failed.slice(0, 3).map(f => `${f.user_id} (${f.error})`).join("; ")}` : ""), failed.length ? "error" : "success");
      selectedUsers.clear();
      await loadUsers(currentPage);
    } catch (err) { toast(err.message, "error"); }
  }

  async function exportUsersCsv() {
    const q = (id) => encodeURIComponent(document.getElementById(id)?.value || "");
    try {
      const resp = await fetch(`${FinGrowwAuth.getApiBase ? FinGrowwAuth.getApiBase() : ""}/api/v2/admin/users/export.csv?search=${q("admUserSearch")}&role=${q("admRoleFilter")}&status=${q("admStatusFilter")}&sort=${usersSort.key}&dir=${usersSort.dir}`,
        { headers: { Authorization: `Bearer ${FinGrowwAuth.getAccessToken()}` } });
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const url = URL.createObjectURL(await resp.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: "fingroww-users.csv" });
      document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
    } catch (err) { toast(err.message, "error"); }
  }

  function changeUsersPage(delta) {
    const next = currentPage + delta;
    if (next >= 1 && next <= totalPages) loadUsers(next);
  }

  function populateUserPlanOptions(selectedCode = "free") {
    const sel = document.getElementById("admInpPlan");
    if (!sel) return;
    if (cachedPlans.length) {
      sel.innerHTML = cachedPlans.map(p => `<option value="${esc(p.plan_code)}">${esc(p.name)} (₹${Number(p.price_inr || 0).toLocaleString("en-IN")})</option>`).join("");
    }
    if (selectedCode && [...sel.options].some(o => o.value === selectedCode)) {
      sel.value = selectedCode;
    }
  }

  function openCreateModal() {
    document.getElementById("admModalTitle").textContent = "Create New User / Admin";
    document.getElementById("admEditUserId").value = "";
    document.getElementById("admInpFullName").value = "";
    document.getElementById("admInpEmail").value = "";
    document.getElementById("admInpEmail").disabled = false;
    document.getElementById("admInpUsername").value = "";
    document.getElementById("admInpTradingProfile").value = "";
    document.getElementById("admInpMobile").value = "";
    document.getElementById("admInpPassword").value = "";
    document.getElementById("admInpPassword").required = true;
    document.getElementById("admLblPassword").textContent = "Password (min 8 chars, letters + numbers) *";
    document.getElementById("admInpRole").value = "trader";
    populateUserPlanOptions("free");
    document.getElementById("admStatusWrap").style.display = "none";
    document.getElementById("admCapitalWrap").style.display = "block";
    document.getElementById("admInpCapital").value = "100000";
    document.getElementById("admInpVerified").checked = true;
    document.getElementById("admFormError").style.display = "none";
    document.getElementById("admSubmitBtn").textContent = "Create User Account";
    document.getElementById("admUserModal").classList.add("open");
  }

  function openEditModal(uid) {
    const u = cachedUsers.find(x => x.user_id === uid);
    if (!u) return;
    document.getElementById("admModalTitle").textContent = `Edit User: ${u.full_name}`;
    document.getElementById("admEditUserId").value = u.user_id;
    document.getElementById("admInpFullName").value = u.full_name || "";
    document.getElementById("admInpEmail").value = u.email || "";
    document.getElementById("admInpEmail").disabled = true;
    document.getElementById("admInpUsername").value = u.username || "";
    document.getElementById("admInpTradingProfile").value = u.trading_profile_name || u.full_name || "";
    document.getElementById("admInpMobile").value = u.mobile_number || "";
    document.getElementById("admInpPassword").value = "";
    document.getElementById("admInpPassword").required = false;
    document.getElementById("admLblPassword").textContent = "Reset Password (leave blank to keep unchanged)";
    document.getElementById("admInpRole").value = u.role || "trader";
    populateUserPlanOptions(u.subscription_plan || "free");
    document.getElementById("admStatusWrap").style.display = "block";
    document.getElementById("admInpStatus").value = u.account_status || "active";
    document.getElementById("admCapitalWrap").style.display = "block";
    document.getElementById("admInpCapital").value = Number(u.paper_capital ?? 100000);
    document.getElementById("admInpVerified").checked = Boolean(u.is_email_verified);
    document.getElementById("admFormError").style.display = "none";
    document.getElementById("admSubmitBtn").textContent = "Save Changes";
    document.getElementById("admUserModal").classList.add("open");
  }

  async function submitUserForm(e) {
    e.preventDefault();
    const errBox = document.getElementById("admFormError");
    errBox.style.display = "none";

    const editId = document.getElementById("admEditUserId").value.trim();
    const fullName = document.getElementById("admInpFullName").value.trim();
    const email = document.getElementById("admInpEmail").value.trim();
    const username = document.getElementById("admInpUsername").value.trim();
    const tradingProfile = document.getElementById("admInpTradingProfile").value.trim();
    const mobile = document.getElementById("admInpMobile").value.trim();
    const pw = document.getElementById("admInpPassword").value;
    const role = document.getElementById("admInpRole").value;
    const plan = document.getElementById("admInpPlan").value;
    const capital = Number(document.getElementById("admInpCapital").value || 100000);
    const verified = document.getElementById("admInpVerified").checked;

    try {
      if (!editId) {
        const payload = {
          full_name: fullName,
          email,
          password: pw,
          role,
          subscription_plan: plan,
          virtual_capital: capital,
          is_email_verified: verified,
        };
        if (username) payload.username = username;
        if (tradingProfile) payload.trading_profile_name = tradingProfile;
        if (mobile) payload.mobile_number = mobile;
        await FinGrowwAuth.request("/api/v2/admin/users", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        toast(`Created user ${email} (${role})!`);
      } else {
        const payload = {
          full_name: fullName,
          subscription_plan: plan,
          account_status: document.getElementById("admInpStatus").value,
          virtual_capital: capital,
          is_email_verified: verified,
          mobile_number: mobile,
        };
        const target = cachedUsers.find(x => x.user_id === editId);
        if (isSuperAdmin() || (target && target.role === role)) {
          payload.role = role;
        }
        if (username) payload.username = username;
        if (tradingProfile) payload.trading_profile_name = tradingProfile;
        if (pw.trim()) payload.new_password = pw;
        await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        toast(`Updated user ${fullName}!`);
      }
      closeModal("admUserModal");
      await Promise.all([loadUsers(currentPage), loadSessions(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      errBox.textContent = err.message || "Operation failed.";
      errBox.style.display = "block";
    }
  }

  async function deleteUser(uid, email) {
    if (!askDangerous(`PERMANENTLY DELETE user ${email} (${uid}) and all their paper accounts and sessions. This cannot be undone.`, String(email || uid))) return;
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}${reasonQS()}`, { method: "DELETE" });
      if (res && res.approval_required) { toast("Sent for Super Admin approval. Nothing was changed yet.", "success"); loadApprovals(); loadHome(); return; }
      toast(`Deleted user ${email}.`);
      await Promise.all([loadUsers(currentPage), loadSessions(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function inspectUser(uid) {
    const modal = document.getElementById("admInspectModal");
    const body = document.getElementById("admInspectBody");
    modal.classList.add("open");
    body.innerHTML = `<div style="padding:20px;text-align:center;">Loading user portfolio &amp; session telemetry...</div>`;
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}`);
      const u = res.user;
      const pas = res.paper_accounts || [];
      const hist = res.login_history || [];
      body.innerHTML = `
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:10px;padding:14px;margin-bottom:14px;">
          <div><strong>Full Name:</strong> ${esc(u.full_name)}</div>
          <div><strong>User ID:</strong> <span class="mono">${esc(u.user_id)}</span></div>
          <div><strong>Email:</strong> ${esc(u.email)}</div>
          <div><strong>Username:</strong> @${esc(u.username)}</div>
          <div><strong>Role:</strong> <span class="adm-badge adm-badge-admin">${esc(u.role)}</span></div>
          <div><strong>Plan:</strong> ${esc(u.subscription_plan)}</div>
          <div><strong>Trading Profile:</strong> <strong style="color:var(--accent-blue);">${esc(u.trading_profile_name)}</strong></div>
          <div><strong>Two-step verification:</strong> ${u.mfa_enabled ? 'On' : 'Off'}
            ${u.mfa_enabled && ['super_admin', 'admin'].includes(String(actorRole() || '').toLowerCase()) ? `<button type="button" class="btn btn-sm btn-outline" style="padding:2px 8px;font-size:10.5px;margin-left:6px;color:var(--accent-red);" onclick="AdminController.resetMfa(${ja(u.user_id)})">Reset 2FA</button>` : ''}
          </div>
          <div><strong>Active Sessions:</strong> ${res.active_sessions ?? 0}
            ${(res.active_sessions ?? 0) > 0 ? `<button type="button" class="btn btn-sm btn-outline" style="padding:2px 8px;font-size:10.5px;margin-left:6px;color:var(--accent-red);" onclick="AdminController.revokeAllUserSessions(${ja(u.user_id)})">Revoke All</button>` : ''}
          </div>
        </div>
        ${["super_admin", "admin"].includes(actorRole()) ? `
        <h4 style="color:var(--text-main);font-size:13px;margin:10px 0 6px;">Give plan access${u.subscription_expires_at ? ` <span class="dk-sub">(current plan ends ${esc(new Date(u.subscription_expires_at).toLocaleDateString())})</span>` : ""}</h4>
        <div style="display:grid;grid-template-columns:1.2fr .7fr 1.6fr auto;gap:8px;align-items:center;margin-bottom:12px;">
          <select id="admGrantPlan" aria-label="Plan to give">${cachedPlans.map(p => `<option value="${esc(p.plan_code)}"${p.plan_code === u.subscription_plan ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
          <input type="number" id="admGrantDays" min="1" max="3650" placeholder="Days" aria-label="Days of access, empty for no end">
          <input type="text" id="admGrantReason" maxlength="300" placeholder="Reason (audit trail)" aria-label="Reason">
          <button type="button" class="btn btn-sm btn-launch" onclick="AdminController.grantPlan(${ja(u.user_id)})">Apply</button>
        </div>` : ""}
        <h4 style="color:var(--text-main);font-size:13px;margin:10px 0 6px;">Paper Trading Accounts (${pas.length})</h4>
        ${pas.map(pa => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 12px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:8px;margin-bottom:6px;flex-wrap:wrap;">
            <span><strong>${esc(pa.name)}</strong> (${esc(pa.account_id)})</span>
            <span class="mono" style="color:var(--accent-green);">Avail: ₹${Number(pa.available_balance || 0).toLocaleString("en-IN")} / Cap: ₹${Number(pa.virtual_capital || 0).toLocaleString("en-IN")}</span>
            <button type="button" class="btn btn-sm btn-outline" style="padding:3px 9px;font-size:10.5px;" onclick="AdminController.promptPaperReset(${ja(pa.account_id)}, ${Number(pa.virtual_capital || 100000)}, ${ja(u.user_id)})">Adjust / Reset</button>
          </div>
        `).join("") || '<div style="color:var(--text-dim);">None provisioned yet.</div>'}
        <h4 style="color:var(--text-main);font-size:13px;margin:12px 0 6px;">Recent Login Events</h4>
        ${hist.slice(0, 5).map(h => `
          <div style="display:flex;justify-content:space-between;padding:6px 10px;background:var(--bg-surface);border-radius:6px;margin-bottom:4px;font-size:11.5px;">
            <span class="${h.status === 'SUCCESS' ? 'up' : 'down'}">${esc(h.status)}</span>
            <span class="mono">${esc(h.ip_address)}</span>
            <span>${h.logged_in_at ? new Date(h.logged_in_at).toLocaleString() : '-'}</span>
          </div>
        `).join("") || '<div style="color:var(--text-dim);">No login history yet.</div>'}
      `;
    } catch (err) {
      body.innerHTML = `<div style="color:var(--accent-red);padding:12px;">${esc(err.message)}</div>`;
    }
  }

  async function promptPaperReset(accountId, currentCap, uid) {
    const valStr = prompt(`Enter new Paper Capital (₹) for ${accountId} (leave same to reset open positions & balance):`, String(currentCap));
    if (valStr === null) return;
    const cap = Number(valStr);
    if (!Number.isFinite(cap) || cap < 1000) return alert("Enter a valid capital >= ₹1,000.");
    const resetPos = confirm("Also clear open paper positions for this account?");
    try {
      await FinGrowwAuth.request(`/api/v2/admin/paper-accounts/${encodeURIComponent(accountId)}`, {
        method: "PUT",
        body: JSON.stringify({ virtual_capital: cap, available_balance: cap, reset_positions: resetPos }),
      });
      toast(`Paper account ${accountId} updated to ₹${cap.toLocaleString("en-IN")}.`);
      await Promise.all([inspectUser(uid), loadUsers(currentPage), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function setStatus(uid, newStatus) {
    if (!confirm(`Change user ${uid} status to ${newStatus.toUpperCase()}?`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}/status`, {
        method: "PUT",
        body: JSON.stringify({ account_status: newStatus, reason: "Updated via /admin" }),
      });
      toast(`User ${uid} marked ${newStatus}.`);
      await Promise.all([loadUsers(currentPage), loadSessions(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // SESSIONS
  // -------------------------------------------------------------------------
  async function loadSessions() {
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/sessions");
      const sessions = res.sessions || [];
      const badge = document.getElementById("admBadgeOnline");
      if (badge) badge.textContent = res.logged_in_users_count ?? sessions.length;

      const summaryEl = document.getElementById("admSessionsSummary");
      if (summaryEl) {
        summaryEl.textContent = `${res.logged_in_users_count || 0} logged-in user(s) across ${res.active_sessions_count || 0} active JWT session(s).`;
      }

      const tbody = document.getElementById("admSessionsTableBody");
      if (!tbody) return;
      if (!sessions.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-dim);">No active logged-in sessions found.</td></tr>`;
        return;
      }

      tbody.innerHTML = sessions.map(s => {
        const isCurrent = currentActor && s.user_id === currentActor.user_id;
        return `
          <tr>
            <td>
              <strong style="color:var(--text-main);">${esc(s.full_name)}</strong>
              ${isCurrent ? '<span class="adm-badge adm-badge-green" style="margin-left:4px;">CURRENT</span>' : ''}
              <div style="font-size:11px;color:var(--text-dim);">${esc(s.email)} • <span class="mono">${esc(s.session_id)}</span></div>
            </td>
            <td class="td-center mono" style="font-size:12px;color:var(--accent-blue);">${esc(s.trading_profile_name || s.username)}</td>
            <td class="td-center"><span class="adm-badge adm-badge-staff">${esc(s.role)} · ${esc(s.subscription_plan)}</span></td>
            <td class="td-center mono" style="font-size:11.5px;">${esc(s.ip_address)}</td>
            <td class="td-center" style="font-size:11px;color:var(--text-dim);">${s.last_used_at ? new Date(s.last_used_at).toLocaleString() : '-'}</td>
            <td class="td-center">
              <div class="adm-action-row">
                <button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;color:var(--accent-red);" onclick="AdminController.revokeSession(${ja(s.session_id)})">Force Logout</button>
              </div>
            </td>
          </tr>
        `;
      }).join("");
    } catch (err) {
      console.error("Load sessions error:", err);
    }
  }

  async function revokeSession(sid) {
    if (!confirm(`Revoke active JWT session ${sid}? That user will be logged out immediately.`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/sessions/${encodeURIComponent(sid)}`, { method: "DELETE" });
      toast(`Session ${sid} revoked.`);
      await Promise.all([loadSessions(), loadUsers(currentPage), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function resetMfa(uid) {
    const reason = prompt(`Reset two-step verification for ${uid}?\n\nOnly do this after verifying the user's identity. Write how you verified them (saved in the audit log). The user is signed out everywhere and emailed.`);
    if (reason === null) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}/reset-mfa`, { method: "POST", body: JSON.stringify({ reason: reason }) });
      toast(`Two-step verification reset for ${uid}.`);
      await Promise.all([inspectUser(uid), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function revokeAllUserSessions(uid) {
    if (!confirm(`Force logout ALL active sessions for user ${uid}?`)) return;
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/users/${encodeURIComponent(uid)}/sessions`, { method: "DELETE" });
      toast(`Revoked ${res.revoked_count ?? 0} session(s) for ${uid}.`);
      await Promise.all([inspectUser(uid), loadSessions(), loadUsers(currentPage), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // CURATED SIGNALS FULL CRUD
  // -------------------------------------------------------------------------
  async function loadSignals() {
    const tbody = document.getElementById("admSignalsBody");
    if (!tbody) return;
    const status = encodeURIComponent(document.getElementById("admSignalStatusFilter")?.value || "");
    const symbol = encodeURIComponent(document.getElementById("admSignalSearch")?.value || "");
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/signals?status=${status}&symbol=${symbol}`);
      cachedSignals = res.signals || [];
      const b = document.getElementById("admBadgeSignals");
      if (b) b.textContent = cachedSignals.length;
      if (!cachedSignals.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-dim);">No signals published yet. Click "+ Publish Signal" to create one.</td></tr>`;
        return;
      }
      const canDel = ["super_admin", "admin"].includes(actorRole());
      tbody.innerHTML = cachedSignals.map(s => {
        const stCls = s.status === "WIN" ? "adm-badge-green" : s.status === "LOSS" ? "adm-badge-red" : s.status === "ACTIVE" ? "adm-badge-amber" : "adm-badge-trader";
        const sideCls = s.side === "BUY" ? "adm-badge-green" : "adm-badge-red";
        return `
          <tr>
            <td>
              <strong style="color:var(--text-main);">${esc(s.symbol)}</strong>
              <div style="font-size:11px;color:var(--text-dim);">${esc(s.strategy)} • <span class="mono">${esc(s.signal_id)}</span></div>
            </td>
            <td class="td-center"><span class="adm-badge ${sideCls}">${esc(s.side)}</span> <span class="mono" style="font-size:11px;">${esc(s.timeframe)}</span></td>
            <td class="td-center mono" style="font-size:11.5px;">₹${Number(s.entry_price).toFixed(2)} | SL ₹${Number(s.stop_loss).toFixed(2)} | T1 ₹${Number(s.target_1).toFixed(2)}</td>
            <td class="td-center mono">${s.confidence ?? 0}%</td>
            <td class="td-center"><span class="adm-badge ${stCls}">${esc(s.status)}</span></td>
            <td class="td-center">
              <div class="adm-action-row">
                <button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;" onclick="AdminController.openSignalModal(${ja(s.signal_id)})"><i class="fa-solid fa-pen"></i> Edit</button>
                ${canDel ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteSignal(${ja(s.signal_id)})"><i class="fa-solid fa-trash"></i></button>` : ''}
              </div>
            </td>
          </tr>
        `;
      }).join("");
    } catch (_) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:20px;color:var(--text-dim);">Signals management requires Admin, Super Admin, or Analyst role.</td></tr>`;
    }
  }

  function openSignalModal(sid = "") {
    const existing = cachedSignals.find(x => x.signal_id === sid);
    document.getElementById("admSignalModalTitle").textContent = existing ? `Edit Signal: ${existing.symbol}` : "Publish Signal";
    document.getElementById("admEditSignalId").value = existing ? existing.signal_id : "";
    document.getElementById("admSigSymbol").value = existing ? existing.symbol : "";
    document.getElementById("admSigSide").value = existing ? existing.side : "BUY";
    document.getElementById("admSigTf").value = existing ? existing.timeframe : "15m";
    document.getElementById("admSigEntry").value = existing ? existing.entry_price : "";
    document.getElementById("admSigSl").value = existing ? existing.stop_loss : "";
    document.getElementById("admSigT1").value = existing ? existing.target_1 : "";
    document.getElementById("admSigT2").value = existing && existing.target_2 ? existing.target_2 : "";
    document.getElementById("admSigConf").value = existing ? (existing.confidence ?? 85) : 85;
    document.getElementById("admSigStrategy").value = existing ? existing.strategy : "15m Fib Golden Zone";
    document.getElementById("admSigStatus").value = existing ? existing.status : "ACTIVE";
    document.getElementById("admSigNotes").value = existing ? (existing.notes || "") : "";
    document.getElementById("admSignalModal").classList.add("open");
  }

  async function submitSignalForm(e) {
    e.preventDefault();
    const editId = document.getElementById("admEditSignalId").value.trim();
    const t2Val = document.getElementById("admSigT2").value.trim();
    const payload = {
      symbol: document.getElementById("admSigSymbol").value.trim().toUpperCase(),
      side: document.getElementById("admSigSide").value,
      timeframe: document.getElementById("admSigTf").value,
      entry_price: Number(document.getElementById("admSigEntry").value),
      stop_loss: Number(document.getElementById("admSigSl").value),
      target_1: Number(document.getElementById("admSigT1").value),
      target_2: t2Val ? Number(t2Val) : null,
      confidence: Number(document.getElementById("admSigConf").value || 80),
      strategy: document.getElementById("admSigStrategy").value.trim(),
      status: document.getElementById("admSigStatus").value,
      notes: document.getElementById("admSigNotes").value.trim(),
    };
    try {
      if (editId) {
        await FinGrowwAuth.request(`/api/v2/admin/signals/${encodeURIComponent(editId)}`, { method: "PUT", body: JSON.stringify(payload) });
        toast(`Signal ${payload.symbol} updated!`);
      } else {
        await FinGrowwAuth.request("/api/v2/admin/signals", { method: "POST", body: JSON.stringify(payload) });
        toast(`Signal ${payload.symbol} published!`);
      }
      closeModal("admSignalModal");
      await Promise.all([loadSignals(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function deleteSignal(sid) {
    if (!confirm(`Delete signal ${sid}?`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/signals/${encodeURIComponent(sid)}`, { method: "DELETE" });
      toast(`Signal ${sid} deleted.`);
      await Promise.all([loadSignals(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // SUBSCRIPTION PLANS FULL CRUD & PAYMENTS
  // -------------------------------------------------------------------------
  async function loadPlans() {
    const grid = document.getElementById("admPlansGrid");
    if (!grid) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/plans");
      cachedPlans = res.plans || [];
      populateUserPlanOptions();
      const superUser = isSuperAdmin();
      grid.innerHTML = cachedPlans.map(p => `
        <div class="adm-plan-card">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
              <strong style="color:var(--text-main);font-size:14.5px;">${esc(p.name)}</strong>
              <span class="adm-badge ${p.is_active === false ? 'adm-badge-red' : 'adm-badge-green'}">${p.is_active === false ? 'INACTIVE' : 'ACTIVE'}</span>
            </div>
            <div class="mono" style="font-size:1.35rem;font-weight:800;color:var(--accent-gold);margin-bottom:4px;">₹${Number(p.price_inr || 0).toLocaleString("en-IN")} <span style="font-size:11px;color:var(--text-dim);">/ ${esc(p.billing_cycle)}</span></div>
            <div class="mono" style="font-size:11px;color:var(--text-dim);margin-bottom:8px;">Code: ${esc(p.plan_code)} • Max Paper Acc: ${p.max_paper_accounts ?? 1}</div>
            <ul style="margin:0;padding-left:16px;font-size:11.5px;color:var(--text-muted);line-height:1.5;">
              ${(p.features || []).slice(0, 4).map(f => `<li>${esc(f)}</li>`).join("")}
            </ul>
          </div>
          <div style="display:flex;gap:8px;justify-content:flex-end;">
            <button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;" onclick="AdminController.openPlanModal(${ja(p.plan_code)})"><i class="fa-solid fa-pen"></i> Edit</button>
            ${superUser && p.plan_code !== 'free' ? `<button type="button" class="btn btn-sm btn-outline" style="padding:4px 10px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deletePlan(${ja(p.plan_code)})"><i class="fa-solid fa-trash"></i></button>` : ''}
          </div>
        </div>
      `).join("") || `<div style="color:var(--text-dim);">No plans configured.</div>`;
    } catch (_) {
      grid.innerHTML = `<div style="color:var(--text-dim);font-size:12px;">Plans CRUD requires Admin or Super Admin role.</div>`;
    }
  }

  function openPlanModal(editCode = "") {
    const p = cachedPlans.find(x => x.plan_code === editCode);
    document.getElementById("admPlanModalTitle").textContent = p ? `Edit Plan: ${p.name}` : "Create Subscription Plan";
    document.getElementById("admEditPlanCode").value = p ? p.plan_code : "";
    const codeEl = document.getElementById("admPlanCode");
    codeEl.value = p ? p.plan_code : "";
    codeEl.disabled = !!p;
    document.getElementById("admPlanName").value = p ? p.name : "";
    document.getElementById("admPlanPrice").value = p ? (p.price_inr ?? 0) : 0;
    document.getElementById("admPlanCycle").value = p ? (p.billing_cycle || "monthly") : "monthly";
    document.getElementById("admPlanMaxAcc").value = p ? (p.max_paper_accounts ?? 5) : 10;
    document.getElementById("admPlanActive").checked = p ? (p.is_active !== false) : true;
    document.getElementById("admPlanFeatures").value = p && Array.isArray(p.features) ? p.features.join("\n") : "";
    document.getElementById("admPlanModal").classList.add("open");
  }

  async function submitPlanForm(e) {
    e.preventDefault();
    const editCode = document.getElementById("admEditPlanCode").value.trim();
    const features = document.getElementById("admPlanFeatures").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    const body = {
      name: document.getElementById("admPlanName").value.trim(),
      price_inr: Number(document.getElementById("admPlanPrice").value || 0),
      billing_cycle: document.getElementById("admPlanCycle").value,
      max_paper_accounts: Number(document.getElementById("admPlanMaxAcc").value || 5),
      features,
      is_active: document.getElementById("admPlanActive").checked,
    };
    try {
      if (editCode) {
        const res = await FinGrowwAuth.request(`/api/v2/admin/plans/${encodeURIComponent(editCode)}`, { method: "PUT", body: JSON.stringify(body) });
        if (res && res.approval_required) { toast("Price change sent for Super Admin approval. Other edits were not applied yet.", "success"); closeModal("admPlanModal"); loadApprovals(); loadHome(); return; }
        toast(`Plan '${editCode}' updated!`);
      } else {
        body.plan_code = document.getElementById("admPlanCode").value.trim();
        await FinGrowwAuth.request("/api/v2/admin/plans", { method: "POST", body: JSON.stringify(body) });
        toast(`Plan '${body.plan_code}' created!`);
      }
      closeModal("admPlanModal");
      await Promise.all([loadPlans(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function deletePlan(code) {
    if (!typedConfirm(`Delete subscription plan '${code}'. Users on this plan keep their access until it ends.`, String(code))) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/plans/${encodeURIComponent(code)}${reasonQS()}`, { method: "DELETE" });
      toast(`Plan '${code}' removed.`);
      await Promise.all([loadPlans(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function loadPayments() {
    const tbody = document.getElementById("admPaymentsBody");
    if (!tbody) return;
    const status = encodeURIComponent(document.getElementById("admPaymentFilter")?.value || "");
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/payments?status=${status}&limit=60`);
      const items = res.payments || [];
      tbody.innerHTML = items.map(p => {
        const cls = p.status === "SUCCEEDED" ? "adm-badge-green" : p.status === "FAILED" ? "adm-badge-red" : "adm-badge-amber";
        return `
          <tr>
            <td class="mono" style="font-size:11.5px;">${esc(p.payment_id)}</td>
            <td class="mono" style="font-size:11.5px;">${esc(p.user_id)}</td>
            <td>${esc(p.plan_code || '-')}</td>
            <td class="td-center mono">₹${Number(p.amount_inr || 0).toLocaleString("en-IN")}</td>
            <td class="td-center"><span class="adm-badge ${cls}">${esc(p.status)}</span></td>
            <td class="td-center" style="font-size:11px;color:var(--text-dim);">${p.paid_at || p.created_at ? new Date(p.paid_at || p.created_at).toLocaleString() : '-'}</td>
          </tr>
        `;
      }).join("") || `<tr><td colspan="6" style="text-align:center;padding:20px;color:var(--text-dim);">No payment records found.</td></tr>`;
    } catch (_) {}
  }

  // -------------------------------------------------------------------------
  // BROADCAST NOTIFICATIONS CRUD
  // -------------------------------------------------------------------------
  async function loadBroadcasts() {
    const box = document.getElementById("admBroadcastsList");
    if (!box) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/broadcasts");
      const items = res.broadcasts || [];
      box.innerHTML = items.map(b => `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;padding:12px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:8px;margin-bottom:8px;flex-wrap:wrap;">
          <div style="flex:1;min-width:220px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
              <strong style="color:var(--text-main);">${esc(b.title)}</strong>
              <span class="adm-badge adm-badge-staff">${esc(b.category)}</span>
              <span class="mono" style="font-size:11px;color:var(--text-dim);">Scope: ${esc(b.target_scope)} (${b.recipient_count} users)</span>
            </div>
            <div style="font-size:12px;color:var(--text-muted);">${esc(b.message)}</div>
          </div>
          <button type="button" class="btn btn-sm btn-outline" style="padding:4px 9px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteBroadcast(${ja(b.broadcast_id)})"><i class="fa-solid fa-trash"></i> Delete</button>
        </div>
      `).join("") || `<div style="color:var(--text-dim);font-size:12px;">No announcements sent yet.</div>`;
    } catch (_) {}
  }

  async function sendBroadcast(e) {
    e.preventDefault();
    const title = document.getElementById("admBrdTitle").value.trim();
    const category = document.getElementById("admBrdCategory").value;
    const target_user_id = document.getElementById("admBrdTarget").value.trim() || null;
    const message = document.getElementById("admBrdMessage").value.trim();
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/broadcasts", {
        method: "POST",
        body: JSON.stringify({ title, category, target_user_id, message }),
      });
      document.getElementById("admBrdTitle").value = "";
      document.getElementById("admBrdTarget").value = "";
      document.getElementById("admBrdMessage").value = "";
      toast(`Broadcast sent to ${res.broadcast?.recipient_count ?? 1} user(s)!`);
      await Promise.all([loadBroadcasts(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function deleteBroadcast(bid) {
    if (!confirm(`Delete broadcast '${bid}' from user inboxes?`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/broadcasts/${encodeURIComponent(bid)}`, { method: "DELETE" });
      toast(`Broadcast ${bid} deleted.`);
      await Promise.all([loadBroadcasts(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // SUPPORT TICKETS FULL CRUD
  // -------------------------------------------------------------------------
  async function loadTickets() {
    const box = document.getElementById("admTicketsList");
    if (!box) return;
    const st = encodeURIComponent(document.getElementById("admTicketStatusFilter")?.value || "");
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/tickets?status=${st}`);
      const tickets = res.tickets || [];
      const b = document.getElementById("admBadgeTickets");
      if (b && !st) b.textContent = tickets.filter(t => t.status !== "resolved").length;
      if (!tickets.length) {
        box.innerHTML = `<div class="dash-empty"><i class="fa-solid fa-headset"></i><div>No support tickets found.</div></div>`;
        return;
      }
      const canDel = ["super_admin", "admin"].includes(actorRole());
      box.innerHTML = tickets.map(t => {
        const badgeCls = t.status === "resolved" ? "adm-badge-green" : t.status === "investigating" ? "adm-badge-amber" : "adm-badge-red";
        return `
          <div class="dash-panel" style="padding:14px 16px;margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap;">
              <div>
                <strong style="color:var(--text-main);">${esc(t.subject)}</strong>
                <span style="font-size:11px;color:var(--text-dim);margin-left:8px;">${esc(t.ticket_id)} • ${esc(t.user_email)} • Priority: ${esc((t.priority || 'medium').toUpperCase())}</span>
              </div>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <span class="adm-badge ${badgeCls}">${esc((t.status || 'open').toUpperCase())}</span>
                <select onchange="AdminController.updateTicketMeta('${esc(t.ticket_id)}', this.value, null)" style="padding:3px 8px;border-radius:6px;border:1px solid var(--border-card);background:var(--bg-input);color:var(--text-main);font-size:11px;">
                  <option value="open" ${t.status==='open'?'selected':''}>open</option>
                  <option value="investigating" ${t.status==='investigating'?'selected':''}>investigating</option>
                  <option value="resolved" ${t.status==='resolved'?'selected':''}>resolved</option>
                </select>
                <select onchange="AdminController.updateTicketMeta('${esc(t.ticket_id)}', null, this.value)" style="padding:3px 8px;border-radius:6px;border:1px solid var(--border-card);background:var(--bg-input);color:var(--text-main);font-size:11px;">
                  <option value="low" ${t.priority==='low'?'selected':''}>low</option>
                  <option value="medium" ${t.priority==='medium'?'selected':''}>medium</option>
                  <option value="urgent" ${t.priority==='urgent'?'selected':''}>urgent</option>
                </select>
                ${canDel ? `<button type="button" class="btn btn-sm btn-outline" style="padding:3px 8px;font-size:11px;color:var(--accent-red);" onclick="AdminController.deleteTicket(${ja(t.ticket_id)})" title="Delete Ticket"><i class="fa-solid fa-trash"></i></button>` : ''}
              </div>
            </div>
            <div style="font-size:12px;color:var(--text-muted);margin-bottom:10px;">
              ${(t.messages || []).map(m => `<div style="margin-bottom:4px;"><strong>${esc(m.sender_role)}:</strong> ${esc(m.body)}</div>`).join("")}
            </div>
            <div style="display:flex;gap:8px;">
              <input type="text" id="reply_${esc(t.ticket_id)}" placeholder="Type admin reply..." style="flex:1;padding:6px 10px;background:var(--bg-surface);border:1px solid var(--border-card);color:var(--text-main);border-radius:6px;font-size:12px;">
              <button type="button" class="btn btn-sm btn-launch" onclick="AdminController.replyTicket(${ja(t.ticket_id)}, 'resolved')">Reply &amp; Resolve</button>
            </div>
          </div>
        `;
      }).join("");
    } catch (_) {}
  }

  function openTicketModal() {
    document.getElementById("admTktEmail").value = "";
    document.getElementById("admTktSubject").value = "";
    document.getElementById("admTktMessage").value = "";
    document.getElementById("admTicketModal").classList.add("open");
  }

  async function submitTicketForm(e) {
    e.preventDefault();
    const payload = {
      user_email: document.getElementById("admTktEmail").value.trim() || null,
      priority: document.getElementById("admTktPriority").value,
      category: document.getElementById("admTktCat").value,
      status: document.getElementById("admTktStatus").value,
      subject: document.getElementById("admTktSubject").value.trim(),
      message: document.getElementById("admTktMessage").value.trim(),
    };
    try {
      await FinGrowwAuth.request("/api/v2/admin/tickets", { method: "POST", body: JSON.stringify(payload) });
      closeModal("admTicketModal");
      toast("Support ticket created!");
      await Promise.all([loadTickets(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function updateTicketMeta(tid, status, priority) {
    const body = {};
    if (status) body.status = status;
    if (priority) body.priority = priority;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/tickets/${encodeURIComponent(tid)}`, { method: "PUT", body: JSON.stringify(body) });
      toast(`Ticket ${tid} updated.`);
      await Promise.all([loadTickets(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function replyTicket(tid, status) {
    const inp = document.getElementById(`reply_${tid}`);
    const msg = inp ? inp.value.trim() : "";
    if (!msg) return alert("Enter a reply message.");
    try {
      await FinGrowwAuth.request(`/api/v2/admin/tickets/${encodeURIComponent(tid)}/reply`, {
        method: "POST",
        body: JSON.stringify({ reply_message: msg, status }),
      });
      toast(`Replied & marked ${status}.`);
      await Promise.all([loadTickets(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function deleteTicket(tid) {
    if (!confirm(`Delete support ticket ${tid}?`)) return;
    try {
      await FinGrowwAuth.request(`/api/v2/admin/tickets/${encodeURIComponent(tid)}`, { method: "DELETE" });
      toast(`Ticket ${tid} deleted.`);
      await Promise.all([loadTickets(), loadStats(), loadAuditLogs()]);
    } catch (err) {
      alert(err.message);
    }
  }

  // -------------------------------------------------------------------------
  // AUDIT LOGS + FILTER + EXPORT + PURGE
  // -------------------------------------------------------------------------
  async function loadAuditLogs() {
    const tbody = document.getElementById("admAuditBody");
    if (!tbody) return;
    const action = encodeURIComponent(document.getElementById("admAuditActionFilter")?.value || "");
    const actorId = encodeURIComponent(document.getElementById("admAuditActorFilter")?.value || "");
    try {
      const res = await FinGrowwAuth.request(`/api/v2/admin/audit-logs?action=${action}&actor_id=${actorId}&limit=80`);
      cachedAuditLogs = res.logs || [];
      tbody.innerHTML = cachedAuditLogs.map(l => `
        <tr>
          <td class="mono" style="font-size:11px;color:var(--text-dim);">${new Date(l.timestamp).toLocaleString()}</td>
          <td class="mono" style="font-size:11.5px;">${esc(l.actor_user_id)} (${esc(l.actor_role)})</td>
          <td><span class="adm-badge adm-badge-staff">${esc(l.action)}</span></td>
          <td class="mono" style="font-size:11.5px;color:var(--text-muted);">${esc(l.resource)}</td>
          <td class="mono" style="font-size:11px;color:var(--text-dim);">${esc(l.ip_address)}</td>
        </tr>
      `).join("") || `<tr><td colspan="5" style="text-align:center;padding:20px;color:var(--text-dim);">No audit entries found.</td></tr>`;
    } catch (_) {}
  }

  function exportAuditCsv() {
    if (!cachedAuditLogs.length) return alert("No audit entries to export.");
    const rows = [["timestamp", "actor_user_id", "actor_role", "action", "resource", "ip_address"]];
    cachedAuditLogs.forEach(l => {
      rows.push([l.timestamp || "", l.actor_user_id || "", l.actor_role || "", l.action || "", l.resource || "", l.ip_address || ""]);
    });
    const csv = rows.map(r => r.map(x => `"${String(x).replace(/"/g, '""')}"`).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `fingroww-audit-logs-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
  }

  async function purgeAuditLogs() {
    if (!confirm("Remove audit entries older than 1 year? Newer entries are always kept.")) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/audit-logs", { method: "DELETE" });
      toast(`Purged ${res.purged_count ?? 0} audit entries.`);
      await loadAuditLogs();
    } catch (err) {
      alert(err.message);
    }
  }

  async function resetAllPaperProfiles() {
    const typed = window.prompt(
      "This resets balance, P&L and trade history of EVERY user's paper profile (each keeps its own capital) and stops all auto-trading until users press Start again.\n\nType RESET ALL to confirm."
    );
    if (typed !== "RESET ALL") { toast("Reset cancelled.", "info"); return; }
    try {
      const res = await FinGrowwAuth.request("/api/paper/admin/reset-all", {
        method: "POST",
        body: JSON.stringify({ confirm: "RESET ALL" }),
      });
      toast(`Reset ${res.reset} profiles` + ((res.failed || []).length ? `, ${res.failed.length} failed` : ""), (res.failed || []).length ? "error" : "success");
      loadEngineDiagnostics();
    } catch (err) {
      toast(err.message || "Reset failed", "error");
    }
  }

  async function loadEngineDiagnostics() {
    const tbody = document.getElementById("admEngineDiagBody");
    const summary = document.getElementById("admEngineDiagSummary");
    if (!tbody) return;
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/engine-diagnostics");
      const profiles = res.profiles || [];
      if (summary) {
        const sre = res.sre_telemetry || {};
        const sreStr = sre.total_api_requests !== undefined
          ? ` • SRE: ${sre.total_api_requests} API reqs (${sre.error_5xx_count || 0} 5xx) • Worker Ticks: ${sre.bg_worker_ticks || 0}`
          : "";
        summary.textContent = `Market: ${res.market_status || "UNKNOWN"} (${res.market_is_open ? "OPEN" : "CLOSED"}) • Running Engines: ${res.running_count || 0}/${res.total_profiles || 0} • Blocked/Skipped: ${res.blocked_count || 0}${sreStr}`;
      }
      if (!profiles.length) {
        tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);padding:18px;">No trading profiles found.</td></tr>';
        return;
      }
      tbody.innerHTML = profiles.map(p => {
        const modeBadge = p.trading_mode === "REAL"
          ? `<span class="adm-badge ${p.broker_connected ? "adm-badge-super" : "adm-badge-suspended"}">REAL (${esc(p.broker_name || "NO BROKER")}${p.broker_connected ? "" : " - DISCONNECTED"})</span>`
          : `<span class="adm-badge adm-badge-trader">PAPER</span>`;
        const statusBadge = p.status === "RUNNING"
          ? `<span class="adm-badge adm-badge-active">RUNNING</span>`
          : `<span class="adm-badge adm-badge-staff">${esc(p.status)}</span>`;
        const blocker = !p.can_open_new_trade
          ? `<span style="color:var(--accent-red);font-weight:700;">Blocked: ${esc(p.can_trade_reason)}</span>`
          : (p.last_skip_reason
            ? `<span style="color:var(--accent-gold);font-weight:700;">Waiting: ${esc(p.last_skip_reason)}</span>`
            : `<span style="color:var(--accent-green);font-weight:700;">Ready for Auto-Entry</span>`);
        const issues = (p.recent_issues || []).slice(0, 2).map(l =>
          `<div style="font-size:11px;margin-bottom:3px;"><span class="mono" style="color:var(--accent-gold);">[${esc(l.type)}]</span> ${esc(l.message)}</div>`
        ).join("") || `<span style="color:var(--text-muted);font-size:11px;">None</span>`;
        const scanInfo = `${p.scanned_signals_count || 0} setups${p.last_scan_timed_out ? ' <span style="color:var(--accent-red);">(Timeout)</span>' : ""}${p.last_scan_duration_sec ? ` (${p.last_scan_duration_sec}s)` : ""}`;
        return `
          <tr>
            <td><strong>${esc(p.user_name)}</strong>${p.circuit_breaker ? '<div style="font-size:10.5px;color:var(--accent-red);">Circuit Breaker ON</div>' : ""}</td>
            <td class="td-center">${statusBadge}<div style="margin-top:4px;">${modeBadge}</div></td>
            <td class="td-center mono">₹${Number(p.available_balance || 0).toLocaleString("en-IN")}<div style="font-size:11px;color:var(--text-muted);">${p.open_positions}/${p.max_open_positions} pos</div></td>
            <td class="td-center" style="font-size:11.5px;">${scanInfo}</td>
            <td style="font-size:12px;">${blocker}</td>
            <td>${issues}</td>
          </tr>
        `;
      }).join("");
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--accent-red);padding:18px;">${esc(err.message || "Failed to load diagnostics.")}</td></tr>`;
    }
  }

  async function testEmail() {
    toast("Sending a test email to your own address...");
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/email/test", { method: "POST", body: "{}" });
      toast("Test email sent to " + (res.sent_to || "your address") + " via " + ((res.status || {}).provider_in_use || "?") + ". Check inbox and spam.", "success");
    } catch (err) {
      let detail = String(err.message || err);
      try {
        const st = await FinGrowwAuth.request("/api/v2/admin/email/status");
        const x = st.status || {};
        detail = (x.error || detail) + " [provider: " + (x.provider_in_use || "none") + (x.smtp_host ? ", smtp " + x.smtp_host + ":" + x.smtp_port : "") + ", sender: " + x.sender + "]";
      } catch (_) {}
      window.alert("Email test FAILED:\n" + detail);
    }
  }

  // -------------------------------------------------------------------------
  // TRADING CONTROLS: kill switch, AI limits, approvals, holidays, leaderboard
  // -------------------------------------------------------------------------
  async function loadControls() {
    try {
      const [lim, hol, hid] = await Promise.all([
        FinGrowwAuth.request("/api/v2/admin/ai/limits"),
        FinGrowwAuth.request("/api/v2/admin/holidays"),
        FinGrowwAuth.request("/api/v2/admin/leaderboard/hidden"),
      ]);
      const l = lim.limits || {};
      document.getElementById("admKillStatus").innerHTML = l.kill_switch
        ? `<span class="adm-badge adm-badge-red">PAUSED</span> ${esc(l.kill_reason || "")}` : `<span class="adm-badge adm-badge-green">RUNNING</span>`;
      document.getElementById("admLimScore").value = l.min_score;
      document.getElementById("admLimExp").value = l.max_exposure_pct;
      document.getElementById("admLimPos").value = l.max_positions;
      document.getElementById("admLimBtn").textContent = isSuperAdmin() ? "Save limits" : "Send for approval";
      document.getElementById("admHolidays").innerHTML = (hol.holidays || []).length ? (hol.holidays || []).map(h => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border-subtle);font-size:13px;">
          <span><strong>${esc(h.date)}</strong> ${esc(h.note || "")}</span>
          <button type="button" class="btn btn-sm btn-outline" style="padding:2px 8px;font-size:11px;" onclick="AdminController.deleteHoliday(${ja(h.date)})">Remove</button>
        </div>`).join("") : `<div class="dk-sub">No holidays added yet.</div>`;
      document.getElementById("admHidden").innerHTML = (hid.hidden || []).length ? (hid.hidden || []).map(h => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border-subtle);font-size:13px;">
          <span><strong>${esc(h.user_name)}</strong> <span class="dk-sub">${esc(h.reason || "")}</span></span>
          <button type="button" class="btn btn-sm btn-outline" style="padding:2px 8px;font-size:11px;" onclick="AdminController.unhideFromLeaderboard(${ja(h.user_name)})">Show again</button>
        </div>`).join("") : `<div class="dk-sub">Nobody is hidden.</div>`;
    } catch (err) { toast(err.message, "error"); }
  }

  // Side-by-side "current -> requested" for each changed setting
  function approvalDiff(r) {
    const c = r.change || {};
    if (r.module === "user_delete") return `<div class="dk-sub" style="margin-top:4px;">Will permanently delete user <b>${esc(c.user_id)}</b></div>`;
    if (r.module === "users_bulk_delete") return `<div class="dk-sub" style="margin-top:4px;">Will permanently delete <b>${(c.user_ids || []).length}</b> user(s): ${esc((c.user_ids || []).slice(0, 5).join(", "))}${(c.user_ids || []).length > 5 ? "…" : ""}</div>`;
    if (r.module === "plan_price") { const cur = cachedPlans.find(p => p.plan_code === c.plan_code); return `<div class="dk-sub" style="margin-top:4px;">Plan <b>${esc(c.plan_code)}</b>: ${cur ? "₹" + esc(cur.price_inr) + " → " : "new price "}<b>₹${esc(c.price_inr)}</b></div>`; }
    if (!r.change || !r.current) return "";
    const keys = Object.keys(r.change).filter(k => String(r.change[k]) !== String(r.current[k]));
    if (!keys.length) return `<div class="dk-sub">No difference from the current values.</div>`;
    return `<table style="margin-top:6px;font-size:12px;border-collapse:collapse;"><tr><th style="text-align:left;padding:2px 10px 2px 0;">Setting</th><th style="text-align:left;padding:2px 10px;">Now</th><th style="text-align:left;padding:2px 10px;">Requested</th></tr>${keys.map(k => `<tr><td style="padding:2px 10px 2px 0;">${esc(k.replace(/_/g, " "))}</td><td style="padding:2px 10px;">${esc(r.current[k])}</td><td style="padding:2px 10px;"><b>${esc(r.change[k])}</b></td></tr>`).join("")}</table>`;
  }

  function renderApprovals(rows, boxId) {
    const box = document.getElementById(boxId || "admApprBody");
    if (!rows.length) { box.innerHTML = `<div class="dk-sub">${isSuperAdmin() ? "No requests yet. Admin requests for deleting users or changing plan prices will appear here." : "You have not sent any requests. Deleting users or changing a plan price from the Users or Plans tab creates one here."}</div>`; return; }
    box.innerHTML = rows.map(r => `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;padding:8px 0;border-bottom:1px solid var(--border-subtle);font-size:13px;">
        <span><strong>${esc(r.summary)}</strong><br><span class="dk-sub">${esc(r.requested_by_email || r.requested_by)} • ${esc((r.requested_at || "").slice(0, 16).replace("T", " "))}</span>${approvalDiff(r)}</span>
        ${r.status === "pending" && isSuperAdmin()
          ? `<span style="display:flex;gap:6px;"><button type="button" class="btn btn-sm btn-launch" style="padding:3px 10px;font-size:11px;" onclick="AdminController.reviewApproval(${ja(r.approval_id)}, true)">Approve</button><button type="button" class="btn btn-sm btn-outline" style="padding:3px 10px;font-size:11px;" onclick="AdminController.reviewApproval(${ja(r.approval_id)}, false)">Reject</button></span>`
          : `<span class="adm-badge ${r.status === "approved" ? "adm-badge-green" : r.status === "rejected" ? "adm-badge-red" : "adm-badge-staff"}">${esc(r.status.toUpperCase())}</span>`}
      </div>`).join("");
  }

  async function setKillSwitch(on) {
    const reason = document.getElementById("admKillReason").value.trim();
    if (on && !typedConfirm("Pause ALL automatic trading for every user.", "PAUSE")) return;
    try {
      await FinGrowwAuth.request("/api/v2/admin/ai/kill-switch", { method: "POST", body: JSON.stringify({ on, reason }) });
      toast(on ? "Automatic trading paused." : "Automatic trading resumed.", "success");
      loadControls();
    } catch (err) { toast(err.message, "error"); }
  }

  async function saveAiLimits(e) {
    e.preventDefault();
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/ai/limits", { method: "PUT", body: JSON.stringify({
        min_score: Number(document.getElementById("admLimScore").value),
        max_exposure_pct: Number(document.getElementById("admLimExp").value),
        max_positions: Number(document.getElementById("admLimPos").value) }) });
      toast(res.applied ? "Limits saved." : "Sent for Super Admin approval.", "success");
      loadControls();
    } catch (err) { toast(err.message, "error"); }
  }

  async function loadApprovals() {
    try {
      const res = await FinGrowwAuth.request("/api/v2/admin/approvals");
      const rows = res.approvals || [];
      const pending = rows.filter(r => r.status === "pending").length;
      const badge = document.getElementById("admBadgeApprovals"); if (badge) badge.textContent = pending;
      const sub = document.getElementById("admApprSub");
      if (sub) sub.textContent = isSuperAdmin() ? `${pending} waiting for your decision` : `Your requests to a Super Admin (${pending} waiting)`;
      renderApprovals(rows, "admApprBody");
    } catch (err) { toast(err.message, "error"); }
  }

  const chip = (st) => `<span class="adm-badge ${st === "approved" ? "adm-badge-green" : st === "rejected" ? "adm-badge-red" : "adm-badge-staff"}">${esc(String(st || "").toUpperCase())}</span>`;
  const inr = (n) => "\u20b9" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
  const when = (t) => esc((t || "").slice(0, 16).replace("T", " "));
  const kpi = (label, icon, color, value, sub, go, tone) => `<div class="dash-kpi-card ${tone ? `adm-kpi-${tone}` : `adm-kpi-${color}`}" ${go ? `style="cursor:pointer" onclick="AdminController.switchTab('${go}')"` : ""}><div class="dk-lbl"><span>${esc(label)}</span><i class="fa-solid ${icon}" style="color:var(--accent-${color});"></i></div><div class="dk-val">${value}</div><div class="dk-sub">${sub}</div></div>`;
  const panel = (title, icon, inner, action) => `<div class="dash-panel"><div class="dash-panel-head"><div class="dash-panel-title"><i class="fa-solid ${icon}" style="color:var(--accent-blue);"></i> ${esc(title)}</div>${action || ""}</div>${inner}</div>`;
  const row = (l, r) => `<div class="adm-home-row"><span>${l}</span><span class="dk-sub">${r}</span></div>`;

  async function loadHome() {
    const body = document.getElementById("admHomeBody"), sub = document.getElementById("admHomeSub");
    if (!body) return;
    const sup = isSuperAdmin();
    try {
      const [hr, sr, ar] = await Promise.all([
        FinGrowwAuth.request("/api/v2/admin/home"),
        canStats() ? FinGrowwAuth.request("/api/v2/admin/stats").catch(() => ({})) : Promise.resolve({}),
        FinGrowwAuth.request("/api/v2/admin/approvals").catch(() => ({ approvals: [] })),
      ]);
      const h = hr.home || {}, k = sr.kpis || {}, ph = sr.platform_health || {};
      const ks = h.kill_switch || {}, f = h.market_feed || {};
      const apprs = ar.approvals || [];
      const pending = apprs.filter(r => r.status === "pending");
      const first = String(currentActor?.full_name || "").split(" ")[0] || "there";
      if (sub) sub.textContent = `Hi ${first}. ${sup ? "Here is what needs your attention today." : "Here is your queue for today."}`;

      // 1. Needs attention
      const alerts = [];
      if (ks.on) alerts.push(["red", "fa-pause", "Automatic trading is paused", esc(ks.reason || "No reason given"), "Open controls", "control"]);
      if (sup && pending.length) alerts.push(["gold", "fa-stamp", `${pending.length} request(s) waiting for your decision`, "Admins asked to delete users or change plan prices", "Review", "approvals"]);
      if (h.open_tickets) alerts.push(["blue", "fa-headset", `${h.open_tickets} open support ticket(s)`, "Customers are waiting for a reply", "Open tickets", "tickets"]);
      if (h.pending_users) alerts.push(["gold", "fa-user-clock", `${h.pending_users} sign-up(s) waiting for approval`, "Approve them in Users, or delete to reject", "View users", "users"]);
      if (h.suspended_users) alerts.push(["gold", "fa-user-lock", `${h.suspended_users} suspended user(s)`, "Check whether any should be activated again", "View users", "users"]);
      const attention = alerts.length
        ? alerts.map(([c, ic, t, d, btn, go]) => `<div class="adm-home-alert adm-home-${c}"><i class="fa-solid ${ic}"></i><div style="flex:1;min-width:0;"><strong>${t}</strong><div class="dk-sub">${d}</div></div><button type="button" class="btn btn-sm btn-outline" onclick="AdminController.switchTab('${go}')">${btn}</button></div>`).join("")
        : `<div class="adm-home-alert adm-home-green"><i class="fa-solid fa-circle-check"></i><div><strong>All clear</strong><div class="dk-sub">No pending requests, open tickets or paused trading.</div></div></div>`;

      // 2. KPI row (light green for high/increased, light red for low/zero, light blue/gold for neutral)
      const new7d = Number(k.new_registrations_7d || 0);
      const activeSess = Number(k.active_sessions || 0);
      const mRev = Number(k.monthly_revenue_inr || 0);
      const proU = Number(k.pro_users || 0);
      const kpis = canStats() ? `<div class="dash-kpi-grid adm-home-kpis">` +
        kpi("Total users", "fa-users", "blue", Number(k.total_users || 0).toLocaleString("en-IN"), new7d > 0 ? `<span class="adm-delta-up">▲ +${new7d} this week</span>` : `<span class="adm-delta-down">▼ 0 this week</span>`, "users", new7d > 0 ? "green" : "blue") +
        kpi("Active now", "fa-signal", activeSess > 0 ? "green" : "red", activeSess.toLocaleString("en-IN"), activeSess > 0 ? `<span class="adm-delta-up">▲ ${k.dau_24h ?? 0} in 24h</span>` : `<span class="adm-delta-down">▼ 0 live sessions</span>`, "sessions", activeSess > 0 ? "green" : "red") +
        kpi("Revenue (30 days)", "fa-indian-rupee-sign", mRev > 0 ? "green" : "gold", inr(mRev), `${inr(k.total_revenue_inr)} all time`, "plans", mRev > 0 ? "green" : "gold") +
        kpi("Paid users", "fa-crown", proU > 0 ? "gold" : "red", proU.toLocaleString("en-IN"), `${k.conversion_rate_pct ?? 0}% of all users`, "plans", proU > 0 ? "gold" : "red") + `</div>` : "";

      // 3. Approvals (decide here) or my requests
      let apprPanel;
      if (sup) {
        const list = pending.slice(0, 5).map(r => `<div class="adm-home-row"><span><strong>${esc(r.summary)}</strong><br><span class="dk-sub">${esc(r.requested_by_email || r.requested_by)} &middot; ${when(r.requested_at)}</span></span><span style="display:flex;gap:6px;"><button type="button" class="btn btn-sm btn-launch" style="padding:3px 10px;font-size:11px;" onclick="AdminController.reviewApproval(${ja(r.approval_id)}, true)">Approve</button><button type="button" class="btn btn-sm btn-outline" style="padding:3px 10px;font-size:11px;" onclick="AdminController.reviewApproval(${ja(r.approval_id)}, false)">Reject</button></span></div>`).join("");
        apprPanel = panel("Waiting for approval", "fa-stamp", list || `<div class="dk-sub">Nothing waiting. New requests from Admins will show up here.</div>`, pending.length > 5 ? `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.switchTab('approvals')">See all ${pending.length}</button>` : "");
      } else {
        const mine = (h.my_requests || []).map(r => `<div class="adm-home-row"><span>${esc(r.summary)}</span>${chip(r.status)}</div>`).join("");
        apprPanel = panel("My requests", "fa-paper-plane", mine || `<div class="dk-sub">You have no requests. Deleting a user or changing a plan price sends one to a Super Admin.</div>`, `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.switchTab('approvals')">Open</button>`);
      }

      // 4. System status
      const sys = panel("System status", "fa-heart-pulse",
        row("Automatic trading", ks.on ? `<span class="adm-badge adm-badge-red">PAUSED</span>` : `<span class="adm-badge adm-badge-green">RUNNING</span>`) +
        (sup ? row("NSE market", `<span class="adm-badge adm-badge-staff">${esc(f.status || "UNKNOWN")}</span>${f.as_of ? " " + esc(f.as_of) : ""}`) : "") +
        row("Platform", `<span class="adm-badge adm-badge-green">${esc(String(ph.status || "ok").toUpperCase())}</span> ${esc(ph.db_mode || "")}`) +
        row("Open tickets", esc(h.open_tickets ?? 0)) + row("Suspended users", esc(h.suspended_users ?? 0)));

      // 5. Quick actions
      const qa = [["fa-user-plus", "Create user", "can('users')", "AdminController.openCreateModal && AdminController.openCreateModal()", "users"], ["fa-bullhorn", "New broadcast", "broadcasts", "", "broadcasts"], ["fa-headset", "Support tickets", "tickets", "", "tickets"], ["fa-clipboard-list", "Audit trail", "audit", "", "audit"]]
        .filter(x => can(x[4])).map(x => `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.switchTab('${x[4]}')"><i class="fa-solid ${x[0]}"></i> ${x[1]}</button>`).join("");

      // 6. Recent activity
      const act = (h.recent_activity || []).map(e => row(`<strong>${esc(String(e.action || "").replace(/_/g, " ").toLowerCase())}</strong> <span class="dk-sub">${esc(e.resource || "")}</span>`, `${esc(e.actor_role || "")} &middot; ${when(e.timestamp)}`)).join("");
      const activity = can("audit") ? panel("Recent activity", "fa-clock-rotate-left", act || `<div class="dk-sub">No activity recorded yet.</div>`, `<button type="button" class="btn btn-sm btn-outline" onclick="AdminController.switchTab('audit')">Audit trail</button>`) : "";

      body.innerHTML = `<div class="adm-home-attention">${attention}</div>${kpis}` +
        `<div class="dash-two-col">${apprPanel}${sys}</div>` +
        (qa ? `<div class="adm-home-qa">${qa}</div>` : "") + activity;
    } catch (err) { body.innerHTML = `<div class="dk-sub">Could not load Home: ${esc(err.message)}</div>`; }
  }

  async function reviewApproval(id, approve) {
    let note = "";
    if (isSuperAdmin()) { const n = window.prompt(approve ? "Note (optional):" : "Why are you rejecting this? (optional)"); if (n === null) return; note = n.trim().slice(0, 300); }
    try {
      await FinGrowwAuth.request(`/api/v2/admin/approvals/${encodeURIComponent(id)}/${approve ? "approve" : "reject"}`, { method: "POST", body: JSON.stringify({ note }) });
      toast(approve ? "Approved and applied." : "Rejected.", "success");
      loadApprovals(); loadHome();
    } catch (err) { toast(err.message, "error"); }
  }

  async function addHoliday(e) {
    e.preventDefault();
    try {
      await FinGrowwAuth.request("/api/v2/admin/holidays", { method: "POST", body: JSON.stringify({ date: document.getElementById("admHolDate").value, note: document.getElementById("admHolNote").value }) });
      document.getElementById("admHolNote").value = "";
      loadControls();
    } catch (err) { toast(err.message, "error"); }
  }

  async function deleteHoliday(day) {
    try { await FinGrowwAuth.request(`/api/v2/admin/holidays/${encodeURIComponent(day)}`, { method: "DELETE" }); loadControls(); }
    catch (err) { toast(err.message, "error"); }
  }

  async function hideFromLeaderboard(e) {
    e.preventDefault();
    try {
      await FinGrowwAuth.request("/api/v2/admin/leaderboard/hide", { method: "POST", body: JSON.stringify({ user_name: document.getElementById("admLbName").value, reason: document.getElementById("admLbReason").value }) });
      document.getElementById("admLbName").value = ""; document.getElementById("admLbReason").value = "";
      loadControls();
    } catch (err) { toast(err.message, "error"); }
  }

  async function unhideFromLeaderboard(name) {
    try { await FinGrowwAuth.request("/api/v2/admin/leaderboard/unhide", { method: "POST", body: JSON.stringify({ user_name: name }) }); loadControls(); }
    catch (err) { toast(err.message, "error"); }
  }

  return {
    toggleSidebar,
    closeSidebar,
    testEmail,
    init,
    switchTab,
    signOut,
    closeModal,
    loadUsers,
    saveUserView,
    applyUserView,
    deleteUserView,
    changeUsersPage,
    loadSessions,
    loadEngineDiagnostics,
    resetAllPaperProfiles,
    setKillSwitch, saveAiLimits, reviewApproval, loadHome, loadApprovals, addHoliday, deleteHoliday, hideFromLeaderboard, unhideFromLeaderboard,
    revokeSession,
    revokeAllUserSessions,
    resetMfa,
    loadFeatureFlags,
    openFlagModal,
    submitFlagForm,
    toggleFlag,
    deleteFlag,
    openCreateModal,
    openEditModal,
    submitUserForm,
    deleteUser,
    inspectUser,
    promptPaperReset,
    setStatus,
    loadSignals,
    openSignalModal,
    submitSignalForm,
    deleteSignal,
    loadPlans,
    openPlanModal,
    submitPlanForm,
    deletePlan,
    loadPayments,
    loadBroadcasts,
    sendBroadcast,
    deleteBroadcast,
    loadTickets,
    openTicketModal,
    submitTicketForm,
    updateTicketMeta,
    replyTicket,
    deleteTicket,
    sortUsers,
    toggleSelect,
    toggleSelectAll,
    clearSelection,
    bulkAction,
    exportUsersCsv,
    loadRequests,
    reviewRequest,
    loadCoupons,
    openCouponModal,
    submitCouponForm,
    toggleCoupon,
    deleteCoupon,
    grantPlan,
    loadSiteConfig,
    saveSiteConfig,
    loadRoles,
    openRoleModal,
    submitRoleForm,
    deleteRole,
    resetRole,
    loadAuditLogs,
    exportAuditCsv,
    purgeAuditLogs,
    refreshNow,
    searchUsers,
    setUsersPageSize,
    gotoUsersPage,
  };
})();

document.addEventListener("DOMContentLoaded", AdminController.init);
