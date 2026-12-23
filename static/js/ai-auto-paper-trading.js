// =========================================================================
// AI AUTO PAPER TRADING CONTROLLER (MULTI-USER & LEADERBOARD SYSTEM)
// =========================================================================

function getLoggedInUser() {
  try { return JSON.parse(localStorage.getItem("fg_auth_user") || "null"); } catch(_) { return null; }
}
function isAdminCanSwitch() {
  const u = getLoggedInUser();
  return Boolean(u && ["super_admin", "admin"].includes((u.role || "").toLowerCase()));
}
let __fgLoggedInUser = getLoggedInUser();
let currentUserName = (__fgLoggedInUser && (__fgLoggedInUser.trading_profile_name || __fgLoggedInUser.full_name || __fgLoggedInUser.username))
  || localStorage.getItem("fingroww_paper_user")
  || "Trader";
function applyRoleSwitchLockUI() {
  const allowed = isAdminCanSwitch();
  const u = getLoggedInUser();
  ["btnNewPaperProfile", "btnLbCreateProfile"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = allowed ? "" : "none";
  });
  const __sel = document.getElementById("selUserProfile");
  if (__sel) {
    __sel.disabled = !allowed;
    __sel.title = allowed ? "Switch active trader profile" : "View Only — Only Super Admin & Admin can switch users";
  }
  const __lbl = document.getElementById("lblSessionUser");
  if (__lbl) __lbl.textContent = (u && u.full_name) || currentUserName;
  const __editBtn = document.getElementById("btnEditMyNameHud");
  if (__editBtn) __editBtn.style.display = u ? "inline-flex" : "none";
}
function openInlineNameEdit() {
  const row = document.getElementById("inlineNameEditRow");
  const inp = document.getElementById("inpInlineMyName");
  const u = getLoggedInUser();
  if (inp) inp.value = (u && u.full_name) || currentUserName || "";
  if (row) row.style.display = "flex";
  if (inp) inp.focus();
}
function closeInlineNameEdit() {
  const row = document.getElementById("inlineNameEditRow");
  if (row) row.style.display = "none";
}
async function saveInlineMyName() {
  const inp = document.getElementById("inpInlineMyName");
  const nextName = (inp ? inp.value : "").trim();
  if (nextName.length < 2) {
    showToast("Please enter at least 2 characters.", "error");
    return;
  }
  try {
    const res = await fetchPaperApi("/api/v2/users/me", {
      method: "PUT",
      body: JSON.stringify({ full_name: nextName }),
    });
    if (res && res.user) {
      localStorage.setItem("fg_auth_user", JSON.stringify(res.user));
      __fgLoggedInUser = res.user;
      applyRoleSwitchLockUI();
      if (typeof window.syncFinGrowwAuthHeader === "function") window.syncFinGrowwAuthHeader();
      loadProfilesList();
      closeInlineNameEdit();
      showToast("Name updated successfully!", "success");
    }
  } catch (err) {
    showToast("Could not update name.", "error");
  }
}
if (currentUserName) {
  localStorage.setItem("fingroww_paper_user", currentUserName);
}
applyRoleSwitchLockUI();
let sessionState = null;
let pollTimer = null;
let currentHistoryFilter = "ALL";
let stratChart = null;
let instChart = null;

// -------------------------------------------------------------------------
// ANTI-DOUBLE-CLICK GUARDS & BUTTON LOADING MANAGERS
// -------------------------------------------------------------------------
const activeActionLocks = new Set();
let activeRequestCount = 0;
let currentMarketStatus = null;

function showGlobalProgress() {
  activeRequestCount++;
  const bar = document.getElementById("globalActionProgress");
  if (!bar) return;
  bar.style.opacity = "1";
  bar.style.width = activeRequestCount === 1 ? "40%" : "75%";
}

function hideGlobalProgress() {
  activeRequestCount = Math.max(0, activeRequestCount - 1);
  const bar = document.getElementById("globalActionProgress");
  if (!bar) return;
  if (activeRequestCount === 0) {
    bar.style.width = "100%";
    setTimeout(() => {
      bar.style.opacity = "0";
      setTimeout(() => { bar.style.width = "0%"; }, 350);
    }, 200);
  }
}

function setButtonLoading(btn, isLoading, loadingText = null) {
  if (!btn) return;
  if (isLoading) {
    if (!btn.dataset.originalHtml) {
      btn.dataset.originalHtml = btn.innerHTML;
    }
    btn.disabled = true;
    btn.classList.add("btn-loading");
    btn.style.pointerEvents = "none";
    if (loadingText) {
      btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> <span>${loadingText}</span>`;
    } else {
      btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i>`;
    }
  } else {
    btn.disabled = false;
    btn.classList.remove("btn-loading");
    btn.style.pointerEvents = "";
    if (btn.dataset.originalHtml) {
      btn.innerHTML = btn.dataset.originalHtml;
      delete btn.dataset.originalHtml;
    }
  }
}

async function withActionLock(actionKey, asyncFn, btn = null, loadingText = null) {
  if (activeActionLocks.has(actionKey)) {
    console.warn(`[Anti-Double-Click] Blocked duplicate trigger for '${actionKey}'.`);
    return null;
  }
  activeActionLocks.add(actionKey);
  if (btn) setButtonLoading(btn, true, loadingText);
  showGlobalProgress();

  try {
    return await asyncFn();
  } catch (err) {
    console.error(`Action '${actionKey}' failed:`, err);
    showToast(`Error: ${err.message || 'Operation failed'}`, "error");
    throw err;
  } finally {
    activeActionLocks.delete(actionKey);
    if (btn) setButtonLoading(btn, false);
    hideGlobalProgress();
  }
}

// Toast Notification
function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const item = document.createElement("div");
  item.className = "toast-item";
  const icon = type === "error" ? "fa-circle-xmark" : (type === "success" ? "fa-circle-check" : "fa-info-circle");
  const color = type === "error" ? "var(--accent-red)" : (type === "success" ? "var(--accent-green)" : "var(--accent-blue)");
  item.innerHTML = `<i class="fa-solid ${icon}" style="color:${color};font-size:16px;"></i> <span>${escapeHtml(message)}</span>`;
  container.appendChild(item);
  setTimeout(() => {
    item.style.opacity = "0";
    item.style.transition = "opacity 0.3s ease";
    setTimeout(() => item.remove(), 300);
  }, 3500);
}

// Unified API Client Bridge (powered by api.js)
const API_URL = window.API_URL || ((window.location.hostname || "").includes("vercel.app") ? "" : "https://fin-groww-trading.vercel.app");
const PRIMARY_RENDER_URL = window.PRIMARY_RENDER_URL || "https://fingroww-trading.onrender.com";
const RENDER_BACKEND_URL = PRIMARY_RENDER_URL;
let activePaperApiHost = window.FinGrowwApi ? window.FinGrowwApi.getActiveHost() : null;

// API Helper adhering to FinGroww dual-host pattern
async function fetchPaperApi(path, options = {}) {
  if (window.__fgAuthDead || !localStorage.getItem("fg_access_token")) {
    return null;
  }
  if (window.FinGrowwApi && window.FinGrowwApi.fetch) {
    return await window.FinGrowwApi.fetch(path, options);
  }
  return null;
}

// Format Currency
function formatInr(val) {
  const num = Number(val) || 0;
  const sign = num < 0 ? "-" : "";
  const abs = Math.abs(num);
  return sign + "₹" + abs.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

// Capital Preset Chip selection
function setCapitalPreset(amount, btn) {
  document.getElementById("inpCapital").value = amount;
  document.querySelectorAll(".preset-chips .chip-btn").forEach(b => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
}

// Keep the preset chips honest when the user types their own capital
function syncCapitalChips() {
  const v = Number((document.getElementById("inpCapital") || {}).value);
  document.querySelectorAll(".preset-chips .chip-btn").forEach(b => {
    const m = (b.getAttribute("onclick") || "").match(/setCapitalPreset\((\d+)/);
    b.classList.toggle("active", !!m && Number(m[1]) === v);
  });
}

// Shows a banner when the live session feed stops answering, so stale numbers are never mistaken for live ones
let _feedLastOk = Date.now();
function markFeed(ok) {
  let bar = document.getElementById("feedStaleBar");
  if (ok) {
    _feedLastOk = Date.now();
    if (bar) bar.style.display = "none";
    return;
  }
  if (Date.now() - _feedLastOk < 25000) return;
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "feedStaleBar";
    bar.setAttribute("role", "status");
    bar.style.cssText = "position:sticky;top:0;z-index:50;padding:8px 14px;text-align:center;font-size:12.5px;font-weight:700;background:rgba(213,166,74,.95);color:#17243B";
    document.body.insertBefore(bar, document.body.firstChild);
  }
  bar.style.display = "block";
  bar.textContent = "Connection to the trading engine lost. Showing the last known data from " + new Date(_feedLastOk).toLocaleTimeString() + ". Retrying automatically.";
}

function toggleCustomDuration(val) {
  const customBox = document.getElementById("customDurationBox");
  if (val === "custom") {
    customBox.style.display = "flex";
  } else {
    customBox.style.display = "none";
  }
}

// Read Config Form Payload
function getFormConfig() {
  let cap = parseFloat(document.getElementById("inpCapital").value) || 100000;
  cap = Math.min(10000000, Math.max(5000, cap));
  let instruments = Array.from(document.querySelectorAll("input[name='instrument']:checked")).map(c => c.value);
  if (!instruments.length) instruments = ["EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_OPTIONS"];
  let marketCaps = Array.from(document.querySelectorAll("input[name='market_cap']:checked")).map(c => c.value);
  if (!marketCaps.length) marketCaps = ["LARGE_CAP", "MID_CAP", "SMALL_CAP"];
  const market = document.getElementById("selMarket").value;
  const style = document.getElementById("selStyle").value;
  
  let durMins = 1440;
  let durVal = 1;
  let durUnit = "days";

  const selDur = document.getElementById("selDuration").value;
  if (selDur === "custom") {
    durVal = parseFloat(document.getElementById("inpCustomDurationVal").value) || 1;
    durUnit = document.getElementById("selCustomDurationUnit").value;
    const multMap = {
      seconds: 1 / 60,
      minutes: 1,
      hours: 60,
      days: 1440,
      weeks: 10080,
      months: 43200
    };
    durMins = durVal * (multMap[durUnit] || 1);
  } else {
    durMins = parseFloat(selDur) || 1440;
    durVal = durMins >= 1440 ? Math.floor(durMins / 1440) : durMins;
    durUnit = durMins >= 1440 ? "days" : (durMins < 1 ? "seconds" : "minutes");
  }

  const maxPos = parseInt(document.getElementById("selMaxPositions").value) || 10;
  const riskProf = document.querySelector("input[name='riskProfile']:checked")?.value || "MODERATE";
  const stopLossInp = document.getElementById("inpStopLossPct");
  let stopLossPct = stopLossInp ? parseFloat(stopLossInp.value) : 10;
  if (isNaN(stopLossPct) || stopLossPct <= 0) {
    stopLossPct = 10;
  }
  const targetInp = document.getElementById("inpTargetPct");
  let targetPct = targetInp && targetInp.value.trim() !== "" ? parseFloat(targetInp.value) : null;
  if (targetPct !== null && (isNaN(targetPct) || targetPct <= 0)) {
    targetPct = null;
  }
  const autoStopOnExit = document.getElementById("chkAutoStopOnExit") ? document.getElementById("chkAutoStopOnExit").checked : false;

  return {
    user_name: currentUserName,
    ...(currentTradingMode === "real" ? {} : { initial_capital: cap }),
    instruments: instruments.length ? instruments : ["EQUITY"],
    market_caps: marketCaps.length ? marketCaps : ["LARGE_CAP", "MID_CAP", "SMALL_CAP"],
    market: market,
    trading_style: style,
    holding_duration_mins: durMins,
    duration_val: durVal,
    duration_unit: durUnit,
    max_open_positions: maxPos,
    risk_profile: riskProf,
    stop_loss_pct: stopLossPct,
    target_pct: targetPct,
    auto_stop_on_exit: autoStopOnExit
  };
}

async function onInstrumentChanged() {
  const checked = Array.from(document.querySelectorAll("input[name='instrument']:checked")).map(c => c.value);
  if (!checked.length) {
    showToast("Please select at least one trading instrument.", "warning");
    return;
  }
  await applyConfig();
}

async function onMarketCapChanged() {
  const checked = Array.from(document.querySelectorAll("input[name='market_cap']:checked")).map(c => c.value);
  if (!checked.length) {
    showToast("Please select at least one market cap segment.", "warning");
    return;
  }
  await applyConfig();
}

let isScanningSetups = false;
async function scanConfirmedSetups(btnEl = null, showFeedback = false) {
  if (isScanningSetups) return null;
  isScanningSetups = true;
  const btn = btnEl || document.getElementById("btnScanSetupsNow");
  if (btn) setButtonLoading(btn, true, "Scanning...");
  try {
    const cfg = getFormConfig();
    const res = await fetchPaperApi("/api/paper/session/scan", {
      method: "POST",
      body: JSON.stringify({
        user_name: currentUserName,
        instruments: cfg.instruments,
        market_caps: cfg.market_caps,
        trading_style: cfg.trading_style,
        risk_profile: cfg.risk_profile,
        force: Boolean(showFeedback || btnEl),
      })
    });
    if (res && Array.isArray(res.scanned_signals)) {
      if (res.state) {
        sessionState = res.state;
      } else if (sessionState) {
        sessionState.scanned_signals = res.scanned_signals;
      }
      renderScannedSetups(res.scanned_signals);
      if (showFeedback) {
        const n = res.count ?? res.scanned_signals.length;
        showToast(n > 0 ? `Detected ${n} confirmed 15-minute setups.` : "No confirmed 15-minute setup right now.", n > 0 ? "success" : "info");
      }
      return res;
    }
  } catch (err) {
    console.warn("Setup scan error:", err);
  } finally {
    isScanningSetups = false;
    if (btn) setButtonLoading(btn, false);
  }
  return null;
}

async function applyConfig(btnEl = null) {
  const slInp = document.getElementById("inpStopLossPct");
  const slVal = slInp ? parseFloat(slInp.value) : NaN;
  if (isNaN(slVal) || slVal <= 0) {
    showToast("Stop Loss (%) is mandatory for every trade (e.g. 10%).", "warning");
    if (slInp) slInp.focus();
    return;
  }
  const tpInp = document.getElementById("inpTargetPct");
  if (tpInp && tpInp.value.trim() !== "") {
    const tpVal = parseFloat(tpInp.value);
    if (isNaN(tpVal) || tpVal <= 0) {
      showToast("Target (%) must be a positive percentage or left blank.", "warning");
      tpInp.focus();
      return;
    }
  }

  return withActionLock("apply_config", async () => {
    const config = getFormConfig();
    const res = await fetchPaperApi("/api/paper/session/config", {
      method: "POST",
      body: JSON.stringify(config)
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Configuration saved for profile [${currentUserName}].`, "success");
      scanConfirmedSetups(null, false);
      await refreshLeaderboard();
    }
  }, btnEl, "Saving...");
}

// -------------------------------------------------------------------------
// SESSION CONTROL ACTIONS (USER-SPECIFIC)
// -------------------------------------------------------------------------

async function handleStartTrading() {
  const slInp = document.getElementById("inpStopLossPct");
  const slVal = slInp ? parseFloat(slInp.value) : NaN;
  if (isNaN(slVal) || slVal <= 0) {
    showToast("Stop Loss (%) is mandatory for every trade (e.g. 10%).", "warning");
    if (slInp) slInp.focus();
    return;
  }
  const tpInp = document.getElementById("inpTargetPct");
  if (tpInp && tpInp.value.trim() !== "") {
    const tpVal = parseFloat(tpInp.value);
    if (isNaN(tpVal) || tpVal <= 0) {
      showToast("Target (%) must be a positive percentage or left blank.", "warning");
      tpInp.focus();
      return;
    }
  }

  const btn = document.getElementById("btnStart");
  return withActionLock("engine_start", async () => {
    const config = getFormConfig();
    const res = await fetchPaperApi("/api/paper/session/start", {
      method: "POST",
      body: JSON.stringify(config)
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`AI Auto Paper Trading started for [${currentUserName}].`, "success");
      await refreshLeaderboard();
    } else if (res && res.error) {
      showToast(res.error, "error");
    }
  }, btn, "Starting Engine...");
}

async function handlePauseTrading() {
  const btn = document.getElementById("btnPause");
  return withActionLock("engine_pause", async () => {
    const res = await fetchPaperApi("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, action: "pause" })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Engine paused for [${currentUserName}].`);
      await refreshLeaderboard();
    }
  }, btn, "Pausing...");
}

async function handleResumeTrading() {
  const btn = document.getElementById("btnResume");
  return withActionLock("engine_resume", async () => {
    const res = await fetchPaperApi("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, action: "resume" })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Engine resumed for [${currentUserName}].`, "success");
      await refreshLeaderboard();
    } else if (res && res.error) {
      showToast(res.error, "error");
    }
  }, btn, "Resuming...");
}

async function handleStopNewTrades() {
  const btn = document.getElementById("btnStopNew");
  return withActionLock("engine_stop_new", async () => {
    const res = await fetchPaperApi("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, action: "stop_new_trades" })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Stopped new entries for [${currentUserName}]. Monitoring open positions.`);
      await refreshLeaderboard();
    }
  }, btn, "Stopping...");
}

function confirmCloseAll() {
  document.getElementById("modalCloseAll").classList.add("active");
}

async function executeCloseAllConfirmed() {
  const btn = document.getElementById("btnConfirmCloseAll");
  return withActionLock("engine_close_all", async () => {
    const res = await fetchPaperApi("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, action: "close_all" })
    });
    closeModal("modalCloseAll");
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`All positions closed for [${currentUserName}].`, "info");
      await fetchAndRenderAnalytics();
      await refreshLeaderboard();
    } else if (res && res.error) {
      showToast(res.error, "error");
    }
  }, btn, "Closing Positions...");
}

function confirmResetSession() {
  document.getElementById("modalReset").classList.add("active");
}

async function executeResetConfirmed() {
  const btn = document.getElementById("btnConfirmReset");
  return withActionLock("engine_reset", async () => {
    const cap = parseFloat(document.getElementById("inpCapital").value) || 100000;
    const res = await fetchPaperApi("/api/paper/session/control", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, action: "reset", initial_capital: cap })
    });
    closeModal("modalReset");
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Session reset to ₹${cap.toLocaleString('en-IN')} for [${currentUserName}].`, "info");
      await fetchAndRenderAnalytics();
      await refreshLeaderboard();
    }
  }, btn, "Resetting Session...");
}

async function manualClosePosition(tradeId, btnEl = null) {
  const btn = btnEl || document.getElementById(`btnExit_${tradeId}`);
  return withActionLock(`close_pos_${tradeId}`, async () => {
    const res = await fetchPaperApi("/api/paper/manual-close", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, trade_id: tradeId })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`Position closed manually.`, "success");
      await fetchAndRenderAnalytics();
      await refreshLeaderboard();
    } else if (res && res.error) {
      showToast(res.error, "error");
    }
  }, btn, "Exiting...");
}

window._activePositionsById = window._activePositionsById || {};
let _editingTradeId = null;
let _editPosMode = "price";

function setEditPosMode(mode) {
  _editPosMode = mode === "pct" ? "pct" : "price";
  const pDiv = document.getElementById("editPosPriceInputs");
  const pctDiv = document.getElementById("editPosPctInputs");
  const btnP = document.getElementById("btnEditModePrice");
  const btnPct = document.getElementById("btnEditModePct");
  if (pDiv) pDiv.style.display = _editPosMode === "price" ? "grid" : "none";
  if (pctDiv) pctDiv.style.display = _editPosMode === "pct" ? "grid" : "none";
  if (btnP) btnP.classList.toggle("active", _editPosMode === "price");
  if (btnPct) btnPct.classList.toggle("active", _editPosMode === "pct");
}

function openEditPositionModal(tradeId) {
  const pos = (window._activePositionsById || {})[tradeId];
  if (!pos) {
    showToast("Active position data not found. Please wait a second.", "warning");
    return;
  }
  _editingTradeId = tradeId;
  setEditPosMode("price");
  const symEl = document.getElementById("editPosSymbol");
  const sideEl = document.getElementById("editPosSide");
  const entryEl = document.getElementById("editPosEntry");
  const liveEl = document.getElementById("editPosLive");
  const badgeEl = document.getElementById("editPosOriginBadge");
  if (symEl) symEl.textContent = pos.symbol || "--";
  if (sideEl) sideEl.textContent = pos.side || "BUY";
  if (entryEl) entryEl.textContent = `₹${Number(pos.entry_price || 0).toFixed(2)}`;
  if (liveEl) liveEl.textContent = `₹${Number(pos.current_price || pos.entry_price || 0).toFixed(2)}`;
  if (badgeEl) {
    const isManual = String(pos.execution_type || "").toUpperCase() === "MANUAL";
    badgeEl.textContent = isManual ? "Manual" : "AI Auto";
  }

  const slInp = document.getElementById("inpEditSLPrice");
  const tpInp = document.getElementById("inpEditTPPrice");
  const slPctInp = document.getElementById("inpEditSLPct");
  const tpPctInp = document.getElementById("inpEditTPPct");
  if (slInp) slInp.value = Number(pos.stop_loss || 0).toFixed(2);
  if (tpInp) tpInp.value = pos.target_price ? Number(pos.target_price).toFixed(2) : "";

  const entry = Number(pos.entry_price || 0);
  if (slPctInp && entry > 0 && pos.stop_loss) {
    slPctInp.value = (Math.abs(entry - Number(pos.stop_loss)) / entry * 100).toFixed(1);
  }
  if (tpPctInp && entry > 0) {
    tpPctInp.value = pos.target_price ? (Math.abs(Number(pos.target_price) - entry) / entry * 100).toFixed(1) : "";
  }
  openModal("modalEditPosition");
}

function applyEditPreset(preset) {
  const pos = (window._activePositionsById || {})[_editingTradeId];
  if (!pos) return;
  const entry = Number(pos.entry_price || 0);
  const isBuy = String(pos.side || "BUY").toUpperCase() === "BUY";
  const slInp = document.getElementById("inpEditSLPrice");
  const tpInp = document.getElementById("inpEditTPPrice");
  const slPctInp = document.getElementById("inpEditSLPct");
  const tpPctInp = document.getElementById("inpEditTPPct");

  if (preset === "sl_breakeven" && entry > 0) {
    setEditPosMode("price");
    if (slInp) slInp.value = entry.toFixed(2);
  } else if (preset === "sl_5" || preset === "sl_10") {
    const pct = preset === "sl_5" ? 5 : 10;
    if (slPctInp) slPctInp.value = pct;
    if (slInp && entry > 0) slInp.value = Math.max(0.05, isBuy ? entry * (1 - pct / 100) : entry * (1 + pct / 100)).toFixed(2);
  } else if (preset === "tp_15" || preset === "tp_25") {
    const pct = preset === "tp_15" ? 15 : 25;
    if (tpPctInp) tpPctInp.value = pct;
    if (tpInp && entry > 0) tpInp.value = Math.max(0.05, isBuy ? entry * (1 + pct / 100) : entry * (1 - pct / 100)).toFixed(2);
  } else if (preset === "tp_open") {
    if (tpInp) tpInp.value = "";
    if (tpPctInp) tpPctInp.value = "";
  }
}

async function submitEditPosition() {
  if (!_editingTradeId) return;
  const btn = document.getElementById("btnSaveEditPosition");
  const payload = { user_name: currentUserName, trade_id: _editingTradeId };

  if (_editPosMode === "pct") {
    const slPct = document.getElementById("inpEditSLPct")?.value?.trim();
    const tpPct = document.getElementById("inpEditTPPct")?.value?.trim();
    if (!slPct || Number(slPct) <= 0) {
      showToast("Please enter a valid Stop-Loss % (> 0).", "warning");
      return;
    }
    payload.sl_pct = parseFloat(slPct);
    if (tpPct) {
      payload.target_pct = parseFloat(tpPct);
    } else {
      payload.clear_target = true;
    }
  } else {
    const slVal = document.getElementById("inpEditSLPrice")?.value?.trim();
    const tpVal = document.getElementById("inpEditTPPrice")?.value?.trim();
    if (!slVal || Number(slVal) <= 0) {
      showToast("Please enter a valid Stop-Loss price (> 0).", "warning");
      return;
    }
    payload.stop_loss = parseFloat(slVal);
    if (tpVal && Number(tpVal) > 0) {
      payload.target_price = parseFloat(tpVal);
    } else {
      payload.clear_target = true;
    }
  }

  return withActionLock(`modify_pos_${_editingTradeId}`, async () => {
    const res = await fetchPaperApi("/api/paper/position/modify", {
      method: "POST",
      body: JSON.stringify(payload)
    });
    if (res && res.ok && res.state) {
      closeModal("modalEditPosition");
      lastRenderedPositionsHash = "";
      updateUiWithState(res.state);
      showToast(res.message || "Trade SL & Target updated!", "success");
    } else {
      showToast((res && res.error) || "Could not update trade SL & Target.", "error");
    }
  }, btn, "Saving...");
}

async function testExpirePosition(tradeId, btnEl = null) {
  if (!tradeId) return;
  const btn = btnEl || document.getElementById(`btnExpire_${tradeId}`);
  return withActionLock(`expire_pos_${tradeId}`, async () => {
    showToast(`⚡ Simulating duration expiration for ${tradeId}...`, "info");
    const res = await fetchPaperApi("/api/paper/test-expire-position", {
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName, trade_id: tradeId })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      showToast(`⌛ Holding duration reached! Position auto-closed (TIME_EXPIRED).`, "success");
      await fetchAndRenderAnalytics();
      await refreshLeaderboard();
    } else if (res && res.error) {
      showToast(res.error, "error");
    }
  }, btn, "Expiring...");
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("active");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("active");
}

// -------------------------------------------------------------------------
// MANUAL OPTION ORDER SYSTEM (MANDATORY SL & FLEXIBLE TARGET)
// -------------------------------------------------------------------------

let currentManualOptType = "CE";
let lastManualQuote = null;
let manualQuoteDebounceTimer = null;

function getManualStrikeStep(sym) {
  const s = (sym || "").toUpperCase();
  if (s.includes("BANK")) return 100;
  if (s.includes("SENSEX")) return 100;
  if (s.includes("MIDCPNIFTY")) return 25;
  if (s.includes("NIFTY") || s.includes("FINNIFTY")) return 50;
  if (s === "RELIANCE" || s === "TCS" || s === "LT") return 20;
  return 50;
}

function openManualOrderModal() {
  const modal = document.getElementById("modalManualOrder");
  if (!modal) return;
  modal.classList.add("active");

  const symEl = document.getElementById("manualOrderSymbol");
  if (symEl && !symEl.value) {
    symEl.value = "NIFTY 50";
  }

  const strikeInp = document.getElementById("manualOrderStrike");
  if (strikeInp) {
    strikeInp.value = ""; // Clear strike so the fresh symbol's accurate ATM is resolved
  }

  const lotsInp = document.getElementById("manualOrderLots");
  if (lotsInp && (!lotsInp.value || parseInt(lotsInp.value) < 1)) {
    lotsInp.value = "1";
  }

  const availEl = document.getElementById("manualAvailBalDisplay");
  const btnSubmit = document.getElementById("btnSubmitManualOrder");
  if (typeof currentTradingMode !== "undefined" && currentTradingMode === "real") {
    if (availEl) {
      const realCash = document.getElementById("lblRealBrokerCash")?.textContent || "₹0.00";
      availEl.textContent = `${realCash} (Real Margin)`;
    }
    if (btnSubmit) {
      btnSubmit.innerHTML = `<i class="fa-solid fa-paper-plane"></i> Place Real Broker Trade`;
      btnSubmit.style.background = "#D5A64A";
    }
  } else {
    if (availEl) {
      const state = (typeof sessionState !== "undefined" && sessionState) ? sessionState : (window.currentSessionState || null);
      let bal = 100000;
      if (state && state.account) {
        bal = Number(state.account.cash_balance ?? state.account.available_balance ?? state.account.account_equity ?? 100000);
      } else {
        const eqText = document.getElementById("metricAccountEquity")?.textContent || "";
        const m = eqText.replace(/[^0-9.]/g, "");
        if (m && !isNaN(parseFloat(m))) {
          bal = parseFloat(m);
        }
      }
      availEl.textContent = `₹${bal.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }
    if (btnSubmit) {
      btnSubmit.innerHTML = `<i class="fa-solid fa-paper-plane"></i> Place Manual Paper Trade`;
      btnSubmit.style.background = "#D5A64A";
    }
  }

  onManualSymbolChange();
}

function setManualOptionType(type) {
  currentManualOptType = type === "PE" ? "PE" : "CE";
  const btnCe = document.getElementById("btnManualTypeCe");
  const btnPe = document.getElementById("btnManualTypePe");
  if (currentManualOptType === "CE") {
    if (btnCe) {
      btnCe.style.background = "rgba(213, 166, 74, 0.25)";
      btnCe.style.color = "var(--accent-green)";
      btnCe.style.border = "1px solid rgba(213, 166, 74, 0.5)";
      btnCe.style.fontWeight = "800";
    }
    if (btnPe) {
      btnPe.style.background = "transparent";
      btnPe.style.color = "var(--text-muted)";
      btnPe.style.border = "1px solid var(--border-subtle)";
      btnPe.style.fontWeight = "600";
    }
  } else {
    if (btnPe) {
      btnPe.style.background = "rgba(100, 116, 139, 0.25)";
      btnPe.style.color = "var(--accent-red)";
      btnPe.style.border = "1px solid rgba(100, 116, 139, 0.5)";
      btnPe.style.fontWeight = "800";
    }
    if (btnCe) {
      btnCe.style.background = "transparent";
      btnCe.style.color = "var(--text-muted)";
      btnCe.style.border = "1px solid var(--border-subtle)";
      btnCe.style.fontWeight = "600";
    }
  }
  updateManualContractTitle();
  fetchManualOptionQuote(false);
}

function updateManualContractTitle() {
  const symEl = document.getElementById("manualOrderSymbol");
  const strikeInp = document.getElementById("manualOrderStrike");
  const titleEl = document.getElementById("manualContractTitle");
  const sym = symEl ? symEl.value : "NIFTY 50";
  const strike = (strikeInp && strikeInp.value) ? strikeInp.value : (lastManualQuote?.strike || "ATM");
  if (titleEl) {
    titleEl.textContent = `${sym} ${strike} ${currentManualOptType}`;
  }
}

function onManualSymbolChange() {
  const symEl = document.getElementById("manualOrderSymbol");
  const sym = symEl ? symEl.value : "NIFTY 50";
  const step = getManualStrikeStep(sym);

  const stepHint = document.getElementById("manualStrikeStepHint");
  if (stepHint) stepHint.textContent = `Step: ${step} pts`;

  const strikeInp = document.getElementById("manualOrderStrike");
  if (strikeInp) {
    strikeInp.step = step;
    strikeInp.value = ""; // Reset strike so the new instrument's ATM strike is fetched
  }

  // Clear previous quote cache and show immediate loading state
  lastManualQuote = null;
  const titleEl = document.getElementById("manualContractTitle");
  if (titleEl) titleEl.textContent = `${sym} ATM ${currentManualOptType}`;
  const spotEl = document.getElementById("manualSpotBadge");
  if (spotEl) spotEl.textContent = "CMP: Loading...";
  const ltpEl = document.getElementById("manualLtpDisplay");
  if (ltpEl) ltpEl.textContent = "₹--";
  const expEl = document.getElementById("manualExpiryBadge");
  if (expEl) expEl.textContent = "Resolving Expiry...";

  fetchManualOptionQuote(true);
}

function adjustManualStrike(stepDelta) {
  const symEl = document.getElementById("manualOrderSymbol");
  const sym = symEl ? symEl.value : "NIFTY 50";
  const step = getManualStrikeStep(sym);
  const strikeInp = document.getElementById("manualOrderStrike");
  if (!strikeInp) return;

  let val = parseFloat(strikeInp.value);
  if (isNaN(val) || val <= 0) {
    val = lastManualQuote && lastManualQuote.spot_price ? lastManualQuote.spot_price : (lastManualQuote?.strike || 24500);
  }
  val = Math.round((val + (stepDelta * step)) / step) * step;
  strikeInp.value = val;
  updateManualContractTitle();
  debounceManualQuoteFetch();
}

function setManualStrikeToAtm() {
  if (lastManualQuote && lastManualQuote.spot_price) {
    const symEl = document.getElementById("manualOrderSymbol");
    const sym = symEl ? symEl.value : "NIFTY 50";
    const step = getManualStrikeStep(sym);
    const atm = Math.round(lastManualQuote.spot_price / step) * step;
    const strikeInp = document.getElementById("manualOrderStrike");
    if (strikeInp) {
      strikeInp.value = atm;
      updateManualContractTitle();
      fetchManualOptionQuote(true);
    }
  } else {
    fetchManualOptionQuote(true);
  }
}

function debounceManualQuoteFetch() {
  clearTimeout(manualQuoteDebounceTimer);
  updateManualContractTitle();
  manualQuoteDebounceTimer = setTimeout(() => {
    const strikeInp = document.getElementById("manualOrderStrike");
    const val = strikeInp ? parseFloat(strikeInp.value) : 0;
    // Only fetch quote if user has entered a realistic strike number (avoids premature queries while typing early digits)
    if (val >= 50) {
      fetchManualOptionQuote(false);
    }
  }, 500);
}

async function fetchManualOptionQuote(autoAtm = false) {
  const symEl = document.getElementById("manualOrderSymbol");
  const sym = symEl ? symEl.value : "NIFTY 50";
  const strikeInp = document.getElementById("manualOrderStrike");
  let strike = strikeInp ? strikeInp.value : "";
  const optType = currentManualOptType || "CE";

  const isUserEditing = strikeInp && (document.activeElement === strikeInp);
  const numStrike = parseFloat(strike);
  const queryStrike = (!isNaN(numStrike) && numStrike > 0) ? numStrike : "";

  const url = `/api/paper/option-quote?symbol=${encodeURIComponent(sym)}&strike=${encodeURIComponent(queryStrike)}&option_type=${encodeURIComponent(optType)}`;
  const data = await fetchPaperApi(url);
  if (!data || !data.ok) return;

  lastManualQuote = data;

  const spotEl = document.getElementById("manualSpotBadge");
  if (spotEl && data.spot_price) {
    spotEl.textContent = `CMP: ₹${Number(data.spot_price).toFixed(2)}`;
  }

  // Strictly preserve what the user is typing: never overwrite while user is focused/editing!
  if (strikeInp) {
    if (autoAtm || (!strikeInp.value && !isUserEditing)) {
      strikeInp.value = data.strike;
    }
  }
  updateManualContractTitle();

  const ltpEl = document.getElementById("manualLtpDisplay");
  if (ltpEl) ltpEl.textContent = `₹${(Number(data.premium) || 0).toFixed(2)}`;

  const lotSizeEl = document.getElementById("manualLotSizeDisplay");
  if (lotSizeEl) lotSizeEl.textContent = data.lot_size || 25;

  const lotMarginEl = document.getElementById("manualLotMarginDisplay");
  if (lotMarginEl) lotMarginEl.textContent = `₹${(Number(data.margin_1_lot) || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const expEl = document.getElementById("manualExpiryBadge");
  if (expEl) expEl.textContent = data.expiry_label || data.expiry || "Upcoming Expiry";

  // Auto-fill suggested SL
  const slInp = document.getElementById("manualOrderSl");
  if (slInp) {
    slInp.value = data.suggested_sl ? Number(data.suggested_sl).toFixed(2) : (Number(data.premium) * 0.8).toFixed(2);
  }

  // Auto-fill target if algo checkbox is checked
  const algoChk = document.getElementById("manualUseAlgoTarget");
  const targetInp = document.getElementById("manualOrderTarget");
  if (algoChk && algoChk.checked && targetInp) {
    targetInp.value = data.suggested_target ? Number(data.suggested_target).toFixed(2) : (Number(data.premium) * 1.36).toFixed(2);
  }

  updateManualOrderSummary();
}

function setManualLots(num) {
  const lotsInp = document.getElementById("manualOrderLots");
  if (lotsInp) {
    lotsInp.value = Math.max(1, parseInt(num) || 1);
    updateManualOrderSummary();
  }
}

function setManualSlPercentage(pct) {
  if (!lastManualQuote || !lastManualQuote.premium) return;
  const prem = Number(lastManualQuote.premium);
  const factor = 1.0 - (pct / 100.0);
  const slVal = Math.max(0.05, Math.round(prem * factor * 100) / 100);
  const slInp = document.getElementById("manualOrderSl");
  if (slInp) {
    slInp.value = slVal.toFixed(2);
    onManualSlInput();
  }
}

function onManualSlInput() {
  const algoChk = document.getElementById("manualUseAlgoTarget");
  if (algoChk && algoChk.checked && lastManualQuote && lastManualQuote.premium) {
    const prem = Number(lastManualQuote.premium);
    const slInp = document.getElementById("manualOrderSl");
    const sl = parseFloat(slInp ? slInp.value : 0) || (prem * 0.8);
    const risk = Math.max(0.05, prem - sl);
    const target = prem + (risk * 1.80);
    const targetInp = document.getElementById("manualOrderTarget");
    if (targetInp) {
      targetInp.value = target.toFixed(2);
    }
  }
  updateManualOrderSummary();
}

function toggleManualAlgoTarget() {
  const algoChk = document.getElementById("manualUseAlgoTarget");
  const targetInp = document.getElementById("manualOrderTarget");
  const rrBadge = document.getElementById("manualRrBadge");

  if (algoChk && algoChk.checked) {
    if (targetInp) {
      targetInp.readOnly = false;
      targetInp.placeholder = "Auto-calculated with 1.80R";
    }
    if (rrBadge) {
      rrBadge.textContent = "1.80R Algo";
      rrBadge.style.background = "rgba(213, 166, 74, 0.2)";
      rrBadge.style.color = "var(--accent-green)";
    }
    onManualSlInput();
  } else {
    if (targetInp) {
      targetInp.readOnly = false;
      targetInp.placeholder = "Enter custom target price";
    }
    if (rrBadge) {
      rrBadge.textContent = "Custom Target";
      rrBadge.style.background = "var(--accent-blue-dim)";
      rrBadge.style.color = "var(--accent-blue)";
    }
    updateManualOrderSummary();
  }
}

function updateManualOrderSummary() {
  if (!lastManualQuote) return;
  const prem = Number(lastManualQuote.premium) || 0;
  const lotSize = Number(lastManualQuote.lot_size) || 25;
  const lotsInp = document.getElementById("manualOrderLots");
  const lots = Math.max(1, parseInt(lotsInp ? lotsInp.value : 1) || 1);
  const totalQty = lots * lotSize;

  const qtyBadge = document.getElementById("manualTotalQtyBadge");
  if (qtyBadge) qtyBadge.textContent = `Total Qty: ${totalQty} (${lots} lot${lots > 1 ? 's' : ''})`;

  const totalMargin = prem * totalQty;
  const reqMarginEl = document.getElementById("manualTotalReqMargin");
  if (reqMarginEl) reqMarginEl.textContent = `₹${totalMargin.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const slValPreview = Number(document.getElementById("manualOrderSl")?.value || 0);
  if (prem > 0 && totalQty > 0) {
    fetchPaperApi("/api/paper/preview-order", {
      method: "POST",
      body: JSON.stringify({ instrument_type: "INDEX_OPTIONS", side: "BUY", entry_price: prem, stop_loss: slValPreview, quantity: totalQty })
    }).then(p => {
      if (p && p.ok) {
        const chEl = document.getElementById("manualSummaryCharges");
        const beEl = document.getElementById("manualSummaryBreakeven");
        if (chEl) chEl.textContent = `₹${Number(p.roundtrip_charges || p.estimated_charges || 0).toFixed(2)}`;
        if (beEl) beEl.textContent = `₹${Number(p.breakeven_price || prem).toFixed(2)}`;
      }
    }).catch(() => {});
  }

  const slInp = document.getElementById("manualOrderSl");
  const sl = parseFloat(slInp ? slInp.value : 0) || 0;
  const riskPerShare = Math.max(0, prem - sl);
  const totalRisk = riskPerShare * totalQty;

  const riskEl = document.getElementById("manualRiskPerShare");
  if (riskEl) riskEl.textContent = `Risk: -₹${riskPerShare.toFixed(2)}/sh`;

  const lossEl = document.getElementById("manualSummaryLoss");
  if (lossEl) lossEl.textContent = `-₹${totalRisk.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const targetInp = document.getElementById("manualOrderTarget");
  const target = parseFloat(targetInp ? targetInp.value : 0) || 0;
  const rewardPerShare = Math.max(0, target - prem);
  const totalReward = rewardPerShare * totalQty;

  const rewardEl = document.getElementById("manualRewardPerShare");
  if (rewardEl) rewardEl.textContent = `Gain: +₹${rewardPerShare.toFixed(2)}/sh`;

  const gainEl = document.getElementById("manualSummaryGain");
  if (gainEl) gainEl.textContent = `+₹${totalReward.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const rrEl = document.getElementById("manualSummaryRr");
  if (rrEl) {
    if (riskPerShare > 0 && rewardPerShare > 0) {
      const rr = (rewardPerShare / riskPerShare).toFixed(2);
      rrEl.textContent = `${rr}:1`;
    } else {
      rrEl.textContent = "--";
    }
  }
}

async function submitManualOrder() {
  const symEl = document.getElementById("manualOrderSymbol");
  const sym = symEl ? symEl.value : "NIFTY 50";
  const strikeInp = document.getElementById("manualOrderStrike");
  const strike = strikeInp ? parseFloat(strikeInp.value) : 0;
  const optType = currentManualOptType || "CE";

  if (!strike || strike <= 0) {
    showToast("Please enter a valid numeric strike price.", "error");
    return;
  }

  const slInp = document.getElementById("manualOrderSl");
  const sl = parseFloat(slInp ? slInp.value : 0) || 0;
  const prem = lastManualQuote ? Number(lastManualQuote.premium) : 0;

  if (!sl || sl <= 0) {
    showToast("Stop-Loss (SL) is strictly mandatory. Please set an SL price.", "error");
    if (slInp) slInp.focus();
    return;
  }

  if (prem > 0 && sl >= prem) {
    showToast(`Stop-Loss (₹${sl.toFixed(2)}) must be strictly less than the entry premium (₹${prem.toFixed(2)}).`, "error");
    if (slInp) slInp.focus();
    return;
  }

  const algoChk = document.getElementById("manualUseAlgoTarget");
  const isAlgo = algoChk ? algoChk.checked : true;
  const targetInp = document.getElementById("manualOrderTarget");
  const target = parseFloat(targetInp ? targetInp.value : 0) || 0;

  if (!isAlgo && (!target || target <= prem)) {
    showToast(`Custom target price (₹${target.toFixed(2)}) must be greater than current premium (₹${prem.toFixed(2)}).`, "error");
    if (targetInp) targetInp.focus();
    return;
  }

  const lotsInp = document.getElementById("manualOrderLots");
  const lots = Math.max(1, parseInt(lotsInp ? lotsInp.value : 1) || 1);

  const payload = {
    user_name: currentUserName,
    base_symbol: sym,
    strike: strike,
    option_type: optType,
    stop_loss: sl,
    target_price: target,
    algo_target: isAlgo,
    lots: lots,
    holding_duration_mins: 1440
  };

  const btn = document.getElementById("btnSubmitManualOrder");

  // Real live broker execution route
  if (typeof currentTradingMode !== "undefined" && currentTradingMode === "real") {
    if (!activeBrokerData || !activeBrokerData.connected) {
      showToast("No active live broker connected. Please connect Zerodha, Angel One, Dhan, or Upstox first.", "error");
      return;
    }
    const lotSize = (lastManualQuote && lastManualQuote.lot_size) ? Number(lastManualQuote.lot_size) : 25;
    const totalQty = lots * lotSize;
    const formattedSym = `${sym} ${strike} ${optType}`;

    return withActionLock("submit_real_order", async () => {
      const res = await fetchPaperApi("/api/broker/order/place", {
        method: "POST",
        body: JSON.stringify({
          user: currentUserName,
          symbol: formattedSym,
          side: "BUY",
          quantity: totalQty,
          product: "MIS",
          order_type: "MARKET",
          price: prem,
          stop_loss: sl,
          target: isAlgo ? 0 : target
        })
      });

      if (res && (res.ok || res.success)) {
        closeModal("modalManualOrder");
        const oid = (res.order && res.order.order_id) || res.order_id || "OK";
        showToast(`Real broker order placed: ${formattedSym} (${totalQty} Qty, ID: ${oid})`, "success");
        if (typeof appendRealTerminalLog === "function") {
          appendRealTerminalLog("ORDER", `${formattedSym} BUY ${totalQty} Qty placed (SL ₹${sl.toFixed(2)}, ID: ${oid})`);
        }
        await Promise.all([fetchBrokerPositions(), fetchBrokerFunds(), fetchBrokerOrders()]);
      } else {
        const err = res && res.error ? res.error : "Failed to place order on broker exchange.";
        showToast(err, "error");
      }
    }, btn, "Executing on Broker...");
  }

  // Paper trading simulation route
  return withActionLock("submit_manual_order", async () => {
    const res = await fetchPaperApi("/api/paper/manual-order", {
      method: "POST",
      body: JSON.stringify(payload)
    });

    if (res && (res.ok || res.success)) {
      closeModal("modalManualOrder");
      showToast(`🎯 Manual trade filled: ${sym} ${strike} ${optType} (SL: ₹${sl.toFixed(2)})`, "success");
      if (res.state) {
        updateUiWithState(res.state);
      }
      if (typeof tickPaperEngine === "function") {
        await tickPaperEngine(true);
      }
      await refreshLeaderboard();
      await fetchAndRenderAnalytics();
    } else {
      const err = res && res.error ? res.error : "Failed to place manual order. Please check inputs and virtual balance.";
      showToast(err, "error");
    }
  }, btn, "Executing...");
}

function setLeaderboardMode(mode) {
  currentLbMode = mode || "mix";
  currentLeaderboardPage = 1;

  const btnMix = document.getElementById("btnLbModeMix");
  const btnAi = document.getElementById("btnLbModeAi");
  const btnMan = document.getElementById("btnLbModeManual");

  if (btnMix) btnMix.classList.toggle("active", currentLbMode === "mix");
  if (btnAi) btnAi.classList.toggle("active", currentLbMode === "ai_only");
  if (btnMan) btnMan.classList.toggle("active", currentLbMode === "manual_only");

  refreshLeaderboard();
}

// -------------------------------------------------------------------------
// PROFILE MANAGEMENT & MULTI-USER LOGIC (MONGODB ATLAS)
// -------------------------------------------------------------------------

function openCreateProfileModal() {
  document.getElementById("modalCreateProfile").classList.add("active");
  const input = document.getElementById("newProfName");
  if (input) {
    input.value = "";
    input.focus();
  }
}

async function submitCreateProfile() {
  const nameInput = document.getElementById("newProfName").value.trim();
  if (!nameInput) {
    showToast("Please enter a valid profile name.", "error");
    return;
  }
  const cap = parseFloat(document.getElementById("newProfCapital").value) || 100000;
  const insts = Array.from(document.querySelectorAll("input[name='newProfInst']:checked")).map(c => c.value);
  if (!insts.length) {
    showToast("Please select at least one instrument for this profile.", "error");
    return;
  }
  const style = document.getElementById("newProfStyle").value;
  const risk = document.getElementById("newProfRisk").value;

  const payload = {
    user_name: nameInput,
    initial_capital: cap,
    instruments: insts,
    trading_style: style,
    risk_profile: risk,
    holding_duration_mins: (style === "HIGH_WINRATE" || style === "INTRADAY") ? 15 : (style === "SWING" ? 1440 : 10080),
  };

  const btn = document.getElementById("btnSubmitCreateProfile");
  return withActionLock("create_profile", async () => {
    const res = await fetchPaperApi("/api/paper/profiles/create", {
      method: "POST",
      body: JSON.stringify(payload)
    });

    if (res && (res.ok || res.profile)) {
      closeModal("modalCreateProfile");
      document.getElementById("createProfileForm").reset();
      showToast(`Profile [${nameInput}] created and saved.`, "success");
      await loadProfilesList();
      await switchUserProfile(nameInput);
    } else if (res && res.error && res.error.toLowerCase().includes("already exists")) {
      // If profile was already registered, gracefully switch to it
      closeModal("modalCreateProfile");
      document.getElementById("createProfileForm").reset();
      showToast(`Profile [${nameInput}] already exists. Switched to it.`, "info");
      await loadProfilesList();
      await switchUserProfile(nameInput);
    } else {
      showToast(res && res.error ? res.error : "Failed to create profile. Server may be warming up, please retry in a moment.", "error");
    }
  }, btn, "Creating...");
}

function formatInstrumentLabel(code) {
  if (code === "INDEX_FUTURES") return "Index Fut";
  if (code === "STOCK_FUTURES") return "Stock Fut";
  if (code === "INDEX_OPTIONS") return "Index Opt";
  if (code === "STOCK_OPTIONS") return "Stock Opt";
  if (code === "EQUITY") return "Stocks";
  return code.replace("INDEX_", "").replace("STOCK_", "");
}

let isProfilesFetching = false;
async function loadProfilesList() {
  if (isProfilesFetching) return;
  isProfilesFetching = true;
  try {
    const data = await fetchPaperApi("/api/paper/profiles");
    const sel = document.getElementById("selUserProfile");
    if (!data || !sel) return;

    const rawList = Array.isArray(data) ? data : (Array.isArray(data.profiles) ? data.profiles : []);
    const current = currentUserName;
    const allowed = isAdminCanSwitch();
    const u = getLoggedInUser();
    let profiles = [...rawList];
    if (!allowed) {
      profiles = profiles.filter(p => p.user_name === current);
    }
    if (current && !profiles.some(p => p.user_name === current)) {
      profiles.unshift({ user_name: current, trading_style: "HIGH_WINRATE", instruments: [] });
    }
    sel.innerHTML = profiles.map(p => {
      const isSel = p.user_name === current ? "selected" : "";
      const styleLabel = p.trading_style || "PORTFOLIO";
      const instShort = (p.instruments || []).map(formatInstrumentLabel).join(", ");
      const displayLabel = (!allowed && u && u.full_name) ? u.full_name : p.user_name;
      return `<option value="${escapeHtml(p.user_name)}" ${isSel}>${escapeHtml(displayLabel)} (${escapeHtml(styleLabel)} • ${escapeHtml(instShort || 'All')})</option>`;
    }).join("");
    if (current) sel.value = current;
    applyRoleSwitchLockUI();
  } finally {
    isProfilesFetching = false;
  }
}

async function onProfileDropdownChange(newVal) {
  if (!isAdminCanSwitch()) {
    const sel = document.getElementById("selUserProfile");
    if (sel) sel.value = currentUserName;
    showToast("View Only: Only Super Admin & Admin can switch users.", "warning");
    return;
  }
  if (newVal && newVal !== currentUserName) {
    await switchUserProfile(newVal);
  }
}

async function switchUserProfile(newUserName, btnEl = null) {
  if (!newUserName) return;
  if (!isAdminCanSwitch() && newUserName !== currentUserName) {
    showToast("View Only: Only Super Admin & Admin can switch users.", "warning");
    return;
  }
  const sel = document.getElementById("selUserProfile");
  const spinner = document.getElementById("profileLoadingSpinner");

  return withActionLock(`switch_profile_${newUserName}`, async () => {
    if (sel) sel.disabled = true;
    if (spinner) spinner.style.display = "inline-flex";

    try {
      currentUserName = newUserName.trim();
      localStorage.setItem("fingroww_paper_user", currentUserName);
      
      if (sel) sel.value = currentUserName;

      // Fetch this user's state from backend (MongoDB Atlas)
      const state = await fetchPaperApi(`/api/paper/session/state?user=${encodeURIComponent(currentUserName)}`);
      if (state) {
        updateUiWithState(state);
        syncConfigFormWithState(state);
        if (!state.scanned_signals || state.scanned_signals.length === 0) {
          setTimeout(() => scanConfirmedSetups(null, false), 600);
        }
      }
      await fetchAndRenderAnalytics();
      await refreshLeaderboard();
      await refreshBrokerStatus();
      showToast(`Switched active profile to [${currentUserName}].`);
    } finally {
      if (sel) sel.disabled = false;
      if (spinner) spinner.style.display = "none";
    }
  }, btnEl, "Switching...");
}

function syncConfigFormWithState(state) {
  if (!state || !state.config) return;
  const cfg = state.config;

  // Capital input (preserve virtual capital setting even when REAL broker balance is shown on account cards)
  if (document.getElementById("inpCapital")) {
    const cap = (state.account && state.account.virtual_initial_capital != null)
      ? state.account.virtual_initial_capital
      : (cfg.initial_capital || (state.account ? state.account.initial_capital : 100000));
    document.getElementById("inpCapital").value = cap;
    document.querySelectorAll(".preset-chips .chip-btn").forEach(b => {
      b.classList.toggle("active", b.textContent.includes(Math.round(cap/1000) + "k") || (cap === 100000 && b.textContent.includes("1 Lakh")));
    });
  }

  // Instrument checkboxes (protect from being overwritten while user is interacting)
  const isInteractingWithInst = document.activeElement && document.activeElement.name === "instrument";
  const insts = cfg.instruments || ["EQUITY"];
  if (!isInteractingWithInst) {
    document.querySelectorAll("input[name='instrument']").forEach(cb => {
      cb.checked = insts.includes(cb.value);
    });
  }

  // Market Cap checkboxes (protect from being overwritten while user is interacting)
  const isInteractingWithMarketCap = document.activeElement && document.activeElement.name === "market_cap";
  const mcaps = cfg.market_caps || ["LARGE_CAP", "MID_CAP", "SMALL_CAP"];
  if (!isInteractingWithMarketCap) {
    document.querySelectorAll("input[name='market_cap']").forEach(cb => {
      cb.checked = mcaps.includes(cb.value);
    });
  }

  // Market & Style
  if (document.getElementById("selMarket")) document.getElementById("selMarket").value = cfg.market || "NSE";
  if (document.getElementById("selStyle")) document.getElementById("selStyle").value = cfg.trading_style || "HIGH_WINRATE";

  // Duration
  const durMins = (cfg.holding_duration_mins !== undefined && cfg.holding_duration_mins !== null) ? cfg.holding_duration_mins : 1440;
  const selDur = document.getElementById("selDuration");
  if (selDur) {
    const matchOpt = Array.from(selDur.options).some(o => o.value == durMins);
    if (matchOpt) {
      selDur.value = durMins;
      document.getElementById("customDurationBox").style.display = "none";
    } else {
      selDur.value = "custom";
      document.getElementById("customDurationBox").style.display = "flex";
      document.getElementById("inpCustomDurationVal").value = durMins >= 1440 ? Math.floor(durMins / 1440) : durMins;
      document.getElementById("selCustomDurationUnit").value = durMins >= 1440 ? "days" : "minutes";
    }
  }

  // Risk profile radio
  const rp = cfg.risk_profile || "MODERATE";
  const rRadio = document.querySelector(`input[name='riskProfile'][value='${rp}']`);
  if (rRadio) rRadio.checked = true;

  // Max positions & Risk guardrails (Stop Loss %, Target %, Auto-Stop)
  if (document.getElementById("selMaxPositions")) document.getElementById("selMaxPositions").value = cfg.max_open_positions || 10;
  if (document.getElementById("inpStopLossPct")) {
    document.getElementById("inpStopLossPct").value = (cfg.stop_loss_pct !== undefined && cfg.stop_loss_pct !== null) ? cfg.stop_loss_pct : 10;
  }
  if (document.getElementById("inpTargetPct")) {
    document.getElementById("inpTargetPct").value = (cfg.target_pct !== undefined && cfg.target_pct !== null) ? cfg.target_pct : "";
  }
  if (document.getElementById("chkAutoStopOnExit")) document.getElementById("chkAutoStopOnExit").checked = !!cfg.auto_stop_on_exit;

  // Update HUD Characteristic Badges
  const tagInst = document.getElementById("tagProfileInstruments");
  if (tagInst) {
    const names = insts.map(i => formatInstrumentLabel(i)).join(" & ");
    tagInst.innerHTML = `<i class="fa-solid fa-layer-group"></i> ${names || 'Stocks'}`;
  }
  const tagStyle = document.getElementById("tagProfileStyle");
  if (tagStyle) {
    tagStyle.innerHTML = `<i class="fa-solid fa-bolt"></i> ${cfg.trading_style || 'HIGH_WINRATE'}`;
  }
  const tagRisk = document.getElementById("tagProfileRisk");
  if (tagRisk) {
    tagRisk.innerHTML = `<i class="fa-solid fa-shield"></i> ${cfg.risk_profile || 'Moderate'}`;
  }
}

// -------------------------------------------------------------------------
// LEADERBOARD RENDERER & STATS
// -------------------------------------------------------------------------

let currentLbFilter = "active";
let currentLbMode = "mix";
let currentLbPeriod = "today";
let currentLeaderboardPage = 1;

function setLeaderboardPeriod(period) {
  currentLbPeriod = period || "today";
  currentLeaderboardPage = 1;
  const ids = { today: "btnLbPeriodToday", week: "btnLbPeriodWeek", month: "btnLbPeriodMonth", all: "btnLbPeriodAll" };
  Object.entries(ids).forEach(([key, id]) => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", key === currentLbPeriod);
  });
  refreshLeaderboard();
}
const LEADERBOARD_PER_PAGE = 10;
let cachedLeaderboardList = [];

function setLeaderboardFilter(mode) {
  currentLbFilter = mode;
  currentLeaderboardPage = 1;
  const btnActive = document.getElementById("btnLbFilterActive");
  const btnAll = document.getElementById("btnLbFilterAll");
  if (btnActive && btnAll) {
    btnActive.classList.toggle("active-green", mode === "active");
    btnAll.classList.toggle("active", mode !== "active");
  }
  refreshLeaderboard();
}

async function refreshLeaderboard(btnEl = null) {
  const btn = btnEl || document.getElementById("btnRefreshLeaderboard");
  return withActionLock("refresh_leaderboard", async () => {
    const activeQuery = currentLbFilter === "active" ? "active_only=true&" : "";
    const url = `/api/paper/leaderboard?${activeQuery}mode=${encodeURIComponent(currentLbMode)}&period=${encodeURIComponent(currentLbPeriod)}`;
    const data = await fetchPaperApi(url);
    if (!data || !data.leaderboard) return;

    let lb = data.leaderboard;
    if (currentLbFilter === "active") {
      lb = lb.filter(p => p.status === "RUNNING" || p.status === "STOPPED_NEW_TRADES");
    }

    // Summary KPIs
    if (lb.length > 0) {
      const top = lb[0];
      document.getElementById("leadTopPerformerName").textContent = top.user_name || "Akshay";
      const net = top.net_pnl || 0;
      const topProfitEl = document.getElementById("leadTopPerformerProfit");
      topProfitEl.textContent = (net >= 0 ? "+" : "") + formatInr(net);
      topProfitEl.className = "lead-kpi-val " + (net >= 0 ? "val-green" : "val-red");
      document.getElementById("leadTopPerformerReturn").textContent = `${(top.return_pct || 0) >= 0 ? '+' : ''}${(top.return_pct || 0).toFixed(2)}% Return`;

      // Highest Win Rate
      const sortedByWinRate = [...lb].sort((a,b) => (b.win_rate || 0) - (a.win_rate || 0));
      const topWin = sortedByWinRate[0];
      document.getElementById("leadTopWinRateName").textContent = topWin.user_name || "--";
      document.getElementById("leadTopWinRateVal").textContent = `${(topWin.win_rate || 0).toFixed(1)}%`;
      document.getElementById("leadTopWinRateTrades").textContent = `${topWin.winning_trades || 0} Wins / ${topWin.losing_trades || 0} Losses`;

      // Total Capital Managed
      const totalCap = lb.reduce((sum, p) => sum + (p.account_equity || p.initial_capital || 0), 0);
      document.getElementById("leadTotalCapital").textContent = formatInr(totalCap);
      document.getElementById("leadActiveProfilesCount").textContent = `${lb.length} ${currentLbFilter === 'active' ? 'Active Running' : 'Registered'} Profiles`;

      // Active running engines
      const runningCount = lb.filter(p => p.status === "RUNNING").length;
      document.getElementById("leadRunningEnginesCount").textContent = runningCount;
    } else {
      document.getElementById("leadTopPerformerName").textContent = "None Running";
      const topProfitEl = document.getElementById("leadTopPerformerProfit");
      topProfitEl.textContent = "₹0.00";
      topProfitEl.className = "lead-kpi-val";
      document.getElementById("leadTopPerformerReturn").textContent = "+0.00% Return";

      document.getElementById("leadTopWinRateName").textContent = "--";
      document.getElementById("leadTopWinRateVal").textContent = "0.0%";
      document.getElementById("leadTopWinRateTrades").textContent = "0 Completed Trades";

      document.getElementById("leadTotalCapital").textContent = "₹0.00";
      document.getElementById("leadActiveProfilesCount").textContent = "0 Active Running Profiles";
      document.getElementById("leadRunningEnginesCount").textContent = "0";
    }

    cachedLeaderboardList = lb;
    const total = cachedLeaderboardList.length;
    const totalPages = Math.max(1, Math.ceil(total / LEADERBOARD_PER_PAGE));
    if (currentLeaderboardPage > totalPages) {
      currentLeaderboardPage = totalPages;
    }
    if (currentLeaderboardPage < 1) {
      currentLeaderboardPage = 1;
    }

    renderLeaderboardCurrentPage();
  }, btn, "Refreshing...");
}

function renderLeaderboardCurrentPage() {
  const tbody = document.getElementById("leaderboardTableBody");
  const paginationEl = document.getElementById("leaderboardTablePagination");
  const pageInfoEl = document.getElementById("leaderboardPaginationInfo");
  const pageIndEl = document.getElementById("leaderboardPageIndicator");
  const prevBtn = document.getElementById("btnPrevLeaderboardPage");
  const nextBtn = document.getElementById("btnNextLeaderboardPage");

  if (!tbody) return;

  const total = cachedLeaderboardList.length;
  if (total === 0) {
    tbody.innerHTML = `<tr>
      <td colspan="14" class="empty-table-state" style="padding:32px 16px;text-align:center;">
        <i class="fa-solid fa-robot" style="font-size:28px;color:var(--text-dim);margin-bottom:8px;display:inline-block;"></i>
        <div style="font-size:14.5px;font-weight:700;color:var(--text-main);">No Active Running Trader Profiles</div>
        <div style="font-size:12px;color:var(--text-muted);margin-top:4px;">
          ${currentLbFilter === "active"
            ? 'Showing only active running profiles. Start Auto Paper Trading above or switch to <strong>All Profiles</strong> to view paused/completed users.'
            : 'No trader profiles found yet. Create or start a profile above.'}
        </div>
        ${currentLbFilter === "active"
          ? '<button type="button" class="btn btn-sm btn-outline" onclick="setLeaderboardFilter(\'all\')" style="margin-top:12px;">View All Profiles</button>'
          : ''}
      </td>
    </tr>`;
    if (paginationEl) paginationEl.style.display = "none";
    return;
  }

  const totalPages = Math.max(1, Math.ceil(total / LEADERBOARD_PER_PAGE));
  if (currentLeaderboardPage < 1) currentLeaderboardPage = 1;
  if (currentLeaderboardPage > totalPages) currentLeaderboardPage = totalPages;

  if (paginationEl) {
    paginationEl.style.display = total > LEADERBOARD_PER_PAGE ? "flex" : "none";
  }

  const startIdx = (currentLeaderboardPage - 1) * LEADERBOARD_PER_PAGE;
  const endIdx = Math.min(startIdx + LEADERBOARD_PER_PAGE, total);
  const pageItems = cachedLeaderboardList.slice(startIdx, endIdx);

  if (pageInfoEl) {
    pageInfoEl.textContent = `Showing ${startIdx + 1}-${endIdx} of ${total} trader profiles (Page ${currentLeaderboardPage}/${totalPages})`;
  }
  if (pageIndEl) {
    pageIndEl.textContent = `${currentLeaderboardPage} / ${totalPages}`;
  }
  if (prevBtn) {
    prevBtn.disabled = currentLeaderboardPage <= 1;
  }
  if (nextBtn) {
    nextBtn.disabled = currentLeaderboardPage >= totalPages;
  }

  tbody.innerHTML = pageItems.map((p, localIdx) => {
    const rank = startIdx + localIdx + 1;
    let rankBadge = `<span class="rank-badge rank-badge-gen">${rank}</span>`;
    if (rank === 1) rankBadge = `<span class="rank-badge rank-badge-1">🥇 1</span>`;
    else if (rank === 2) rankBadge = `<span class="rank-badge rank-badge-2">🥈 2</span>`;
    else if (rank === 3) rankBadge = `<span class="rank-badge rank-badge-3">🥉 3</span>`;

    const isCurrent = p.user_name === currentUserName;
    const net = p.net_pnl || 0;
    const isProfit = net >= 0;
    const netColor = isProfit ? "var(--accent-green)" : "var(--accent-red)";
    const instBadges = (p.instruments || []).map(i => {
      const short = formatInstrumentLabel(i);
      return `<span style="font-size:10.5px;padding:2px 6px;border-radius: var(--radius-sm);background:var(--accent-red-dim);color:var(--text-muted);font-weight:700;">${short}</span>`;
    }).join(" ");

    const stClass = p.status === "RUNNING" ? "var(--accent-green)" : (p.status === "PAUSED" ? "var(--accent-gold)" : "var(--text-dim)");
    const rowHighlight = isCurrent ? `style="background:rgba(213, 166, 74, 0.08);border-left:3px solid var(--accent-blue);"` : "";

    return `<tr ${rowHighlight}>
      <td style="text-align:center;">${rankBadge}</td>
      <td>
        <div style="display:flex;align-items:center;gap:8px;">
          <strong style="color:var(--text-main);font-size:13.5px;">${escapeHtml(p.user_name)}</strong>
          ${isCurrent ? '<span style="font-size:10px;padding:1px 6px;border-radius: var(--radius-pill);background:var(--accent-blue-dim);color:var(--accent-blue);font-weight:800;">YOU</span>' : ''}
        </div>
        <div style="font-size:11px;color:var(--text-dim);">${p.badge || 'Trader'}</div>
        <div style="display:flex;gap:5px;align-items:center;margin-top:2px;font-size:10px;">
          <span style="color: var(--accent-gold-ink, #17243B);font-weight:700;" title="AI Algorithmic Auto Trades"><i class="fa-solid fa-robot"></i> ${p.total_ai_trades ?? p.ai_trades_count ?? 0}</span>
          <span style="color:var(--text-dim);">|</span>
          <span style="color: var(--accent-gold-ink, #17243B);font-weight:700;" title="User Initiated Manual Trades"><i class="fa-solid fa-hand-holding-dollar"></i> ${p.total_manual_trades ?? p.manual_trades_count ?? 0}</span>
        </div>
      </td>
      <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${instBadges || 'All'}</div></td>
      <td style="font-size:12px;font-weight:700;color:var(--accent-blue);">${p.trading_style || 'HIGH_WINRATE'}</td>
      <td style="font-size:11.5px;color:var(--text-muted);">${p.risk_profile || 'MODERATE'}</td>
      <td style="font-family:var(--font-mono);font-size:12.5px;">${formatInr(p.initial_capital)}</td>
      <td style="font-family:var(--font-mono);font-size:13px;font-weight:800;color:var(--text-main);">${formatInr(p.account_equity)}</td>
      <td style="font-family:var(--font-mono);font-size:13px;font-weight: 800;color:${netColor};">
        ${isProfit ? '+' : ''}${formatInr(net)}
      </td>
      <td style="font-family:var(--font-mono);font-weight:800;color:${netColor};">
        ${isProfit ? '+' : ''}${(p.return_pct || 0).toFixed(2)}%
      </td>
      <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-green);">
        ${(p.win_rate || 0).toFixed(1)}%
      </td>
      <td style="font-size:11.5px;color:var(--text-dim);">
        ${p.winning_trades || 0}W / ${p.losing_trades || 0}L
      </td>
      <td style="font-family:var(--font-mono);font-size:12px;color:var(--text-muted);">${(p.profit_factor || 0).toFixed(2)}</td>
      <td>
        <span style="display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:700;color:${stClass};">
          <span style="width:6px;height:6px;border-radius:50%;background:${stClass};"></span>
          ${p.status || 'IDLE'}
        </span>
      </td>
      <td style="text-align:center;">
        ${isCurrent ? 
          '<span style="font-size:11px;color:var(--accent-blue);font-weight:700;">Active</span>' : 
          (isAdminCanSwitch()
            ? `<button type="button" class="btn btn-sm btn-outline" data-user="${escapeHtml(p.user_name)}" onclick="switchUserProfile(this.dataset.user, this)" style="padding:3px 10px;font-size:11px;">
                <i class="fa-solid fa-arrow-right-arrow-left"></i> Switch
              </button>`
            : '<span style="font-size:11px;color:var(--text-dim);font-weight:600;"><i class="fa-solid fa-eye"></i> View Only</span>')
        }
      </td>
    </tr>`;
  }).join("");
}

function changeLeaderboardPage(delta) {
  const total = cachedLeaderboardList.length;
  const totalPages = Math.max(1, Math.ceil(total / LEADERBOARD_PER_PAGE));
  const newPage = currentLeaderboardPage + delta;
  if (newPage >= 1 && newPage <= totalPages) {
    currentLeaderboardPage = newPage;
    renderLeaderboardCurrentPage();
  }
}

// -------------------------------------------------------------------------
// UI RENDERING & REAL-TIME STATE SYNC
// -------------------------------------------------------------------------

function updateUiWithState(state) {
  if (!state) return;
  sessionState = state;
  try {
    if (state.user_name) {
      localStorage.setItem("fingroww_cached_state_" + state.user_name, JSON.stringify(state));
    }
  } catch (e) {}

  // Session User & ID in Hero HUD Card
  if (document.getElementById("lblSessionUser")) {
    document.getElementById("lblSessionUser").textContent = state.user_name || currentUserName;
  }
  if (document.getElementById("lblSessionId")) {
    document.getElementById("lblSessionId").textContent = state.session_id ? state.session_id.split("-").slice(0, 3).join("-") : 'PTS-ACTIVE';
  }
  const statusPill = document.getElementById("engineStatusPill");
  const statusText = document.getElementById("engineStatusText");
  const btnStart = document.getElementById("btnStart");
  const btnPause = document.getElementById("btnPause");
  const btnResume = document.getElementById("btnResume");

  const st = state.status || "IDLE";
  const stClass = "status-" + st.toLowerCase().replace(/_/g, "-");
  statusPill.className = "engine-status-badge " + stClass;

  let labelText = "ENGINE: " + st.replace(/_/g, " ");
  if (st === "COMPLETED") labelText = "COMPLETED (AUTO-STOPPED)";
  else if (st === "RUNNING") labelText = "AUTONOMOUS RUNNING";
  else if (st === "STOPPED_NEW_TRADES") labelText = "STOPPING (EXITING POSITIONS)";
  else if (st === "PAUSED") labelText = "TRADING PAUSED";
  else if (st === "IDLE") labelText = "ENGINE READY";
  if (st === "RUNNING" && currentMarketStatus && !currentMarketStatus.is_trading_hours) {
    labelText = currentMarketStatus.freshness === "STATUS_UNAVAILABLE"
      ? "MARKET STATUS UNAVAILABLE - TRADING BLOCKED"
      : "WAITING FOR NSE MARKET OPEN";
  }
  statusText.textContent = labelText;

  if (st === "RUNNING") {
    btnStart.style.display = "none";
    btnPause.style.display = "inline-flex";
    btnResume.style.display = "none";
  } else if (st === "PAUSED") {
    btnStart.style.display = "none";
    btnPause.style.display = "none";
    btnResume.style.display = "inline-flex";
  } else {
    btnStart.style.display = "inline-flex";
    btnPause.style.display = "none";
    btnResume.style.display = "none";
  }

  // Account Metrics
  const acc = state.account || {};
  // Circuit Breaker Banner update
  const cbBanner = document.getElementById("circuitBreakerBanner");
  const cb = state.circuit_breaker || {};
  const isCbTriggered = Boolean(cb.is_triggered || acc.is_circuit_breaker_triggered);
  if (cbBanner) {
    if (isCbTriggered) {
      cbBanner.style.display = "flex";
      const reasonEl = document.getElementById("circuitBreakerReasonText");
      if (reasonEl) reasonEl.textContent = cb.reason || "Daily Max Drawdown limit reached. Capital preservation active.";
      const pctBadge = document.getElementById("circuitBreakerPctBadge");
      if (pctBadge) pctBadge.textContent = `${Number(acc.max_drawdown_pct || 0).toFixed(1)}% Breached (Limit: ${cb.max_daily_drawdown_pct || 15}%)`;
    } else {
      cbBanner.style.display = "none";
    }
  }

  const initCapVal = (currentTradingMode === "real" && window.__realBrokerFunds && state.trading_mode !== "REAL")
    ? window.__realBrokerFunds.total
    : acc.initial_capital;
  const availBalVal = (currentTradingMode === "real" && window.__realBrokerFunds && state.trading_mode !== "REAL")
    ? window.__realBrokerFunds.avail
    : acc.available_balance;
  const allocMargVal = (currentTradingMode === "real" && window.__realBrokerFunds && state.trading_mode !== "REAL")
    ? window.__realBrokerFunds.used
    : acc.allocated_margin;
  document.getElementById("metricInitialCap").textContent = formatInr(initCapVal);
  document.getElementById("metricAvailableBal").textContent = formatInr(availBalVal);
  document.getElementById("metricAllocatedMargin").textContent = formatInr(allocMargVal);
  document.getElementById("metricActiveCount").textContent = `${state.active_positions_count || 0} Active Positions`;
  
  // Realized PnL
  const realEl = document.getElementById("metricRealizedPnl");
  const rVal = Number(acc.realized_pnl) || 0;
  realEl.textContent = (rVal > 0 ? "+" : "") + formatInr(rVal);
  realEl.className = "acc-val " + (rVal > 0 ? "val-green" : (rVal < 0 ? "val-red" : ""));
  const realCard = realEl.closest(".acc-card");
  if (realCard) {
    realCard.classList.toggle("is-profit-card", rVal > 0);
    realCard.classList.toggle("is-loss-card", rVal < 0);
  }

  // Unrealized PnL
  const unrealEl = document.getElementById("metricUnrealizedPnl");
  const uVal = Number(acc.unrealized_pnl) || 0;
  unrealEl.textContent = (uVal > 0 ? "+" : "") + formatInr(uVal);
  unrealEl.className = "acc-val " + (uVal > 0 ? "val-green" : (uVal < 0 ? "val-red" : ""));
  const unrealCard = unrealEl.closest(".acc-card");
  if (unrealCard) {
    unrealCard.classList.toggle("is-profit-card", uVal > 0);
    unrealCard.classList.toggle("is-loss-card", uVal < 0);
  }
  const unrealizedLabel = document.getElementById("metricUnrealizedLabel");
  if (unrealizedLabel) {
    unrealizedLabel.textContent = !currentMarketStatus
      || currentMarketStatus.freshness === "STATUS_UNAVAILABLE"
      ? "Last NSE quote — live market status unavailable"
      : currentMarketStatus.is_trading_hours
        ? "Live floating mark-to-market"
        : "Last NSE quote — market closed; P&L unchanged";
  }

  // Net Total PnL Hero Card
  const totEl = document.getElementById("metricTotalPnl");
  const tVal = Number(acc.total_pnl) || 0;
  totEl.textContent = (tVal > 0 ? "+" : "") + formatInr(tVal);
  totEl.className = "acc-val " + (tVal > 0 ? "val-green" : (tVal < 0 ? "val-red" : ""));

  const cardNetHero = document.getElementById("cardNetTotalPnl");
  if (cardNetHero) {
    if (tVal < 0) {
      cardNetHero.classList.add("is-loss");
    } else {
      cardNetHero.classList.remove("is-loss");
    }
  }

  const badgeNetPnl = document.getElementById("badgeNetPnl");
  if (badgeNetPnl) {
    badgeNetPnl.textContent = tVal >= 0 ? "Clean In-Pocket Profit" : "Net Loss After Taxes";
    badgeNetPnl.style.color = tVal >= 0 ? "var(--accent-green)" : "var(--accent-red)";
    badgeNetPnl.style.background = tVal >= 0 ? "var(--accent-green-dim)" : "var(--accent-red-dim)";
  }

  const retEl = document.getElementById("metricReturnPct");
  const retVal = acc.overall_return_pct || 0;
  retEl.textContent = `${retVal >= 0 ? "+" : ""}${retVal.toFixed(2)}% Overall Return`;
  retEl.style.color = retVal > 0 ? "var(--accent-green)" : (retVal < 0 ? "var(--accent-red)" : "var(--text-dim)");

  // Charges, Slippage & Live Formula Breakdown
  const chargesVal = Number(acc.total_charges) || 0;
  const grossVal = (acc.gross_pnl !== undefined && acc.gross_pnl !== null) ? Number(acc.gross_pnl) : (tVal + chargesVal);
  document.getElementById("metricCharges").textContent = formatInr(chargesVal);
  document.getElementById("metricSlippage").textContent = `Deducted from P&L | Slippage: ${formatInr(acc.total_slippage)}`;

  const formulaEl = document.getElementById("metricPnlFormula");
  if (formulaEl) {
    formulaEl.innerHTML = `<span style="opacity:0.85">Gross</span> ${(grossVal >= 0 ? "+" : "") + formatInr(grossVal)} &minus; <span style="opacity:0.85">Taxes</span> ${formatInr(chargesVal)} = <strong style="color:${tVal >= 0 ? 'var(--accent-green)' : 'var(--accent-red)'}">${(tVal >= 0 ? "+" : "") + formatInr(tVal)}</strong>`;
  }

  document.getElementById("metricAccountEquity").textContent = formatInr(acc.account_equity);
  document.getElementById("metricMaxDrawdown").textContent = `Max DD: ${(acc.max_drawdown_pct || 0).toFixed(2)}% (${formatInr(acc.max_drawdown_inr)})`;

  // Render Active Positions Table
  renderActivePositions(state.active_positions || []);

  // Render Decision Terminal Logs
  renderTerminalLogs(state.logs || []);

  // Render Scanned Setups
  renderScannedSetups(state.scanned_signals || []);

  // Render Closed Trades History + Insights
  renderTradeJournalInsights(state.recent_closed_trades || []);
  renderHistoryTable(state.recent_closed_trades || []);

  // Update Live Engine Health Banner & Desktop Alerts
  updateUserEngineHealthBanner(state);
  checkDesktopTradeNotifications(state.logs || []);
}

function formatRemainingTime(seconds) {
  if (seconds <= 0) return `<span style="color:var(--accent-gold);font-weight:800;animation:pulse 1s infinite;"><i class="fa-solid fa-hourglass-end fa-spin"></i> Auto-Exiting...</span>`;
  if (seconds < 60) return `<span>${seconds}s left</span>`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) {
    const s = seconds % 60;
    return `${mins}m ${s}s left`;
  }
  const hours = Math.floor(mins / 60);
  if (hours < 24) {
    const m = mins % 60;
    return `${hours}h ${m}m left`;
  }
  const days = Math.floor(hours / 24);
  if (days < 7) {
    const h = hours % 24;
    return `${days}d ${h}h left`;
  }
  const weeks = Math.floor(days / 7);
  if (days < 30) {
    const d = days % 7;
    return `${weeks}w ${d}d left`;
  }
  const months = Math.floor(days / 30);
  const d = days % 30;
  return `${months}mo ${d}d left`;
}

function updateLiveCountdowns() {
  const elements = document.querySelectorAll(".live-countdown-val");
  if (!elements || elements.length === 0) return;
  const now = Math.floor(Date.now() / 1000);
  let triggeredAutoExit = false;

  elements.forEach(el => {
    const targetTs = parseFloat(el.getAttribute("data-target")) || 0;
    if (targetTs <= 0) return;
    const remaining = Math.max(0, Math.floor(targetTs - now));
    el.innerHTML = formatRemainingTime(remaining);
    if (remaining <= 0 && !el.dataset.expiredPing) {
      el.dataset.expiredPing = "true";
      triggeredAutoExit = true;
    }
  });

  if (triggeredAutoExit) {
    // Instantly evaluate tick to close position on duration expiry
    pollSessionTick();
  }
}

function formatExpiryBadgeText(item) {
  if (!item) return "";
  if (item.expiry_label) return item.expiry_label;
  if (item.expiry_date) return `${item.expiry_kind || "Expiry"} (${item.expiry_date})`;
  return "";
}

function renderExpiryBadgeHtml(item, marginLeft = "5px") {
  const txt = formatExpiryBadgeText(item);
  if (!txt) return "";
  const isMonthly = (item.expiry_kind || "").toLowerCase() === "monthly" || txt.toLowerCase().startsWith("monthly");
  const cls = isMonthly ? "fg-chip fg-chip-monthly" : "fg-chip fg-chip-weekly";
  return `<span class="${cls}" style="margin-left:${marginLeft};">${txt}</span>`;
}

/* Warn when more than 30% of capital sits in one direction on one underlying. */
function renderConcentrationWarning(positions, tbody) {
  const host = tbody.closest("table") && tbody.closest("table").parentNode;
  if (!host) return;
  let box = document.getElementById("concentrationWarn");
  const acct = (sessionState && sessionState.account) || {};
  const capital = Number(acct.account_equity ?? acct.virtual_initial_capital ?? acct.initial_capital) || 0;
  const groups = {};
  (positions || []).forEach(p => {
    const used = Number(p.allocated_margin ?? p.used_amount) || (Number(p.entry_price) * Number(p.quantity)) || 0;
    const key = (p.base_symbol || p.symbol) + " " + (p.side || "BUY");
    groups[key] = (groups[key] || 0) + used;
  });
  const hot = capital > 0 ? Object.entries(groups).filter(([, v]) => v / capital > 0.30).map(([k, v]) => `${k}: ${(v / capital * 100).toFixed(0)}%`) : [];
  if (!hot.length) { if (box) box.remove(); return; }
  if (!box) {
    box = document.createElement("div"); box.id = "concentrationWarn"; box.setAttribute("role", "status");
    box.style.cssText = "margin:0 0 10px;padding:8px 12px;border:1px solid #d97706;border-radius:12px;background:rgba(217,119,6,.08);font-size:12px;font-weight:600";
    host.insertBefore(box, host.firstChild);
  }
  box.textContent = "Concentration: more than 30% of your capital is in one direction on the same stock or index (" + hot.join(", ") + "). One bad move would hit all of it.";
}

let lastRenderedPositionsHash = "";
function renderActivePositions(positions) {
  const posLen = (positions || []).length;
  const badge = document.getElementById("activePositionsBadge");
  if (badge) badge.textContent = `${posLen} Open`;
  const tabBadge = document.getElementById("tabOpenPosBadge");
  if (tabBadge) tabBadge.textContent = String(posLen);
  const tbody = document.getElementById("activeTradesBody");
  if (!tbody) return;
  renderConcentrationWarning(positions, tbody);

  window._activePositionsById = {};
  (positions || []).forEach(p => { if (p && p.trade_id) window._activePositionsById[p.trade_id] = p; });
  const hash = (positions || []).map(p => `${p.trade_id}_${p.current_price}_${p.unrealized_pnl}_${p.stop_loss}_${p.target_price}`).join("|");
  if (hash === lastRenderedPositionsHash) return;
  lastRenderedPositionsHash = hash;

  if (!positions || positions.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="14" class="empty-table-state">
          <i class="fa-solid fa-chart-simple"></i>
          <div>No active paper trades currently open.</div>
          <div style="font-size:12px;margin-top:4px;">Click "Start Auto Paper Trading" to let AI initiate trades based on confirmed setups.</div>
        </td>
      </tr>`;
    return;
  }

  tbody.innerHTML = positions.map(pos => {
    const isBuy = pos.side === "BUY";
    const pnl = pos.unrealized_pnl || 0;
    const pnlClass = pnl > 0 ? "val-green" : (pnl < 0 ? "val-red" : "");
    const sign = pnl > 0 ? "+" : "";

    // Target vs SL progress
    const entry = pos.entry_price;
    const curr = pos.current_price;
    const target = pos.target_price;
    const sl = pos.stop_loss;

    let progressPct = 50;
    if (target && target > 0) {
      if (isBuy) {
        if (curr >= target) progressPct = 100;
        else if (curr <= sl) progressPct = 0;
        else {
          const span = target - sl;
          if (span > 0) progressPct = Math.round(((curr - sl) / span) * 100);
        }
      } else {
        if (curr <= target) progressPct = 100;
        else if (curr >= sl) progressPct = 0;
        else {
          const span = sl - target;
          if (span > 0) progressPct = Math.round(((sl - curr) / span) * 100);
        }
      }
    } else {
      progressPct = curr >= entry ? 65 : Math.max(10, Math.round(((curr - sl) / Math.max(1, entry - sl)) * 50));
    }

    // Time elapsed / remaining
    const now = Math.floor(Date.now() / 1000);
    const remaining = Math.max(0, Math.floor(pos.target_exit_timestamp - now));
    const timeDisplay = formatRemainingTime(remaining);
    const totalDurationDisplay = pos.holding_duration_display || `${pos.holding_duration_mins}m`;

    const usedAmt = Number(pos.allocated_margin ?? pos.used_amount) || (Number(pos.entry_price) * Number(pos.quantity)) || 0;
    const usedSubtext = pos.product_type === 'CNC' ? 'Cash Deployed' : ((pos.instrument_type || '').includes('OPTION') ? 'Premium Paid' : 'Margin Used');

    return `
      <tr>
        <td style="font-family:var(--font-mono);font-weight:700;color:var(--text-muted);">${pos.trade_id}</td>
        <td>
          <div style="font-weight:800;color:var(--text-main);display:flex;align-items:center;flex-wrap:wrap;gap:4px;">
            <span>${pos.symbol}</span>
            ${renderExpiryBadgeHtml(pos)}
            ${pos.execution_type === 'MANUAL'
              ? '<span style="font-size:9.5px;padding:1px 5px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.2);color: var(--accent-gold-ink, #17243B);font-weight:800;"><i class="fa-solid fa-user"></i> Manual</span>'
              : '<span style="font-size:9.5px;padding:1px 5px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.2);color: var(--accent-gold-ink, #17243B);font-weight:800;"><i class="fa-solid fa-robot"></i> AI Auto</span>'}
          </div>
          <div style="font-size:11px;color:var(--text-dim);">${escapeHtml(pos.name)}</div>
          <div title="${pos.signal_rationale || ''}" style="font-size:10px;color:var(--accent-blue);">${pos.strategy || 'Paper trade'}</div>
        </td>
        <td>

          <span style="font-size:11px;padding:2px 6px;border-radius: var(--radius-sm);background:var(--bg-surface);border:1px solid var(--border-subtle);">${pos.instrument_type}</span>

          ${pos.product_type ? `<span style="font-size:10px;margin-left:4px;padding:1px 5px;border-radius: var(--radius-sm);background:${pos.product_type === 'CNC' ? 'var(--accent-blue-dim)' : 'rgba(100, 116, 139, 0.18)'};color:${pos.product_type === 'CNC' ? '#D5A64A' : '#64748B'};font-weight:700;">${pos.product_type}</span>` : ''}

        </td>
        <td><span class="trade-badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${pos.side}</span></td>
        <td style="font-family:var(--font-mono);">₹${(Number(pos.entry_price) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);font-weight:800;color:var(--text-main);">₹${(Number(pos.current_price) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);">${pos.quantity || 0} ${pos.lots ? `(${pos.lots}L)` : ''}</td>
        <td style="font-family:var(--font-mono);">
          <div style="font-weight:800;color:var(--accent-gold);">₹${usedAmt.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
          <div style="font-size:10px;color:var(--text-dim);">${usedSubtext}</div>
        </td>
        <td style="font-family:var(--font-mono);color:var(--accent-green);">
          ${pos.target_price ? `₹${(Number(pos.target_price) || 0).toFixed(2)}${pos.target_pct ? `<div style="font-size:10px;font-weight:700;color:var(--accent-green);">+${pos.target_pct}%</div>` : ''}` : '<span style="color:var(--text-dim);font-size:11px;">Open</span>'}
        </td>
        <td style="font-family:var(--font-mono);color:var(--accent-red);">
          ₹${(Number(pos.stop_loss) || 0).toFixed(2)}
          ${pos.stop_loss_pct ? `<div style="font-size:10px;font-weight:700;color:var(--accent-red);">-${pos.stop_loss_pct}%</div>` : ''}
          ${pos.trailing_label ? `<div style="font-size:9.5px;font-weight:800;color:${pos.trailing_state === 'PROFIT_LOCKED_MAX' || pos.trailing_state === 'PROFIT_LOCKED' ? 'var(--accent-green)' : (pos.trailing_state === 'BREAKEVEN' ? 'var(--accent-blue)' : 'var(--text-dim)')};margin-top:2px;">${pos.trailing_label}</div>` : ''}
        </td>
        <td style="font-size:12px;font-family:var(--font-mono);">
          <div class="live-countdown-val" data-target="${pos.target_exit_timestamp}" data-trade-id="${pos.trade_id}" style="font-weight:700;">${timeDisplay}</div>
          <div style="font-size:10.5px;color:var(--text-dim);">Plan: ${totalDurationDisplay}</div>
        </td>
        <td>
          <div class="progress-tp-sl" title="Target/SL Distance: ${progressPct}%">
            <div class="progress-fill" style="width:${progressPct}%;background:${progressPct >= 50 ? 'var(--accent-green)' : 'var(--accent-red)'}"></div>
          </div>
        </td>
        <td style="font-family:var(--font-mono);font-weight:800;" class="${pnlClass}">
          ${sign}₹${(Number(pnl) || 0).toFixed(2)}
          <div style="font-size:10.5px;font-weight:600;">(${sign}${(Number(pos.pnl_pct) || 0).toFixed(2)}%)</div>
        </td>
        <td>
          <div style="display:flex;gap:4px;align-items:center;">
            <button type="button" class="btn btn-sm btn-outline" style="padding:3px 6px;font-size:11px;color:var(--accent-blue);border-color:var(--border-card);"
                    title="View 15m Institutional Candlestick Chart" onclick="openCandlestickChart('${pos.base_symbol || pos.symbol}', ${pos.entry_price}, ${pos.target_price || 0}, ${pos.stop_loss || 0}, '${pos.strategy}', '${((pos.instrument_type || '').includes('OPTION') || (pos.instrument_type || '').includes('FUTURE')) ? '' : pos.trade_id}', '${pos.side || 'BUY'}')">
              <i class="fa-solid fa-chart-column"></i> Chart
            </button>
            <button type="button" id="btnEdit_${pos.trade_id}" class="btn btn-sm btn-outline" style="padding:3px 6px;font-size:11px;color:var(--accent-green);border-color:rgba(16, 185, 129, 0.35);"
                    title="Edit Stop-Loss &amp; Target" onclick="openEditPositionModal('${pos.trade_id}')">
              <i class="fa-solid fa-pen-to-square"></i> Edit
            </button>
            <button type="button" id="btnExpire_${pos.trade_id}" class="btn btn-sm btn-outline" style="padding:3px 6px;font-size:11px;color:var(--accent-gold);border-color:rgba(213, 166, 74, 0.4);" title="Simulate holding duration expiry right now" onclick="testExpirePosition('${pos.trade_id}', this)">
              <i class="fa-solid fa-bolt"></i> Expire
            </button>
            <button type="button" id="btnExit_${pos.trade_id}" class="btn btn-sm btn-outline" style="padding:3px 6px;font-size:11px;color:var(--accent-red);border-color:rgba(100, 116, 139, 0.3);"
                    title="Manual square-off" onclick="manualClosePosition('${pos.trade_id}', this)">
              <i class="fa-solid fa-xmark"></i> Exit
            </button>
          </div>
        </td>
      </tr>`;
  }).join("");
}

let lastRenderedLogsHash = "";
function renderTerminalLogs(logs) {
  const container = document.getElementById("terminalStream");
  if (!logs || logs.length === 0) return;
  const currentHash = logs.length + (logs[0]?.timestamp || "") + (logs[0]?.message || "");
  if (currentHash === lastRenderedLogsHash) return;
  lastRenderedLogsHash = currentHash;

  container.innerHTML = logs.map(l => {
    let typeClass = "st-sys";
    if (l.type.includes("START") || l.type.includes("FILLED")) typeClass = "st-order";
    else if (l.type.includes("BREAKEVEN") || l.type.includes("PROFIT_LOCK")) typeClass = "st-order";
    else if (l.type.includes("CLOSED") || l.type.includes("CLOSE") || l.type.includes("DURATION")) typeClass = "st-exit";
    else if (l.type.includes("CONFIG") || l.type.includes("SCAN")) typeClass = "st-scan";
    else if (l.type.includes("WARN") || l.type.includes("PAUSED")) typeClass = "st-warn";

    const tParts = (l.timestamp || "").split(" ");
    const timeStr = tParts[1] ? `[${tParts[1]}]` : "";

    return `
      <div class="stream-row">
        <span class="stream-time">${timeStr}</span>
        <span class="stream-type ${typeClass}">${l.type}</span>
        <span class="stream-msg">${escapeHtml(l.message)}</span>
      </div>`;
  }).join("");
}

let currentSetupPage = 1;
const SETUPS_PER_PAGE = 4;
let cachedScannedSetups = [];

function renderScannedSetups(setups) {
  cachedScannedSetups = setups || [];
  const total = cachedScannedSetups.length;
  const countEl = document.getElementById("lblScannedCount");
  const modeEl = document.getElementById("scannedRadarMode");

  if (countEl) {
    countEl.textContent = `${total} detected (All Confirmed)`;
  }

  if (modeEl) {
    const isLive = Boolean(currentMarketStatus && currentMarketStatus.is_trading_hours);
    modeEl.textContent = isLive ? "Live 15m Radar" : "Last Session Radar (Auto-Entry Paused)";
    modeEl.style.background = isLive ? "rgba(213, 166, 74, 0.15)" : "rgba(213, 166, 74, 0.15)";
    modeEl.style.color = isLive ? "var(--accent-green)" : "var(--accent-gold)";
  }

  const totalPages = Math.max(1, Math.ceil(total / SETUPS_PER_PAGE));
  if (currentSetupPage > totalPages) currentSetupPage = totalPages;
  if (currentSetupPage < 1) currentSetupPage = 1;

  renderSetupsCurrentPage();
}

function renderSetupsCurrentPage() {
  const list = document.getElementById("scannedSetupsList");
  const total = cachedScannedSetups.length;
  const totalPages = Math.max(1, Math.ceil(total / SETUPS_PER_PAGE));
  const paginationEl = document.getElementById("scannedSetupsPagination");
  const pageInfoEl = document.getElementById("scannedPaginationInfo");
  const pageIndEl = document.getElementById("scannedPageIndicator");
  const prevBtn = document.getElementById("btnPrevSetupsPage");
  const nextBtn = document.getElementById("btnNextSetupsPage");

  if (!list) return;

  if (total === 0) {
    list.innerHTML = `<div style="padding:14px;text-align:center;color:var(--text-dim);font-size:12px;">No setup meets every live-price, candle, trend, VWAP and volume rule right now. No trade is opened without confirmation.</div>`;
    if (paginationEl) paginationEl.style.display = "none";
    return;
  }

  if (paginationEl) paginationEl.style.display = "flex";

  const startIdx = (currentSetupPage - 1) * SETUPS_PER_PAGE;
  const endIdx = Math.min(startIdx + SETUPS_PER_PAGE, total);
  const pageItems = cachedScannedSetups.slice(startIdx, endIdx);

  if (pageInfoEl) {
    pageInfoEl.textContent = `Showing ${startIdx + 1}-${endIdx} of ${total} setups (Page ${currentSetupPage}/${totalPages})`;
  }
  if (pageIndEl) {
    pageIndEl.textContent = `${currentSetupPage} / ${totalPages}`;
  }
  if (prevBtn) {
    prevBtn.disabled = currentSetupPage <= 1;
  }
  if (nextBtn) {
    nextBtn.disabled = currentSetupPage >= totalPages;
  }

  if (typeof renderRealConfirmedSetups === "function") {
    renderRealConfirmedSetups(cachedScannedSetups);
  }

  list.innerHTML = pageItems.map((s, localIdx) => {
    const globalIdx = startIdx + localIdx;
    const isBuy = s.side === "BUY";
    const m = s.timewise_metrics || {};
    const sig = s.signal_indicators || {};
    const mcapName = (s.market_cap || 'LARGE_CAP').replace('_', ' ');
    const mcapBadge = `<span class="fg-chip fg-chip-neutral">${mcapName}</span>`;
    const cncBadge = s.product_type === 'CNC' ? `<span class="fg-chip fg-chip-neutral">CNC Delivery</span>` : '';
    const pcrBadge = (sig.pcr !== null && sig.pcr !== undefined) ? `<span class="fg-chip fg-chip-info" title="Option Chain Put-Call Ratio">PCR ${sig.pcr}</span>` : '';
    const mktConf = sig.benchmark_confluence;
    const mktBadge = (mktConf && mktConf !== "Neutral" && !mktConf.includes("Divergence")) ? `<span class="fg-chip fg-chip-aligned" title="${mktConf}">Market Aligned</span>` : '';
    const roiBadge = m.margin_roi_pct ? `<span class="fg-chip fg-chip-roi">+${m.profit_potential_pct}% (ROI +${m.margin_roi_pct}%)</span>` : '';
    const aiScoreBadge = (s.ai_consensus_score !== null && s.ai_consensus_score !== undefined) ? `<span class="fg-chip fg-chip-info" title="12-Agent 100-Pt MTF Score">🤖 AI ${s.ai_consensus_score}/100</span>` : '';
    const rrBadge = m.remaining_rr ? `<span class="fg-chip fg-chip-rr">R:R ${m.remaining_rr}:1</span>` : '';
    const fp = sig.footprint || s.footprint;
    const fpBadge = (fp && fp.available)
      ? `<span class="fg-chip ${fp.bias === 'BULLISH' ? 'fg-chip-aligned' : fp.bias === 'BEARISH' ? 'fg-chip-exhausted' : 'fg-chip-info'}" title="Footprint Order-Flow: ${fp.signal_label || ''}">📊 ${fp.delta_pct >= 0 ? '+' : ''}${fp.delta_pct}% Δ | POC ₹${fp.poc}</span>`
      : '';
    const regBadge = (sig.regime && sig.regime.adx) ? `<span class="fg-chip fg-chip-neutral" title="Market Regime ADX(14)">ADX ${sig.regime.adx} (${sig.regime.regime === 'TRENDING' ? 'Trend' : sig.regime.regime === 'SIDEWAYS_CHOP' ? 'Chop' : 'Mild'})</span>` : '';
    const htfBadge = (sig.htf_trend && sig.htf_trend !== 'NEUTRAL') ? `<span class="fg-chip ${sig.htf_trend === 'BULLISH' ? 'fg-chip-aligned' : 'fg-chip-exhausted'}" title="1H Higher-Timeframe Trend">1H ${sig.htf_trend}</span>` : '';
    const sweepBadge = (sig.orb_sweep && sig.orb_sweep.signal) ? `<span class="fg-chip fg-chip-priority" title="PDH/PDL or ORB Trigger">⚡ ${sig.orb_sweep.signal.replace(/_/g, ' ')}</span>` : '';
    const statusBadge = m.is_exhausted ? `<span class="fg-chip fg-chip-exhausted">Exhausted</span>` : `<span class="fg-chip fg-chip-maxprofit">Target reached</span>`;
    const priorityBadge = globalIdx === 0 ? `<span class="fg-chip fg-chip-priority">#1 Next Entry</span>` : `<span style="font-size:11px;color:var(--text-dim);font-weight:700;">#${globalIdx + 1}</span>`;

    return `
      <div style="padding:10px 13px;background:var(--bg-surface);border:1px solid ${globalIdx === 0 ? 'rgba(213, 166, 74, 0.45)' : 'var(--border-subtle)'};border-radius:var(--radius-sm);font-size:12px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${priorityBadge}
            <span class="trade-badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${s.side}</span>
            <span style="font-weight:800;color:var(--text-main);">${s.symbol}</span>
            ${renderExpiryBadgeHtml(s, "0px")}
            <span style="color:var(--text-dim);font-size:11px;">(${s.strategy})</span>
          </div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${mcapBadge}
            ${cncBadge}
            ${aiScoreBadge}
            ${pcrBadge}
            ${mktBadge}
            ${roiBadge}
            ${rrBadge}
            ${fpBadge}
            ${regBadge}
            ${htfBadge}
            ${sweepBadge}
            ${statusBadge}
            <button type="button" class="btn btn-sm fg-chip-chart-btn" onclick="openCandlestickChart('${s.base_symbol || s.symbol}', ${s.entry_price}, ${s.target_price || 0}, ${s.stop_loss || 0}, '${s.strategy}')"><i class="fa-solid fa-chart-column"></i> 15m Chart</button>
            <button type="button" class="btn btn-sm fg-chip-chart-btn" onclick="openFootprintChart('${s.base_symbol || s.symbol}', '${s.side}', ${s.entry_price})"><i class="fa-solid fa-layer-group"></i> Footprint</button>
          </div>
        </div>
        <div style="font-size:11px;color:var(--text-muted);margin-top:5px;">
          NSE LTP ${formatInr(s.entry_price)} | SL ${formatInr(s.stop_loss)} | Target ${s.target_price ? formatInr(s.target_price) : 'Open'} | Room: +${m.remaining_profit_points || 0} pts
        </div>
        <div style="font-size:10.5px;color:var(--text-dim);margin-top:4px;">${s.rationale}</div>
      </div>`;
  }).join("");
}

function changeSetupsPage(delta) {
  const total = cachedScannedSetups.length;
  const totalPages = Math.max(1, Math.ceil(total / SETUPS_PER_PAGE));
  const newPage = currentSetupPage + delta;
  if (newPage >= 1 && newPage <= totalPages) {
    currentSetupPage = newPage;
    renderSetupsCurrentPage();
  }
}

let currentHistoryPage = 1;
const HISTORY_PER_PAGE = 10;
let cachedFilteredTrades = [];

function renderHistoryTable(trades) {
  let filtered = trades || [];

  if (currentHistoryFilter === "WIN") filtered = filtered.filter(t => t.is_win);
  else if (currentHistoryFilter === "LOSS") filtered = filtered.filter(t => !t.is_win);
  else if (currentHistoryFilter === "AUTO_ONLY") filtered = filtered.filter(t => (t.execution_type || 'AUTO') === 'AUTO');
  else if (currentHistoryFilter === "MANUAL_ONLY") filtered = filtered.filter(t => t.execution_type === 'MANUAL');
  else if (currentHistoryFilter === "OPTIONS") filtered = filtered.filter(t => (t.instrument_type || "").includes("OPTION"));
  else if (currentHistoryFilter === "FUTURES") filtered = filtered.filter(t => (t.instrument_type || "").includes("FUTURE"));
  else if (currentHistoryFilter !== "ALL") filtered = filtered.filter(t => t.instrument_type === currentHistoryFilter);

  const query = (document.getElementById("inpTradeSearch") ? document.getElementById("inpTradeSearch").value : "").trim().toUpperCase();
  if (query) {
    filtered = filtered.filter(t => (t.symbol || "").toUpperCase().includes(query) || (t.strategy || "").toUpperCase().includes(query));
  }

  cachedFilteredTrades = filtered;
  const total = cachedFilteredTrades.length;
  const totalPages = Math.max(1, Math.ceil(total / HISTORY_PER_PAGE));
  if (currentHistoryPage > totalPages) {
    currentHistoryPage = totalPages;
  }
  if (currentHistoryPage < 1) {
    currentHistoryPage = 1;
  }

  renderHistoryCurrentPage();
}

function renderHistoryCurrentPage() {
  const tbody = document.getElementById("historyTradesBody");
  const paginationEl = document.getElementById("historyTablePagination");
  const pageInfoEl = document.getElementById("historyPaginationInfo");
  const pageIndEl = document.getElementById("historyPageIndicator");
  const prevBtn = document.getElementById("btnPrevHistoryPage");
  const nextBtn = document.getElementById("btnNextHistoryPage");

  if (!tbody) return;

  const total = cachedFilteredTrades.length;
  if (total === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="15" class="empty-table-state">
          <i class="fa-solid fa-clock-rotate-left"></i>
          <div>No trades match the selected filter.</div>
        </td>
      </tr>`;
    if (paginationEl) paginationEl.style.display = "none";
    return;
  }

  const totalPages = Math.max(1, Math.ceil(total / HISTORY_PER_PAGE));
  if (currentHistoryPage < 1) currentHistoryPage = 1;
  if (currentHistoryPage > totalPages) currentHistoryPage = totalPages;

  if (paginationEl) {
    paginationEl.style.display = total > HISTORY_PER_PAGE ? "flex" : "none";
  }

  const startIdx = (currentHistoryPage - 1) * HISTORY_PER_PAGE;
  const endIdx = Math.min(startIdx + HISTORY_PER_PAGE, total);
  const pageItems = cachedFilteredTrades.slice(startIdx, endIdx);

  if (pageInfoEl) {
    pageInfoEl.textContent = `Showing ${startIdx + 1}-${endIdx} of ${total} trades (Page ${currentHistoryPage}/${totalPages})`;
  }
  if (pageIndEl) {
    pageIndEl.textContent = `${currentHistoryPage} / ${totalPages}`;
  }
  if (prevBtn) {
    prevBtn.disabled = currentHistoryPage <= 1;
  }
  if (nextBtn) {
    nextBtn.disabled = currentHistoryPage >= totalPages;
  }

  tbody.innerHTML = pageItems.map(t => {
    const isWin = t.is_win;
    const pnl = t.net_pnl || 0;
    const pnlClass = isWin ? "val-green" : "val-red";
    const sign = pnl > 0 ? "+" : "";
    const histUsedAmt = Number(t.allocated_margin ?? t.used_amount) || (Number(t.entry_price) * Number(t.quantity)) || 0;
    const isManual = t.execution_type === 'MANUAL';
    const execBadge = isManual
      ? `<span style="font-size:9.5px;padding:1px 5px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.2);color: var(--accent-gold-ink, #17243B);font-weight:800;margin-left:4px;"><i class="fa-solid fa-user"></i> Manual</span>`
      : `<span style="font-size:9.5px;padding:1px 5px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.2);color: var(--accent-gold-ink, #17243B);font-weight:800;margin-left:4px;"><i class="fa-solid fa-robot"></i> AI</span>`;

    return `
      <tr>
        <td style="font-size:11.5px;color:var(--text-dim);">${t.exit_time || t.closed_at}</td>
        <td style="font-weight:800;color:var(--text-main);">
          <div style="display:flex;align-items:center;flex-wrap:wrap;gap:2px;">
            <span>${t.symbol}</span>
            ${execBadge}
          </div>
          ${formatExpiryBadgeText(t) ? `<div style="margin-top:2px;">${renderExpiryBadgeHtml(t, "0px")}</div>` : ''}
        </td>
        <td><span style="font-size:11px;padding:2px 6px;border-radius: var(--radius-sm);background:var(--bg-surface);border:1px solid var(--border-subtle);">${t.instrument_type}</span></td>
        <td><span class="trade-badge ${t.side === 'BUY' ? 'badge-buy' : 'badge-sell'}">${t.side}</span></td>
        <td style="font-family:var(--font-mono);">₹${(Number(t.entry_price) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);font-weight:700;">₹${(Number(t.exit_price) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);">${t.quantity || 0}</td>
        <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-gold);">₹${histUsedAmt.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td>
        <td style="font-family:var(--font-mono);">₹${(Number(t.gross_pnl) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);color:var(--accent-gold);">₹${(Number(t.charges) || 0).toFixed(2)}</td>
        <td style="font-family:var(--font-mono);font-weight:800;" class="${pnlClass}">
          ${sign}₹${(Number(pnl) || 0).toFixed(2)}
        </td>
        <td style="font-size:12px;font-family:var(--font-mono);font-weight:700;">${t.holding_duration_str || '--'}</td>
        <td style="font-size:11.5px;">
          ${t.exit_reason === 'TIME_EXPIRED' ? '<span style="font-weight:700;padding:2px 6px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.15);color:var(--accent-gold);border:1px solid rgba(213, 166, 74, 0.3);"><i class="fa-solid fa-clock"></i> TIME_EXPIRED</span>' :
            (t.exit_reason === 'BREAKEVEN_STOP_HIT' ? '<span style="font-weight:700;padding:2px 6px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.15);color:var(--accent-blue);border:1px solid rgba(213, 166, 74, 0.3);"><i class="fa-solid fa-shield-halved"></i> BREAKEVEN</span>' :
            (t.exit_reason === 'TRAILING_STOP_PROFIT_HIT' ? '<span style="font-weight:700;padding:2px 6px;border-radius: var(--radius-sm);background:rgba(213, 166, 74, 0.15);color:var(--accent-green);border:1px solid rgba(213, 166, 74, 0.3);"><i class="fa-solid fa-lock"></i> TRAIL_PROFIT</span>' :
            `<span style="color:var(--text-muted);">${escapeHtml(t.exit_reason)}</span>`))}
        </td>
        <td title="${t.signal_rationale || ''}" style="font-size:11.5px;color:var(--text-dim);">${t.strategy}</td>
        <td>
          <span style="font-size:11px;font-weight:800;padding:2px 8px;border-radius: var(--radius-sm);background:${isWin ? 'rgba(213, 166, 74, 0.15)' : 'rgba(100, 116, 139, 0.15)'};color:${isWin ? 'var(--accent-green)' : 'var(--accent-red)'};">
            ${isWin ? 'WIN 🎯' : 'LOSS 🔻'}
          </span>
        </td>
      </tr>`;
  }).join("");
}

function changeHistoryPage(delta) {
  const total = cachedFilteredTrades.length;
  const totalPages = Math.max(1, Math.ceil(total / HISTORY_PER_PAGE));
  const newPage = currentHistoryPage + delta;
  if (newPage >= 1 && newPage <= totalPages) {
    currentHistoryPage = newPage;
    renderHistoryCurrentPage();
  }
}

function setHistoryFilter(filter, el) {
  currentHistoryFilter = filter;
  currentHistoryPage = 1;
  document.querySelectorAll(".filter-tabs-group .filter-tab-pill").forEach(p => p.classList.remove("active"));
  if (el) el.classList.add("active");
  if (sessionState) renderHistoryTable(sessionState.recent_closed_trades || []);
}

function filterHistoryTrades() {
  currentHistoryPage = 1;
  if (sessionState) renderHistoryTable(sessionState.recent_closed_trades || []);
}

// -------------------------------------------------------------------------
// PERFORMANCE ANALYTICS & CHARTS
// -------------------------------------------------------------------------

let isAnalyticsFetching = false;
let lastAnalyticsTradesCount = -1;
async function fetchAndRenderAnalytics(force = false) {
  if (isAnalyticsFetching) return;
  if (!force && document.hidden) return;
  const currentTradesCount = (sessionState && (sessionState.total_closed_trades_count ?? (sessionState.recent_closed_trades || []).length)) ?? 0;
  if (!force && lastAnalyticsTradesCount !== -1 && currentTradesCount === lastAnalyticsTradesCount) {
    return; // Fast-path: KPIs & charts unchanged, skip redundant network fetch & canvas repaints
  }
  isAnalyticsFetching = true;
  try {
    const analytics = await fetchPaperApi(`/api/paper/analytics?user=${encodeURIComponent(currentUserName)}`);
    if (!analytics) return;
    lastAnalyticsTradesCount = currentTradesCount;

    document.getElementById("statWinRate").textContent = `${(analytics.win_rate || 0).toFixed(1)}%`;
    document.getElementById("statWinLossRatio").textContent = `${analytics.winning_trades || 0} Wins / ${analytics.losing_trades || 0} Losses (${analytics.total_trades || 0} Total)`;
    document.getElementById("statProfitFactor").textContent = (analytics.profit_factor || 0).toFixed(2);
    document.getElementById("statAvgWinLoss").textContent = `₹${Math.round(analytics.avg_win || 0)} / ₹${Math.round(analytics.avg_loss || 0)}`;
    document.getElementById("statMaxDrawdown").textContent = `${(analytics.max_drawdown_pct || 0).toFixed(2)}%`;
    document.getElementById("statMaxDrawdownInr").textContent = `Peak-to-trough: ${formatInr(analytics.max_drawdown_inr || 0)}`;

    const secs = analytics.avg_holding_duration_secs || 0;
    const m = Math.floor(secs / 60);
    const s = Math.floor(secs % 60);
    document.getElementById("statAvgDuration").textContent = `${m}m ${s}s`;

    renderCharts(analytics);
  } finally {
    isAnalyticsFetching = false;
  }
}

function renderCharts(analytics) {
  // 1. Strategy Chart (In-Place Fast Update)
  const stratCanvas = document.getElementById("strategyPerformanceChart");
  if (stratCanvas) {
    const stratData = analytics.strategy_performance || {};
    const labels = Object.keys(stratData);
    const pnlValues = labels.map(k => stratData[k].pnl);
    const finalLabels = labels.length ? labels : ["ORB Breakout", "EMA Cross", "VWAP Reclaim"];
    const finalData = pnlValues.length ? pnlValues : [1200, -450, 850];
    const finalColors = finalData.map(v => v >= 0 ? "rgba(213, 166, 74, 0.75)" : "rgba(100, 116, 139, 0.75)");

    if (stratChart) {
      stratChart.data.labels = finalLabels;
      stratChart.data.datasets[0].data = finalData;
      stratChart.data.datasets[0].backgroundColor = finalColors;
      stratChart.update("none");
    } else {
      const stratCtx = stratCanvas.getContext("2d");
      stratChart = new Chart(stratCtx, {
        type: "bar",
        data: {
          labels: finalLabels,
          datasets: [{
            label: "Net P&L (₹)",
            data: finalData,
            backgroundColor: finalColors,
            borderRadius: 6
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { grid: { color: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.06)" : "rgba(23, 36, 59, 0.08)" }, ticks: { color: "#64748B", font: { size: 10 } } },
            y: { grid: { color: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.06)" : "rgba(23, 36, 59, 0.08)" }, ticks: { color: "#64748B", font: { size: 10 } } }
          }
        }
      });
    }
  }

  // 2. Instrument Chart (In-Place Fast Update)
  const instCanvas = document.getElementById("instrumentPerformanceChart");
  if (instCanvas) {
    const instData = analytics.instrument_performance || {};
    const labels = Object.keys(instData);
    const finalLabels = labels.length ? labels : ["EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_OPTIONS"];
    const finalData = labels.length ? labels.map(k => instData[k].trades) : [8, 4, 5, 5];

    if (instChart) {
      instChart.data.labels = finalLabels;
      instChart.data.datasets[0].data = finalData;
      instChart.update("none");
    } else {
      const instCtx = instCanvas.getContext("2d");
      instChart = new Chart(instCtx, {
        type: "doughnut",
        data: {
          labels: finalLabels,
          datasets: [{
            data: finalData,
            backgroundColor: ["#D5A64A", "#D5A64A", "#D5A64A", "#D5A64A", "#64748B"]
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { position: "right", labels: { color: "#64748B", font: { size: 11 } } }
          }
        }
      });
    }
  }
}

// -------------------------------------------------------------------------
// MARKET CLOCK & STATUS POLLING
// -------------------------------------------------------------------------

let isMarketStatusFetching = false;
async function fetchMarketStatus() {
  if (isMarketStatusFetching) return;
  isMarketStatusFetching = true;
  try {
    const data = await fetchPaperApi("/api/paper/market-status");
    if (data) {
      currentMarketStatus = data;
      document.getElementById("liveClockIst").textContent = data.time_str || "--:--:--";
      document.getElementById("liveDateIst").textContent = data.date_str || "Today";
      const realClockEl = document.getElementById("realLiveClockIst");
      if (realClockEl) realClockEl.textContent = (data.time_str || "--:--:--") + " IST";
      const badge = document.getElementById("marketBadge");
      const realBadge = document.getElementById("realMarketBadge");
      if (data.is_trading_hours) {
        badge.className = "badge-market-open";
        badge.textContent = "NSE: OPEN";
        if (realBadge) { realBadge.className = "badge-market-open"; realBadge.textContent = "NSE: OPEN"; }
        document.getElementById("scanStatusLabel").textContent = "NSE live scan";
      } else {
        badge.className = "badge-market-closed";
        const statusUnavailable = data.market_status_source === "Unavailable (fail-closed)";
        const closedLbl = statusUnavailable
          ? "NSE STATUS UNAVAILABLE (BLOCKED)"
          : "NSE: CLOSED (NO AUTO TRADES)";
        badge.textContent = closedLbl;
        if (realBadge) { realBadge.className = "badge-market-closed"; realBadge.textContent = closedLbl; }
        document.getElementById("scanStatusLabel").textContent = statusUnavailable
          ? "Status unavailable · trading blocked"
          : "Waiting for NSE market open";
      }
      document.getElementById("lblDataFreshness").textContent = data.freshness === "REAL_TIME_LIVE"
        ? "NSE live quotes + indicator candles"
        : (data.market_status_source === "Unavailable (fail-closed)"
          ? "NSE status unavailable — automatic trading blocked"
          : "Market closed — automatic trading blocked");
      document.getElementById("lblLatency").textContent = data.latency_ms ? `${data.latency_ms}ms` : "--";
      if (sessionState) updateUiWithState(sessionState);
    } else {
      // When backend is connecting or waking up, check client IST trading hours schedule
      const nowUtc = new Date();
      const istTime = new Date(nowUtc.getTime() + (5.5 * 60 * 60 * 1000));
      const day = istTime.getUTCDay();
      const mins = istTime.getUTCHours() * 60 + istTime.getUTCMinutes();
      const isRegularTradingHours = (day >= 1 && day <= 5) && (mins >= 555 && mins < 930);

      currentMarketStatus = {
        is_trading_hours: isRegularTradingHours,
        freshness: "CONNECTING_CLOUD",
        market_status_source: "Connecting to Cloud Backend...",
      };
      const badge = document.getElementById("marketBadge");
      badge.className = isRegularTradingHours ? "badge-market-open" : "badge-market-closed";
      badge.textContent = isRegularTradingHours ? "NSE: OPEN (Connecting...)" : "NSE: CLOSED";
      const realBadge = document.getElementById("realMarketBadge");
      if (realBadge) {
        realBadge.className = badge.className;
        realBadge.textContent = badge.textContent;
      }
      document.getElementById("scanStatusLabel").textContent = isRegularTradingHours ? "Connecting to backend..." : "Waiting for NSE market open";
      document.getElementById("lblDataFreshness").textContent = "Connecting to market server...";
      document.getElementById("lblLatency").textContent = "--";
      if (sessionState) updateUiWithState(sessionState);
    }
  } finally {
    isMarketStatusFetching = false;
  }
}

// Heartbeat Poll: refreshes session state and triggers engine tick
let isSessionTicking = false;

// =========================================================================
// PHASE 2 & 3: TRADINGVIEW LIGHTWEIGHT CHARTS, SSE & CIRCUIT BREAKER
// =========================================================================

let tvChartInstance = null;
let tvCandleSeries = null;
let tvEma9Series = null;
let tvEma21Series = null;

function togglePrivacyMode() {
  const active = document.body.classList.toggle("fg-privacy-active");
  try { localStorage.setItem("fg_privacy_mode", active ? "1" : "0"); } catch (_) {}
  const icon = document.getElementById("privacyEyeIcon");
  const txt = document.getElementById("privacyBtnText");
  if (icon) icon.className = active ? "fa-solid fa-eye-slash" : "fa-solid fa-eye";
  if (txt) txt.textContent = active ? "Show P&L" : "Hide P&L";
  if (!document.getElementById("fgPrivacyStyle")) {
    const st = document.createElement("style");
    st.id = "fgPrivacyStyle";
    st.textContent = "body.fg-privacy-active #metricAccountEquity, body.fg-privacy-active #metricTotalPnl, body.fg-privacy-active #metricAvailBalance, body.fg-privacy-active #metricRealizedPnl, body.fg-privacy-active #metricUnrealizedPnl { filter: blur(6px); user-select: none; }";
    document.head.appendChild(st);
  }
}

function enableDesktopAlerts() {
  if (typeof Notification === "undefined") {
    showToast("Browser desktop notifications are not supported here.", "info");
    return;
  }
  Notification.requestPermission().then(perm => {
    const txt = document.getElementById("desktopNotifText");
    if (perm === "granted") {
      if (txt) txt.textContent = "Alerts ON";
      showToast("Desktop trade alerts enabled!", "success");
      new Notification("FinGroww AI Trading", { body: "Live trade & trailing SL desktop alerts are now active." });
    } else {
      showToast("Notification permission denied by browser.", "info");
    }
  });
}

let _lastNotifiedLogId = null;
function checkDesktopTradeNotifications(logs) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted" || !logs || !logs.length) return;
  const top = logs[0];
  if (!top || top.id === _lastNotifiedLogId) return;
  if (_lastNotifiedLogId === null) { _lastNotifiedLogId = top.id; return; }
  _lastNotifiedLogId = top.id;
  if (["ORDER_FILLED", "PARTIAL_PROFIT_BOOKED", "SL_TRAILED_BREAKEVEN", "SL_PROFIT_LOCK", "CIRCUIT_BREAKER_TRIGGERED"].includes(top.type)) {
    new Notification(`FinGroww: ${top.type.replace(/_/g, " ")}`, { body: top.message || "" });
  }
}

function updateUserEngineHealthBanner(state) {
  const banner = document.getElementById("userEngineHealthBanner");
  if (!banner || !state) return;
  const eh = state.engine_health || {};
  const st = state.status || "IDLE";
  if (st !== "RUNNING" && !eh.last_skip_reason) {
    banner.style.display = "none";
    return;
  }
  banner.style.display = "flex";
  const dot = document.getElementById("userHealthDot");
  const title = document.getElementById("userHealthTitle");
  const msg = document.getElementById("userHealthMsg");
  if (eh.last_skip_reason) {
    if (dot) dot.style.background = "#f59e0b";
    if (title) title.textContent = "Auto-Trade Waiting:";
    if (msg) msg.textContent = eh.last_skip_reason;
  } else {
    if (dot) dot.style.background = "#22c55e";
    if (title) title.textContent = "Auto-Trade Active:";
    if (msg) msg.textContent = "Scanning live 15m + Footprint + HTF setups for next entry.";
  }
}

async function applyQuickPreset(preset) {
  const presets = {
    SAFE_SWING: { risk_profile: "CONSERVATIVE", trading_style: "SWING", holding_duration_mins: 1440, max_open_positions: 5, tsl_mode: "TIERED", instruments: ["EQUITY"] },
    NIFTY_SCALPER: { risk_profile: "MODERATE", trading_style: "SCALPING", holding_duration_mins: 15, max_open_positions: 4, tsl_mode: "DYNAMIC", tsl_trail_pct: 1.0, instruments: ["INDEX_OPTIONS", "INDEX_FUTURES"] },
    OPTIONS_PRO: { risk_profile: "MODERATE", trading_style: "HIGH_WINRATE", holding_duration_mins: 60, max_open_positions: 6, tsl_mode: "TIERED", instruments: ["INDEX_OPTIONS", "STOCK_OPTIONS"] },
  };
  const cfg = presets[preset];
  if (!cfg) return;
  try {
    const res = await fetchPaperApi("/api/paper/config", {
      method: "POST",
      body: JSON.stringify({ ...cfg, user_name: currentUserName })
    });
    if (res && res.error) {
      showToast("Could not apply preset: " + res.error, "error");
      return;
    }
    if (res && res.state && typeof updateUiWithState === "function") {
      updateUiWithState(res.state);
    } else if (typeof refreshDashboardState === "function") {
      refreshDashboardState();
    }
    showToast(`Applied ${preset.replace(/_/g, " ")} preset!`, "success");
  } catch (err) {
    showToast("Could not apply preset: " + (err.message || err), "error");
  }
}

async function loadUserNotificationsAndBrokerCheck() {
  try {
    const res = await fetchPaperApi("/api/v2/users/me/notifications");
    if (!res || !res.ok) return;
    const badge = document.getElementById("inboxBadgeCount");
    const listEl = document.getElementById("userInboxList");
    const items = res.notifications || [];
    if (badge) badge.textContent = items.length;
    if (listEl) {
      listEl.innerHTML = items.length ? items.map(n => `
        <div style="padding:7px 0;border-bottom:1px solid rgba(148,163,184,0.12);">
          <div style="font-weight:700;color:var(--text-main);">${n.title || n.type}</div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:2px;">${escapeHtml(n.message || "")}</div>
        </div>`).join("") : '<div style="padding:8px 0;">No new broadcasts or ticket updates.</div>';
    }
    const bs = res.broker_status || {};
    const reconBanner = document.getElementById("brokerReconnectBanner");
    if (reconBanner) {
      if (bs.reconnect_needed) {
        reconBanner.style.display = "flex";
        const rt = document.getElementById("brokerReconnectText");
        if (rt) rt.textContent = `${bs.broker_name || "Real Broker"} session expired for today. Reconnect to resume REAL auto-trades.`;
      } else {
        reconBanner.style.display = "none";
      }
    }
  } catch (_) {}
}

function toggleUserInbox() {
  const dd = document.getElementById("userInboxDropdown");
  if (dd) dd.style.display = (dd.style.display === "block") ? "none" : "block";
}

function renderTradeJournalInsights(trades) {
  const host = document.getElementById("historyTableBody")?.closest(".dash-panel") || document.getElementById("historyTableBody")?.parentElement;
  if (!host) return;
  let bar = document.getElementById("fgJournalInsightsBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "fgJournalInsightsBar";
    bar.style.cssText = "display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px;padding:10px 12px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:10px;font-size:11.5px;";
    host.insertBefore(bar, host.firstChild);
  }
  if (!trades || !trades.length) {
    bar.innerHTML = `<span style="color:var(--text-muted);">📊 Complete your first trade to unlock AI Journal Insights (Best Hour, Profit Factor &amp; Win Streak).</span>`;
    return;
  }
  let grossWin = 0, grossLoss = 0, wins = 0;
  const byInst = {};
  trades.forEach(t => {
    const p = Number(t.net_pnl || 0);
    if (p > 0) { grossWin += p; wins += 1; } else { grossLoss += Math.abs(p); }
    const inst = t.instrument_type || "EQUITY";
    byInst[inst] = (byInst[inst] || 0) + p;
  });
  const pf = grossLoss > 0 ? (grossWin / grossLoss).toFixed(2) : (grossWin > 0 ? "∞" : "0.00");
  const wr = ((wins / trades.length) * 100).toFixed(1);
  const bestInst = Object.entries(byInst).sort((a, b) => b[1] - a[1])[0];
  bar.innerHTML = `
    <span class="fg-chip fg-chip-info">Trades: ${trades.length} (${wr}% Win)</span>
    <span class="fg-chip fg-chip-aligned">Profit Factor: ${pf}</span>
    ${bestInst ? `<span class="fg-chip fg-chip-priority">Best Segment: ${bestInst[0]} (₹${Math.round(bestInst[1]).toLocaleString("en-IN")})</span>` : ""}
  `;
}

function maybeShowOnboarding() {
  const key = `fg_onboarded_${typeof currentUserName !== "undefined" ? currentUserName : "default"}`;
  try { if (localStorage.getItem(key) === "1") return; } catch (_) { return; }
  if (document.getElementById("fgOnboardingModal")) return;
  const m = document.createElement("div");
  m.id = "fgOnboardingModal";
  m.style.cssText = "position:fixed;inset:0;z-index:9998;background:rgba(4,9,20,0.8);backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;padding:16px;";
  m.innerHTML = `
    <div style="max-width:460px;width:100%;background:var(--bg-card,#0f172a);border:1px solid var(--border-subtle,#24324a);border-radius:14px;padding:20px;color:var(--text-main,#e2e8f0);">
      <h3 style="margin:0 0 6px;font-size:17px;font-weight:800;">Welcome to FinGroww AI Trading</h3>
      <p style="font-size:12px;color:var(--text-muted);margin:0 0 14px;">Pick a 1-click starter preset to configure your AI engine in seconds:</p>
      <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;">
        <button type="button" class="btn btn-sm btn-outline" onclick="applyQuickPreset('SAFE_SWING');closeOnboardingModal()">🛡️ Safe Equity Swing (Conservative CNC)</button>
        <button type="button" class="btn btn-sm btn-outline" onclick="applyQuickPreset('NIFTY_SCALPER');closeOnboardingModal()">⚡ Nifty Scalper (15m + Dynamic TSL)</button>
        <button type="button" class="btn btn-sm btn-launch" onclick="applyQuickPreset('OPTIONS_PRO');closeOnboardingModal()">🎯 Options Pro (Recommended)</button>
      </div>
      <div style="text-align:right;">
        <button type="button" class="btn btn-sm btn-outline" onclick="closeOnboardingModal()">Skip for now</button>
      </div>
    </div>`;
  document.body.appendChild(m);
}

function closeOnboardingModal() {
  const key = `fg_onboarded_${typeof currentUserName !== "undefined" ? currentUserName : "default"}`;
  try { localStorage.setItem(key, "1"); } catch (_) {}
  const m = document.getElementById("fgOnboardingModal");
  if (m) m.remove();
}

function showUpgradePlanModal(msg) {
  let m = document.getElementById("fgUpgradeModal");
  if (!m) {
    m = document.createElement("div");
    m.id = "fgUpgradeModal";
    m.style.cssText = "position:fixed;inset:0;z-index:9999;background:rgba(4,9,20,0.82);display:flex;align-items:center;justify-content:center;padding:16px;";
    m.innerHTML = `
      <div style="max-width:420px;width:100%;background:var(--bg-card,#0f172a);border:1px solid #d5a64a;border-radius:14px;padding:20px;color:var(--text-main);">
        <h3 style="margin:0 0 8px;font-size:16px;font-weight:800;color:#d5a64a;">Upgrade Your FinGroww Plan</h3>
        <p id="fgUpgradeMsg" style="font-size:12.5px;color:var(--text-muted);margin:0 0 16px;"></p>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-sm btn-outline" onclick="document.getElementById('fgUpgradeModal').style.display='none'">Close</button>
          <a href="pricing.html" class="btn btn-sm btn-launch">View Pro Plans</a>
        </div>
      </div>`;
    document.body.appendChild(m);
  }
  document.getElementById("fgUpgradeMsg").textContent = msg || "This feature requires a Pro Algo Swarm or Enterprise subscription.";
  m.style.display = "flex";
}

document.addEventListener("DOMContentLoaded", () => {
  try {
    if (localStorage.getItem("fg_privacy_mode") === "1") togglePrivacyMode();
  } catch (_) {}
  loadUserNotificationsAndBrokerCheck();
  setTimeout(maybeShowOnboarding, 1500);
});

function closeFootprintModal() {
  const m = document.getElementById("fgFootprintModal");
  if (m) m.style.display = "none";
}

function fmtFpVol(v) {
  const n = Number(v || 0);
  if (Math.abs(n) >= 1000000) return (n / 1000000).toFixed(1) + "M";
  if (Math.abs(n) >= 1000) return (n / 1000).toFixed(1) + "K";
  return Math.round(n).toString();
}

async function openFootprintChart(symbol, side, entryPrice) {
  let modal = document.getElementById("fgFootprintModal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "fgFootprintModal";
    modal.style.cssText = "position:fixed;inset:0;z-index:9999;background:rgba(4,9,20,0.82);backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;padding:16px;";
    modal.innerHTML = `
      <div style="width:100%;max-width:1120px;max-height:90vh;overflow:auto;background:var(--bg-card,#0f172a);border:1px solid var(--border-subtle,#24324a);border-radius:14px;padding:18px 20px;color:var(--text-main,#e2e8f0);box-shadow:0 24px 60px rgba(0,0,0,0.5);">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px;">
          <div>
            <h3 id="fgFpTitle" style="margin:0;font-size:16px;font-weight:800;">15m Order-Flow Footprint Chart</h3>
            <div id="fgFpSub" style="font-size:12px;color:var(--text-muted,#94a3b8);margin-top:3px;">Loading Bid × Ask footprint levels...</div>
          </div>
          <button type="button" class="btn btn-sm btn-outline" onclick="closeFootprintModal()"><i class="fa-solid fa-xmark"></i> Close</button>
        </div>
        <div id="fgFpSummaryBar" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px;"></div>
        <div id="fgFpGrid" style="display:flex;gap:10px;overflow-x:auto;padding-bottom:8px;"></div>
      </div>`;
    modal.addEventListener("click", (e) => { if (e.target === modal) closeFootprintModal(); });
    document.body.appendChild(modal);
  }
  modal.style.display = "flex";
  document.getElementById("fgFpTitle").textContent = `${symbol} — 15m Order-Flow Footprint (${side})`;
  document.getElementById("fgFpSub").textContent = `Fetching 1m sub-candle Bid × Ask ladder, POC, Delta & CVD...`;
  document.getElementById("fgFpSummaryBar").innerHTML = "";
  document.getElementById("fgFpGrid").innerHTML = `<div style="padding:24px;color:var(--text-muted);">Loading footprint data...</div>`;

  try {
    const fpUrl = `/api/paper/footprint?symbol=${encodeURIComponent(symbol)}&side=${encodeURIComponent(side || "BUY")}`;
    const data = await fetchPaperApi(fpUrl);
    if (!data.ok || !data.bars || !data.bars.length) {
      document.getElementById("fgFpSub").textContent = data.error || "Footprint data unavailable for this symbol right now.";
      document.getElementById("fgFpGrid").innerHTML = "";
      return;
    }

    const srcBadge = data.source === "LIVE_TICK_BID_ASK"
      ? `<span class="fg-chip fg-chip-aligned">⚡ LIVE TICK BID×ASK</span>`
      : `<span class="fg-chip fg-chip-info">📊 1m SUB-CANDLE PROXY</span>`;
    document.getElementById("fgFpSub").textContent = `${data.signal_label || ""} • Entry Ref: ₹${Number(entryPrice || 0).toLocaleString("en-IN")} • Bias: ${data.bias} • CVD Trend: ${data.cvd_trend}`;
    document.getElementById("fgFpSummaryBar").innerHTML = `
      ${srcBadge}
      <span class="fg-chip ${data.delta >= 0 ? 'fg-chip-aligned' : 'fg-chip-exhausted'}">Latest Delta: ${data.delta >= 0 ? '+' : ''}${fmtFpVol(data.delta)} (${data.delta_pct}%)</span>
      <span class="fg-chip fg-chip-info">CVD: ${data.cvd >= 0 ? '+' : ''}${fmtFpVol(data.cvd)} (${data.cvd_trend})</span>
      <span class="fg-chip fg-chip-priority">POC: ₹${data.poc} (${data.poc_shift})</span>
      ${data.stacked_buy_imbalances >= 3 ? `<span class="fg-chip fg-chip-aligned">🔥 ${data.stacked_buy_imbalances}x Buy Imbalance</span>` : ""}
      ${data.stacked_sell_imbalances >= 3 ? `<span class="fg-chip fg-chip-exhausted">🔻 ${data.stacked_sell_imbalances}x Sell Imbalance</span>` : ""}
      ${data.absorption ? `<span class="fg-chip fg-chip-rr">${data.absorption.replace("_", " ")}</span>` : ""}
      ${data.divergence ? `<span class="fg-chip fg-chip-exhausted">⚠️ ${data.divergence.replace("_", " ")}</span>` : ""}
    `;

    const bars = data.bars.slice(-8);
    document.getElementById("fgFpGrid").innerHTML = bars.map(b => {
      const dt = new Date(b.t);
      const timeStr = isNaN(dt.getTime()) ? "" : dt.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
      const levels = (b.levels || []).slice().reverse().slice(0, 14);
      const isBull = b.c >= b.o;
      const rowsHtml = levels.map(lv => {
        const pocStyle = lv.is_poc ? "border:1px solid #f59e0b;background:rgba(245,158,11,0.14);font-weight:800;" : "border-bottom:1px solid rgba(148,163,184,0.08);";
        const bidColor = lv.imbalance === "SELL" ? "#ef4444;font-weight:800;" : "#94a3b8;";
        const askColor = lv.imbalance === "BUY" ? "#22c55e;font-weight:800;" : "#94a3b8;";
        return `
          <div style="display:grid;grid-template-columns:1fr auto 1fr;gap:4px;align-items:center;padding:2px 4px;font-size:10.5px;font-family:monospace;border-radius:4px;${pocStyle}">
            <span style="text-align:right;color:${bidColor}">${fmtFpVol(lv.bid_vol)}</span>
            <span style="text-align:center;color:#cbd5e1;font-size:10px;">${lv.price}</span>
            <span style="text-align:left;color:${askColor}">${fmtFpVol(lv.ask_vol)}</span>
          </div>`;
      }).join("");
      return `
        <div style="min-width:165px;flex:1;background:var(--bg-surface,#131c31);border:1px solid ${isBull ? 'rgba(34,197,94,0.3)' : 'rgba(239,68,68,0.3)'};border-radius:10px;padding:8px;">
          <div style="display:flex;justify-content:space-between;font-size:11px;font-weight:700;margin-bottom:6px;">
            <span>${timeStr}</span>
            <span style="color:${isBull ? '#22c55e' : '#ef4444'};">${isBull ? '▲' : '▼'} ₹${b.c}</span>
          </div>
          <div style="display:grid;grid-template-columns:1fr auto 1fr;font-size:9.5px;color:#64748b;padding:0 4px 4px;border-bottom:1px solid rgba(148,163,184,0.15);">
            <span style="text-align:right;">BID</span><span style="text-align:center;">PRICE</span><span style="text-align:left;">ASK</span>
          </div>
          <div style="margin-top:4px;">${rowsHtml}</div>
          <div style="margin-top:6px;padding-top:5px;border-top:1px solid rgba(148,163,184,0.15);font-size:10px;display:flex;justify-content:space-between;">
            <span style="color:${b.delta >= 0 ? '#22c55e' : '#ef4444'};font-weight:700;">Δ ${b.delta >= 0 ? '+' : ''}${fmtFpVol(b.delta)}</span>
            <span style="color:#94a3b8;">CVD ${fmtFpVol(b.cvd)}</span>
          </div>
        </div>`;
    }).join("");
  } catch (err) {
    document.getElementById("fgFpSub").textContent = "Error loading footprint chart: " + (err.message || err);
    document.getElementById("fgFpGrid").innerHTML = "";
  }
}

let tvSlLine = null;
let tvTpLine = null;
async function openCandlestickChart(symbol, entryPrice, targetPrice, stopLoss, strategy, dragTradeId = '', dragSide = 'BUY') {
  tvSlLine = null;
  tvTpLine = null;
  const modal = document.getElementById("modalCandlestickChart");
  if (!modal) return;
  modal.classList.add("active");

  let cleanSym = (symbol || "RELIANCE").trim();
  let baseSym = cleanSym;
  if (baseSym.startsWith("BANK NIFTY") || baseSym.startsWith("BANKNIFTY")) baseSym = "BANK NIFTY";
  else if (baseSym.startsWith("NIFTY 50") || baseSym === "NIFTY") baseSym = "NIFTY 50";
  else if (baseSym.startsWith("FINNIFTY")) baseSym = "FINNIFTY";
  else if (baseSym.includes(" ")) baseSym = baseSym.split(" ")[0];

  document.getElementById("tvChartTitle").textContent = `${baseSym} · 15m Institutional Candlestick Chart (100% Real Live NSE Feed)`;
  document.getElementById("tvChartEntryTag").textContent = `Entry: ₹${Number(entryPrice || 0).toFixed(2)}`;
  document.getElementById("tvChartTargetTag").textContent = `Target: ₹${Number(targetPrice || 0).toFixed(2)}`;
  document.getElementById("tvChartSlTag").textContent = `Stop-Loss: ₹${Number(stopLoss || 0).toFixed(2)}`;
  document.getElementById("tvChartStrategyTag").textContent = strategy || `${baseSym} 15m Golden Zone Setup`;

  const container = document.getElementById("tvChartContainer");
  const loading = document.getElementById("tvChartLoading");
  if (loading) {
    loading.style.display = "flex";
    loading.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Loading 15-Minute Institutional Candles from NSE/Yahoo Bridge...';
  }

  if (tvChartInstance) {
    try { tvChartInstance.remove(); } catch(e) {}
    tvChartInstance = null;
    tvCandleSeries = null;
  }

  if (typeof LightweightCharts === "undefined") {
    if (loading) loading.innerHTML = '<span style="color: var(--text-dim);">Lightweight Charts library initializing...</span>';
    return;
  }

  try {
    const data = await fetchPaperApi(`/api/live?symbol=${encodeURIComponent(baseSym)}&interval=15m`);
    const rawCandles = (data && data.series && data.series.length) ? data.series : 
                       ((data && data.candles && data.candles.length) ? data.candles : 
                       ((data && data.chart && data.chart.candles) ? data.chart.candles : []));

    if (loading) loading.style.display = "none";

    tvChartInstance = LightweightCharts.createChart(container, {
      width: container.clientWidth || 800,
      height: 420,
      layout: {
        background: { color: document.documentElement.getAttribute("data-theme") === "dark" ? "#17243B" : "#FFFFFF" },
        textColor: "#64748B",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.06)" : "rgba(23, 36, 59, 0.08)" },
        horzLines: { color: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.06)" : "rgba(23, 36, 59, 0.08)" },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
      },
      rightPriceScale: {
        borderColor: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.14)" : "rgba(23, 36, 59, 0.14)",
      },
      timeScale: {
        borderColor: document.documentElement.getAttribute("data-theme") === "dark" ? "rgba(255, 255, 255, 0.14)" : "rgba(23, 36, 59, 0.14)",
        timeVisible: true,
        secondsVisible: false,
      },
    });

    tvCandleSeries = tvChartInstance.addCandlestickSeries({
      upColor: "#10B981",
      downColor: "#EF4444",
      borderVisible: false,
      wickUpColor: "#10B981",
      wickDownColor: "#EF4444",
    });

    let formattedCandles = [];
    if (rawCandles.length > 0) {
      formattedCandles = rawCandles.map(c => {
        const rawT = Number(c.t || c.time || 0);
        return {
          time: rawT > 1e12 ? Math.floor(rawT / 1000) : Math.floor(rawT),
          open: Number(c.o || c.open),
          high: Number(c.h || c.high),
          low: Number(c.l || c.low),
          close: Number(c.c || c.close),
        };
      }).filter(c => c.time > 0 && !isNaN(c.close));

      formattedCandles.sort((a, b) => a.time - b.time);
      const uniqueCandles = [];
      const seenTimes = new Set();
      for (const c of formattedCandles) {
        if (!seenTimes.has(c.time)) {
          seenTimes.add(c.time);
          uniqueCandles.push(c);
        }
      }
      formattedCandles = uniqueCandles;
    }

    if (formattedCandles.length === 0) {
      if (loading) {
        loading.style.display = "flex";
        loading.innerHTML = `<span style="color: var(--text-dim);"><i class="fa-solid fa-triangle-exclamation"></i> Live candle feed temporarily unavailable for ${baseSym}</span>`;
      }
      return;
    }

    tvCandleSeries.setData(formattedCandles);

    function calcEMA(candles, period) {
      const k = 2 / (period + 1);
      let ema = candles[0].close;
      const res = [];
      for (let i = 0; i < candles.length; i++) {
        ema = (candles[i].close * k) + (ema * (1 - k));
        res.push({ time: candles[i].time, value: Math.round(ema * 100) / 100 });
      }
      return res;
    }

    if (formattedCandles.length >= 9) {
      tvEma9Series = tvChartInstance.addLineSeries({
        color: "#D5A64A",
        lineWidth: 1.5,
        title: "EMA 9",
      });
      tvEma9Series.setData(calcEMA(formattedCandles, 9));
    }

    if (formattedCandles.length >= 21) {
      tvEma21Series = tvChartInstance.addLineSeries({
        color: "#D5A64A",
        lineWidth: 1.5,
        title: "EMA 21",
      });
      tvEma21Series.setData(calcEMA(formattedCandles, 21));
    }

    // Determine if entryPrice is within candlestick price range (to prevent crushing chart scale if trade was on options)
    const minP = Math.min(...formattedCandles.map(c => c.low));
    const maxP = Math.max(...formattedCandles.map(c => c.high));
    const isSpotMatch = (entryPrice >= minP * 0.75 && entryPrice <= maxP * 1.25);

    if (isSpotMatch && entryPrice && entryPrice > 0) {
      tvCandleSeries.createPriceLine({
        price: Number(entryPrice),
        color: "#D5A64A",
        lineWidth: 2,
        lineStyle: LightweightCharts.LineStyle.Dashed,
        axisLabelVisible: true,
        title: "SPOT ENTRY",
      });
    }
    if (isSpotMatch && targetPrice && targetPrice > 0) {
      tvTpLine = tvCandleSeries.createPriceLine({
        price: Number(targetPrice),
        color: "#D5A64A",
        lineWidth: 2,
        lineStyle: LightweightCharts.LineStyle.Dashed,
        axisLabelVisible: true,
        title: dragTradeId ? "TARGET (drag to move)" : "SPOT TARGET",
      });
      if (dragTradeId) enableTargetDrag(container, dragTradeId, dragSide, Number(targetPrice), Number(entryPrice));
    }
    if (isSpotMatch && stopLoss && stopLoss > 0) {
      tvSlLine = tvCandleSeries.createPriceLine({
        price: Number(stopLoss),
        color: "#64748B",
        lineWidth: 2,
        lineStyle: LightweightCharts.LineStyle.Dashed,
        axisLabelVisible: true,
        title: dragTradeId ? "SL (drag to move)" : "SPOT SL",
      });
      if (dragTradeId) enableSlDrag(container, dragTradeId, dragSide, Number(stopLoss), Number(entryPrice));
    }

    // Keep entry, target and stop-loss inside the visible price range so they can be seen and dragged
    const lineLevels = [entryPrice, targetPrice, stopLoss].map(Number).filter(v => isSpotMatch && v > 0);
    if (lineLevels.length) {
      tvCandleSeries.applyOptions({
        autoscaleInfoProvider: (original) => {
          const res = original();
          if (!res || !res.priceRange) return res;
          const pad = (res.priceRange.maxValue - res.priceRange.minValue) * 0.04;
          res.priceRange.minValue = Math.min(res.priceRange.minValue, Math.min(...lineLevels) - pad);
          res.priceRange.maxValue = Math.max(res.priceRange.maxValue, Math.max(...lineLevels) + pad);
          return res;
        },
      });
    }

    tvChartInstance.timeScale().fitContent();

  } catch(err) {
    console.error("Candlestick chart error:", err);
    if (loading) loading.innerHTML = `<span style="color: var(--text-dim);">Could not load candles: ${escapeHtml(err.message)}</span>`;
  }
}

/* Drag the stop-loss line on the chart (cash-equity positions only). Saves only after you confirm. */
function enableSlDrag(container, tradeId, side, startSl, entry) {
  if (container._slDragCleanup) container._slDragCleanup();
  let dragging = false, current = startSl, saved = startSl;
  const tick = (p) => Math.round(p / 0.05) * 0.05;
  const yOf = (e) => e.clientY - container.getBoundingClientRect().top;
  const near = (e, reach = 8) => { const y = tvCandleSeries.priceToCoordinate(saved); return y != null && Math.abs(yOf(e) - y) <= reach; };
  const valid = (p) => String(side).toUpperCase() === "SELL" ? p > entry * 0.5 && p > 0 : p > 0 && p < entry * 1.5;
  function down(e) { if (!tvSlLine || container._lineBusy || !near(e)) return; container._lineBusy = true; dragging = true; tvChartInstance.applyOptions({ handleScroll: false, handleScale: false }); e.preventDefault(); }
  function move(e) {
    if (!dragging) { container.style.cursor = (tvSlLine && near(e)) ? "ns-resize" : ""; return; }
    const p = tvCandleSeries.coordinateToPrice(yOf(e)); if (p == null || !valid(p)) return;
    current = Number(tick(p).toFixed(2)); tvSlLine.applyOptions({ price: current });
    const tag = document.getElementById("tvChartSlTag"); if (tag) tag.textContent = `Stop-Loss: \u20b9${current.toFixed(2)} (not saved yet)`;
  }
  async function up() {
    if (!dragging) return; dragging = false; container._lineBusy = false;
    tvChartInstance.applyOptions({ handleScroll: true, handleScale: true });
    if (current === saved) return;
    const revert = () => { current = saved; tvSlLine.applyOptions({ price: saved }); const t = document.getElementById("tvChartSlTag"); if (t) t.textContent = `Stop-Loss: \u20b9${saved.toFixed(2)}`; };
    if (!window.confirm(`Move stop-loss to \u20b9${current.toFixed(2)}?`)) return revert();
    const res = await fetchPaperApi("/api/paper/position/modify", { method: "POST", body: JSON.stringify({ user_name: currentUserName, trade_id: tradeId, stop_loss: current }) });
    if (res && res.ok) {
      saved = current;
      const t = document.getElementById("tvChartSlTag"); if (t) t.textContent = `Stop-Loss: \u20b9${saved.toFixed(2)}`;
      if (res.state) { lastRenderedPositionsHash = ""; updateUiWithState(res.state); }
      showToast(res.message || "Stop-loss updated.", "success");
    } else { showToast((res && res.error) || "Could not move the stop-loss.", "error"); revert(); }
  }
  // Touch: a wider grab zone (finger), and the page must not scroll while the line is held
  const pt = (ev) => ({ clientY: (ev.touches[0] || ev.changedTouches[0]).clientY });
  function tStart(ev) { const e = pt(ev); if (!tvSlLine || !near(e, 22)) return; down({ clientY: e.clientY, preventDefault() {} }); ev.preventDefault(); }
  function tMove(ev) { if (!dragging) return; ev.preventDefault(); move(pt(ev)); }
  function tEnd() { up(); }
  function tCancel() { if (!dragging) return; container._lineBusy = false; current = saved; tvSlLine.applyOptions({ price: saved }); dragging = false; tvChartInstance.applyOptions({ handleScroll: true, handleScale: true }); const t = document.getElementById("tvChartSlTag"); if (t) t.textContent = `Stop-Loss: \u20b9${saved.toFixed(2)}`; }
  container.addEventListener("mousedown", down); window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  container.addEventListener("touchstart", tStart, { passive: false }); container.addEventListener("touchmove", tMove, { passive: false });
  container.addEventListener("touchend", tEnd); container.addEventListener("touchcancel", tCancel);
  container._slDragCleanup = () => { container.removeEventListener("mousedown", down); window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); container.removeEventListener("touchstart", tStart); container.removeEventListener("touchmove", tMove); container.removeEventListener("touchend", tEnd); container.removeEventListener("touchcancel", tCancel); container._slDragCleanup = null; };
}

/* Drag the target line on the chart (cash-equity positions only). Same rules as the stop-loss drag: confirm first. */
function enableTargetDrag(container, tradeId, side, startTp, entry) {
  if (container._tpDragCleanup) container._tpDragCleanup();
  let dragging = false, current = startTp, saved = startTp;
  const isSell = String(side).toUpperCase() === "SELL";
  const tick = (p) => Math.round(p / 0.05) * 0.05;
  const yOf = (e) => e.clientY - container.getBoundingClientRect().top;
  const near = (e, reach = 8) => { const y = tvCandleSeries.priceToCoordinate(saved); return y != null && Math.abs(yOf(e) - y) <= reach; };
  const valid = (p) => p > 0 && (isSell ? p < entry : p > entry);
  const lock = (on) => tvChartInstance.applyOptions({ handleScroll: !on, handleScale: !on });
  function down(e) { if (!tvTpLine || container._lineBusy || !near(e)) return; container._lineBusy = true; dragging = true; lock(true); e.preventDefault(); }
  function move(e) {
    if (!dragging) { if (!container._lineBusy) container.style.cursor = (tvTpLine && near(e)) ? "ns-resize" : container.style.cursor; return; }
    const p = tvCandleSeries.coordinateToPrice(yOf(e)); if (p == null || !valid(p)) return;
    current = Number(tick(p).toFixed(2)); tvTpLine.applyOptions({ price: current });
  }
  const revert = () => { current = saved; tvTpLine.applyOptions({ price: saved }); };
  async function up() {
    if (!dragging) return; dragging = false; container._lineBusy = false; lock(false);
    if (current === saved) return;
    if (!window.confirm(`Move target to \u20b9${current.toFixed(2)}?`)) return revert();
    const res = await fetchPaperApi("/api/paper/position/modify", { method: "POST", body: JSON.stringify({ user_name: currentUserName, trade_id: tradeId, target_price: current }) });
    if (res && res.ok) {
      saved = current;
      if (res.state) { lastRenderedPositionsHash = ""; updateUiWithState(res.state); }
      showToast(res.message || "Target updated.", "success");
    } else { showToast((res && res.error) || "Could not move the target.", "error"); revert(); }
  }
  const pt = (ev) => ({ clientY: (ev.touches[0] || ev.changedTouches[0]).clientY });
  function tStart(ev) { const e = pt(ev); if (!tvTpLine || container._lineBusy || !near(e, 22)) return; down({ clientY: e.clientY, preventDefault() {} }); ev.preventDefault(); }
  function tMove(ev) { if (!dragging) return; ev.preventDefault(); move(pt(ev)); }
  function tCancel() { if (!dragging) return; dragging = false; container._lineBusy = false; lock(false); revert(); }
  container.addEventListener("mousedown", down); window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  container.addEventListener("touchstart", tStart, { passive: false }); container.addEventListener("touchmove", tMove, { passive: false });
  container.addEventListener("touchend", up); container.addEventListener("touchcancel", tCancel);
  container._tpDragCleanup = () => { container.removeEventListener("mousedown", down); window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); container.removeEventListener("touchstart", tStart); container.removeEventListener("touchmove", tMove); container.removeEventListener("touchend", up); container.removeEventListener("touchcancel", tCancel); container._tpDragCleanup = null; };
}

async function resetCircuitBreaker() {
  const btn = document.getElementById("btnResetCircuitBreaker");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Resetting...';
  }
  try {
    const data = await fetchPaperApi("/api/paper/circuit-breaker/reset", {
      method: "POST",
      body: JSON.stringify({ user: currentUserName, user_name: currentUserName })
    });
    if (data && data.ok) {
      showToast("Circuit Breaker reset! Autonomous trading resumed.", "success");
      const cbBanner = document.getElementById("circuitBreakerBanner");
      if (cbBanner) cbBanner.style.display = "none";
      if (data.state) {
        updateUiWithState(data.state);
        syncConfigFormWithState(data.state);
      }
      // Instantly trigger tick and setup scan so trades continue immediately
      pollSessionTick();
      scanConfirmedSetups(null, false);
    } else {
      showToast((data && data.error) || "Could not reset circuit breaker", "error");
    }
  } catch(e) {
    showToast("Error resetting circuit breaker: " + e.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<i class="fa-solid fa-rotate-left"></i> Reset Circuit Breaker';
    }
  }
}

function escapeHtml(v) {
  return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

let sseEventSource = null;
let sseRetryTimer = null;
async function initSSEConnection() {
  if (!window.EventSource) return;
  if (sseEventSource) {
    try { sseEventSource.close(); } catch(e) {}
    sseEventSource = null;
  }
  const accessToken = localStorage.getItem("fg_access_token");
  if (!accessToken || window.__fgAuthDead) return;
  const ticketPath = "/api/paper/stream-ticket";
  const ticketUrl = window.FinGrowwApi && typeof window.FinGrowwApi.buildUrl === "function"
    ? window.FinGrowwApi.buildUrl(ticketPath) : ticketPath;
  let ticket = null;
  try {
    const r = await fetch(ticketUrl, { method: "POST", headers: { "Authorization": `Bearer ${accessToken}` } });
    if (r.ok) ticket = (await r.json()).ticket;
  } catch (_) {}
  if (!ticket) return;  // polling keeps the UI updated
  const streamPath = `/api/paper/stream?ticket=${encodeURIComponent(ticket)}`;
  const url = window.FinGrowwApi && typeof window.FinGrowwApi.buildUrl === "function"
    ? window.FinGrowwApi.buildUrl(streamPath)
    : streamPath;
  sseEventSource = new EventSource(url);
  sseEventSource.addEventListener("tick", (e) => {
    try {
      const state = JSON.parse(e.data);
      if (state && state.account) {
        updateUiWithState(state);
        const badge = document.getElementById("sseStatusBadge");
        if (badge) badge.style.display = "inline-flex";
      }
    } catch(err) {
      console.debug("SSE parse error:", err);
    }
  });
  sseEventSource.onerror = () => {
    const badge = document.getElementById("sseStatusBadge");
    if (badge) badge.style.display = "none";
    // Tickets expire after 60s, so never let EventSource auto-retry with a stale one.
    try { sseEventSource.close(); } catch (_) {}
    sseEventSource = null;
    clearTimeout(sseRetryTimer);
    if (!window.__fgAuthDead && localStorage.getItem("fg_access_token")) {
      sseRetryTimer = setTimeout(initSSEConnection, 15000);
    }
  };
}

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').then(reg => {
      if (reg && reg.update) reg.update();
    }).catch(err => {
      console.debug('Service Worker register error:', err);
    });
  });
}

async function pollSessionTick() {
  if (isSessionTicking || document.hidden) return;
  // If real-time SSE stream is actively connected, skip redundant HTTP polling
  if (sseEventSource && sseEventSource.readyState === EventSource.OPEN) {
    return;
  }
  isSessionTicking = true;
  try {
    const res = await fetchPaperApi("/api/paper/session/tick", { 
      method: "POST",
      body: JSON.stringify({ user_name: currentUserName })
    });
    if (res && res.state) {
      updateUiWithState(res.state);
      markFeed(true);
    } else if (res === null && localStorage.getItem("fg_access_token") && !window.__fgAuthDead) {
      markFeed(false);
    }
  } catch (e) {
    markFeed(false);
  } finally {
    isSessionTicking = false;
  }
}

// CSV Export with Complete Details & Zero 25-record limit
function exportTradesCsv(btnEl = null) {
  const btn = btnEl || document.getElementById("btnExportCsv");
  return withActionLock("export_csv", async () => {
    // 1. First attempt to fetch the complete trade list directly from the backend API
    let trades = [];
    try {
      const data = await fetchPaperApi(`/api/paper/trades?user=${encodeURIComponent(currentUserName)}&limit=all`);
      if (data && Array.isArray(data.trades) && data.trades.length > 0) {
        trades = data.trades;
      }
    } catch (e) {
      console.warn("Could not fetch trades from /api/paper/trades, falling back to session state", e);
    }

    // 2. Fallback to sessionState if API was unreachable or returned empty
    if (!trades || !trades.length) {
      trades = (sessionState && (sessionState.closed_trades || sessionState.recent_closed_trades)) || [];
    }

    if (!trades || !trades.length) {
      showToast("No completed trade records available to export.", "info");
      return;
    }

    // 3. Helper to escape CSV values according to RFC 4180
    function escapeCsvCell(val) {
      if (val === null || val === undefined) return '""';
      const str = String(val).replace(/"/g, '""');
      return `"${str}"`;
    }

    // 4. Comprehensive CSV Headers (All trade metrics & metadata)
    const headers = [
      "Trade ID",
      "Symbol",
      "Company Name",
      "Instrument Type",
      "Side",
      "Expiry / Contract",
      "Entry Time",
      "Exit Time",
      "Holding Duration",
      "Quantity",
      "Entry Price (₹)",
      "Exit Price (₹)",
      "Stop Loss (₹)",
      "Stop Loss %",
      "Target (₹)",
      "Target %",
      "Allocated Margin (₹)",
      "Gross PnL (₹)",
      "Charges & Taxes (₹)",
      "Slippage (₹)",
      "Net PnL (₹)",
      "ROI %",
      "Outcome",
      "Exit Reason",
      "Strategy",
      "Signal Rationale",
      "Market Data Source"
    ];

    // 5. Generate rows with all parameters
    const rows = trades.map(t => {
      const usedMargin = Number(t.allocated_margin ?? t.used_amount) || (Number(t.entry_price || 0) * Number(t.quantity || 0)) || 0;
      const entryP = Number(t.entry_price) || 0;
      const exitP = Number(t.exit_price) || 0;
      const grossPnl = Number(t.gross_pnl) || 0;
      const charges = Number(t.charges) || 0;
      const slippage = Number(t.slippage) || 0;
      const netPnl = Number(t.net_pnl) || 0;
      const roi = t.return_pct !== undefined ? Number(t.return_pct) : (usedMargin > 0 ? (netPnl / usedMargin) * 100 : 0);
      const isWin = t.is_win;

      return [
        t.trade_id || "",
        t.symbol || "",
        t.name || t.symbol || "",
        t.instrument_type || "EQUITY",
        t.side || "BUY",
        t.expiry_label || t.expiry_date || "N/A",
        t.entry_time || "",
        t.exit_time || t.closed_at || "",
        t.holding_duration_str || "--",
        t.quantity || 0,
        entryP.toFixed(2),
        exitP.toFixed(2),
        t.stop_loss !== null && t.stop_loss !== undefined ? Number(t.stop_loss).toFixed(2) : "",
        t.stop_loss_pct !== null && t.stop_loss_pct !== undefined ? `${t.stop_loss_pct}%` : "",
        t.target_price ? Number(t.target_price).toFixed(2) : "Open",
        t.target_pct ? `${t.target_pct}%` : "Open",
        usedMargin.toFixed(2),
        grossPnl.toFixed(2),
        charges.toFixed(2),
        slippage.toFixed(2),
        netPnl.toFixed(2),
        `${roi.toFixed(2)}%`,
        isWin ? "WIN" : "LOSS",
        t.exit_reason || "MANUAL_EXIT",
        t.strategy || "Intraday Momentum & Breakout",
        t.signal_rationale || "",
        t.market_data_source || "NSE Live"
      ].map(escapeCsvCell).join(",");
    });

    // 6. Build CSV string with UTF-8 BOM (\uFEFF) for Excel compatibility
    const csvContent = "\uFEFF" + [headers.map(escapeCsvCell).join(","), ...rows].join("\r\n");

    // 7. Download using modern Blob URL (supports thousands of rows with no browser URL length limits)
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute("download", `FinGroww_${currentUserName}_All_Trades_${Date.now()}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    showToast(`Successfully exported all ${trades.length} trade records with complete details.`, "success");
  }, btn, "Exporting...");
}

// -------------------------------------------------------------------------
// BACKTEST RUNNER MODAL
// -------------------------------------------------------------------------

function openBacktestModal() {
  document.getElementById("modalBacktest").classList.add("active");
}

async function runStrategyBacktest() {
  const btn = document.getElementById("btnRunBt");
  return withActionLock("run_backtest", async () => {
    const sym = document.getElementById("btSymbol").value;
    const strat = document.getElementById("btStrategy").value;
    const cap = parseFloat(document.getElementById("inpCapital").value) || 100000;

    const res = await fetchPaperApi("/api/paper/backtest", {
      method: "POST",
      body: JSON.stringify({ symbol: sym, strategy: strat, initial_capital: cap })
    });

    if (res) {
      document.getElementById("btResultsContainer").style.display = "block";
      document.getElementById("btResWinRate").textContent = `${res.win_rate.toFixed(1)}%`;
      document.getElementById("btResTotalTrades").textContent = `${res.total_trades} Trades`;
      document.getElementById("btResProfitFactor").textContent = res.profit_factor.toFixed(2);
      document.getElementById("btResNetReturn").textContent = `${res.return_pct >= 0 ? '+' : ''}${res.return_pct.toFixed(2)}% (${formatInr(res.net_profit_loss)})`;
      document.getElementById("btResNetReturn").style.color = res.net_profit_loss >= 0 ? "var(--accent-green)" : "var(--accent-red)";
      document.getElementById("btDisclaimer").textContent = res.disclaimer || "Historical backtest simulation.";
      showToast("Backtest simulation completed.", "success");
    }
  }, btn, "Simulating...");
}

// =========================================================================
// DUAL MODE TRADING CONTROLLER: PAPER SIMULATION VS REAL LIVE BROKER
// =========================================================================
let currentTradingMode = localStorage.getItem("fingroww_trading_mode") || "paper";
let currentPaperWsTab = localStorage.getItem("fingroww_paper_ws_tab_v2") || "all";
let activeBrokerData = null;

function switchPaperWorkspaceTab(tabKey, btnEl, scrollToTabs) {
  const validTabs = ["desk", "positions", "analytics", "history", "leaderboard", "all"];
  const target = validTabs.includes(tabKey) ? tabKey : "all";
  currentPaperWsTab = target;
  try { localStorage.setItem("fingroww_paper_ws_tab_v2", target); } catch (_) {}

  document.querySelectorAll("#paperWorkspaceTabs .paper-ws-tab").forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-ws-tab") === target);
  });

  const secDesk = document.getElementById("secWorkspaceDesk");
  const secPos = document.getElementById("secActivePositions");
  const secAna = document.getElementById("secPerformanceAnalytics");
  const secHist = document.getElementById("secTradeHistory");
  const secLb = document.getElementById("leaderboardSection");

  const map = {
    desk: [secDesk, secPos],
    positions: [secPos],
    analytics: [secAna],
    history: [secHist],
    leaderboard: [secLb],
    all: [secDesk, secPos, secAna, secHist, secLb],
  };
  const visibleSet = new Set(map[target] || [secDesk, secPos, secAna, secHist, secLb]);
  [secDesk, secPos, secAna, secHist, secLb].forEach(el => {
    if (!el) return;
    el.classList.toggle("ws-tab-hidden", !visibleSet.has(el));
  });

  if (target === "analytics" || target === "all") {
    setTimeout(() => {
      try { if (typeof stratChart !== "undefined" && stratChart) stratChart.resize(); } catch (_) {}
      try { if (typeof instChart !== "undefined" && instChart) instChart.resize(); } catch (_) {}
    }, 60);
  }
  if (scrollToTabs) {
    const navEl = document.getElementById("paperWorkspaceTabs");
    if (navEl) navEl.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

async function switchTradingMode(mode) {
  const normMode = String(mode || "paper").toLowerCase().trim();
  currentTradingMode = (normMode === "real") ? "real" : "paper";
  try {
    localStorage.setItem("fingroww_trading_mode", currentTradingMode);
  } catch (e) {}

  const tabPaper = document.getElementById("tabModePaper");
  const tabReal = document.getElementById("tabModeReal");
  const viewPaper = document.getElementById("viewPaperTrading");
  const viewReal = document.getElementById("viewRealTrading");
  const realBanner = document.getElementById("realModeUnifiedBanner");
  const heroTag = document.getElementById("unifiedHeroTag");
  const heroTitle = document.getElementById("unifiedHeroTitle");

  if (currentTradingMode === "real") {
    if (tabReal) tabReal.classList.add("active");
    if (tabPaper) tabPaper.classList.remove("active");
    try {
      await fetchPaperApi(`/api/broker/mode/toggle?user=${encodeURIComponent(currentUserName)}`, {
        method: "POST",
        body: JSON.stringify({ user: currentUserName, mode: "REAL" }),
      });
    } catch (_) {}
    await refreshBrokerStatus();
    try {
      const tRes = await fetchPaperApi("/api/paper/session/tick", {
        method: "POST",
        body: JSON.stringify({ user_name: currentUserName })
      });
      if (tRes && tRes.state) updateUiWithState(tRes.state);
    } catch (_) {}
    const isConnected = !!(activeBrokerData && (activeBrokerData.connected || (activeBrokerData.status && activeBrokerData.status.is_connected)));
    if (isConnected) {
      if (viewPaper) viewPaper.style.setProperty("display", "block", "important");
      if (viewReal) viewReal.style.setProperty("display", "none", "important");
      if (realBanner) realBanner.style.setProperty("display", "flex", "important");
      const bName = activeBrokerData.broker_name || activeBrokerData.broker || (activeBrokerData.status && activeBrokerData.status.broker_name) || "BROKER";
      if (heroTag) heroTag.innerHTML = `<i class="fa-solid fa-bolt"></i> REAL BROKER EXECUTION · LIVE CAPITAL (${bName})`;
      if (heroTitle) heroTitle.textContent = `AI Auto Real Broker Trading Dashboard`;
    } else {
      if (viewPaper) viewPaper.style.setProperty("display", "none", "important");
      if (viewReal) viewReal.style.setProperty("display", "block", "important");
      if (realBanner) realBanner.style.setProperty("display", "none", "important");
    }
  } else {
    window.__realBrokerFunds = null;
    try {
      await fetchPaperApi(`/api/broker/mode/toggle?user=${encodeURIComponent(currentUserName)}`, {
        method: "POST",
        headers: { "X-FG-Quiet": "1" },
        body: JSON.stringify({ user: currentUserName, mode: "PAPER" }),
      });
    } catch (_) {}
    if (tabPaper) tabPaper.classList.add("active");
    if (tabReal) tabReal.classList.remove("active");
    if (viewPaper) viewPaper.style.setProperty("display", "block", "important");
    if (viewReal) viewReal.style.setProperty("display", "none", "important");
    if (realBanner) realBanner.style.setProperty("display", "none", "important");
    if (heroTag) heroTag.innerHTML = `<i class="fa-solid fa-microchip"></i> PAPER EXECUTION · NSE CASH EQUITY · LIVE MARKET ONLY`;
    if (heroTitle) heroTitle.textContent = `AI Auto Paper Trading Dashboard`;
    const lblInit = document.getElementById("lblInitialCap");
    const lblAvail = document.getElementById("lblAvailableBal");
    const subInit = document.getElementById("subInitialCap");
    const btnStart = document.getElementById("btnStart");
    if (lblInit) lblInit.innerHTML = `Initial Virtual Capital <i class="fa-solid fa-wallet"></i>`;
    if (lblAvail) lblAvail.innerHTML = `Available Virtual Balance <i class="fa-solid fa-coins"></i>`;
    if (subInit) subInit.textContent = `Allocated base budget`;
    if (btnStart) btnStart.innerHTML = `<i class="fa-solid fa-play"></i> Start Auto Paper Trading`;
  }

  // Notify backend of mode toggle
  fetchPaperApi("/api/broker/mode/toggle", {
    method: "POST",
    headers: currentTradingMode === "paper" ? { "X-FG-Quiet": "1" } : {},
    body: JSON.stringify({ user: currentUserName, mode: currentTradingMode.toUpperCase() })
  }).catch(() => {});
}

// -------------------------------------------------------------------------
// INDIAN BROKER ECOSYSTEM & GATEWAY CONTROLLER (14+ BROKERS)
// -------------------------------------------------------------------------

let currentSelectedBrokerKey = "ZERODHA_KITE";

function setBrokerCategoryFilter(category, btn) {
  document.querySelectorAll(".broker-filter-pills .broker-filter-btn").forEach(b => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  filterBrokersList(category);
}

function filterBrokersList(forcedCategory) {
  const activeBtn = document.querySelector(".broker-filter-pills .broker-filter-btn.active");
  const category = forcedCategory || (activeBtn ? activeBtn.getAttribute("data-filter") : "all");
  const query = (document.getElementById("inpSearchBrokers")?.value || "").toLowerCase().trim();
  const cards = document.querySelectorAll("#brokerCardsGrid .broker-select-card");
  let visibleCount = 0;

  cards.forEach(card => {
    const cardCat = card.getAttribute("data-category") || "";
    const cardText = ((card.getAttribute("data-name") || "") + " " + card.textContent).toLowerCase();

    const catMatch = (category === "all" || cardCat === category);
    const searchMatch = (!query || cardText.includes(query));

    if (catMatch && searchMatch) {
      card.style.display = "flex";
      visibleCount++;
    } else {
      card.style.display = "none";
    }
  });

  const emptyMsg = document.getElementById("brokerEmptyFilterMsg");
  if (emptyMsg) {
    emptyMsg.style.display = visibleCount === 0 ? "block" : "none";
  }
}

function selectBrokerTab(brokerKey) {
  currentSelectedBrokerKey = brokerKey || "ZERODHA_KITE";

  const dropdown = document.getElementById("brokerSelectDropdown");
  if (dropdown) dropdown.value = currentSelectedBrokerKey;

  // Highlight matching quick chip
  const chips = document.querySelectorAll("#brokerQuickPillStrip .broker-filter-btn");
  chips.forEach(chip => {
    const onclickStr = chip.getAttribute("onclick") || "";
    if (onclickStr.includes(`'${currentSelectedBrokerKey}'`)) {
      chip.classList.add("active");
    } else {
      chip.classList.remove("active");
    }
  });

  renderBrokerFormFields(currentSelectedBrokerKey);
}

function onBrokerPlatformDropdownChange(val) {
  selectBrokerTab(val);
}

function renderBrokerFormFields(brokerKey) {
  const formMap = {
    ZERODHA_KITE: "brokerFieldsZerodha",
    ANGEL_ONE: "brokerFieldsAngel",
    DHAN: "brokerFieldsDhan",
    UPSTOX: "brokerFieldsUpstox",
    GROWW: "brokerFieldsGroww",
    KOTAK_NEO: "brokerFieldsKotakNeo",
    FYERS: "brokerFieldsFyers",
    SHOONYA: "brokerFieldsShoonya",
    ICICI_DIRECT: "brokerFieldsIciciDirect",
    HDFC_SKY: "brokerFieldsHdfcSky",
    PAYTM_MONEY: "brokerFieldsPaytmMoney",
    FIVE_PAISA: "brokerFieldsFivePaisa",
    ALICE_BLUE: "brokerFieldsAliceBlue",
    MOTILAL_OSWAL: "brokerFieldsMotilalOswal"
  };

  Object.entries(formMap).forEach(([bKey, formId]) => {
    const el = document.getElementById(formId);
    if (el) {
      el.style.display = (bKey === brokerKey) ? "block" : "none";
    }
  });
}

function openConnectBrokerModal(brokerKey) {
  const modal = document.getElementById("modalConnectBroker");
  if (!modal) return;
  modal.classList.add("active");

  selectBrokerTab(brokerKey || "ZERODHA_KITE");
}

async function submitBrokerConnection() {
  const btn = document.getElementById("btnSubmitBrokerConnect");
  const selected = currentSelectedBrokerKey || "ZERODHA_KITE";
  const credentials = {};

  if (selected === "ZERODHA_KITE") {
    credentials.api_key = (document.getElementById("kiteApiKey")?.value || "").trim();
    credentials.api_secret = (document.getElementById("kiteApiSecret")?.value || "").trim();
    credentials.request_token = (document.getElementById("kiteRequestToken")?.value || "").trim();
    credentials.user_id = (document.getElementById("kiteUserId")?.value || "").trim();
    if (!credentials.api_key || !credentials.request_token) {
      showToast("Please enter Kite API Key and Request Token.", "error");
      return;
    }
  } else if (selected === "ANGEL_ONE") {
    credentials.api_key = (document.getElementById("angelApiKey")?.value || "").trim();
    credentials.client_code = (document.getElementById("angelClientCode")?.value || "").trim();
    credentials.password = (document.getElementById("angelPassword")?.value || "").trim();
    credentials.totp = (document.getElementById("angelTotp")?.value || "").trim();
    if (!credentials.api_key || !credentials.client_code || !credentials.password) {
      showToast("Please enter SmartAPI Key, Client Code, and Password/MPIN.", "error");
      return;
    }
  } else if (selected === "DHAN") {
    credentials.client_id = (document.getElementById("dhanClientId")?.value || "").trim();
    credentials.access_token = (document.getElementById("dhanAccessToken")?.value || "").trim();
    if (!credentials.client_id || !credentials.access_token) {
      showToast("Please enter Dhan Client ID and Access Token.", "error");
      return;
    }
  } else if (selected === "UPSTOX") {
    credentials.client_id = (document.getElementById("upstoxClientId")?.value || "").trim();
    credentials.access_token = (document.getElementById("upstoxAccessToken")?.value || "").trim();
    if (!credentials.access_token) {
      showToast("Please enter Upstox API v2 Access Token.", "error");
      return;
    }
  } else if (selected === "GROWW") {
    credentials.client_id = (document.getElementById("growwClientId")?.value || "").trim();
    credentials.access_token = (document.getElementById("growwAccessToken")?.value || "").trim();
    if (!credentials.client_id || !credentials.access_token) {
      showToast("Please enter Groww Client ID and Access Token / API Key.", "error");
      return;
    }
  } else if (selected === "KOTAK_NEO") {
    credentials.consumer_key = (document.getElementById("kotakConsumerKey")?.value || "").trim();
    credentials.consumer_secret = (document.getElementById("kotakConsumerSecret")?.value || "").trim();
    credentials.access_token = (document.getElementById("kotakAccessToken")?.value || "").trim();
    credentials.mobile = (document.getElementById("kotakMobile")?.value || "").trim();
    if (!credentials.consumer_key || !credentials.access_token) {
      showToast("Please enter Kotak Neo Consumer Key and Access Token.", "error");
      return;
    }
  } else if (selected === "FYERS") {
    credentials.app_id = (document.getElementById("fyersAppId")?.value || "").trim();
    credentials.access_token = (document.getElementById("fyersAccessToken")?.value || "").trim();
    if (!credentials.app_id || !credentials.access_token) {
      showToast("Please enter Fyers App ID and API v3 Access Token.", "error");
      return;
    }
  } else if (selected === "SHOONYA") {
    credentials.user_id = (document.getElementById("shoonyaUserId")?.value || "").trim();
    credentials.password = (document.getElementById("shoonyaPassword")?.value || "").trim();
    credentials.vendor_code = (document.getElementById("shoonyaVendorCode")?.value || "").trim();
    credentials.api_key = (document.getElementById("shoonyaApiKey")?.value || "").trim();
    if (!credentials.user_id || !credentials.password) {
      showToast("Please enter Shoonya User ID and Password.", "error");
      return;
    }
  } else if (selected === "ICICI_DIRECT") {
    credentials.api_key = (document.getElementById("iciciApiKey")?.value || "").trim();
    credentials.api_secret = (document.getElementById("iciciApiSecret")?.value || "").trim();
    credentials.session_token = (document.getElementById("iciciSessionToken")?.value || "").trim();
    if (!credentials.api_key || !credentials.session_token) {
      showToast("Please enter ICICI Breeze API Key and Session Token.", "error");
      return;
    }
  } else if (selected === "HDFC_SKY") {
    credentials.api_key = (document.getElementById("hdfcApiKey")?.value || "").trim();
    credentials.user_id = (document.getElementById("hdfcUserId")?.value || "").trim();
    credentials.access_token = (document.getElementById("hdfcAccessToken")?.value || "").trim();
    if (!credentials.api_key || !credentials.access_token) {
      showToast("Please enter HDFC Sky API Key and Access Token.", "error");
      return;
    }
  } else if (selected === "PAYTM_MONEY") {
    credentials.api_key = (document.getElementById("paytmApiKey")?.value || "").trim();
    credentials.api_secret = (document.getElementById("paytmApiSecret")?.value || "").trim();
    credentials.request_token = (document.getElementById("paytmRequestToken")?.value || "").trim();
    if (!credentials.api_key || !credentials.request_token) {
      showToast("Please enter Paytm Money API Key and Request Token.", "error");
      return;
    }
  } else if (selected === "FIVE_PAISA") {
    credentials.user_id = (document.getElementById("fivePaisaUserId")?.value || "").trim();
    credentials.password = (document.getElementById("fivePaisaPassword")?.value || "").trim();
    credentials.user_key = (document.getElementById("fivePaisaUserKey")?.value || "").trim();
    credentials.encryption_key = (document.getElementById("fivePaisaEncryptionKey")?.value || "").trim();
    if (!credentials.user_id || !credentials.user_key) {
      showToast("Please enter 5Paisa Client Code and User Key.", "error");
      return;
    }
  } else if (selected === "ALICE_BLUE") {
    credentials.user_id = (document.getElementById("aliceUserId")?.value || "").trim();
    credentials.api_key = (document.getElementById("aliceApiKey")?.value || "").trim();
    credentials.session_token = (document.getElementById("aliceSessionToken")?.value || "").trim();
    if (!credentials.user_id || !credentials.api_key) {
      showToast("Please enter Alice Blue User ID and API Key.", "error");
      return;
    }
  } else if (selected === "MOTILAL_OSWAL") {
    credentials.client_code = (document.getElementById("motilalClientCode")?.value || "").trim();
    credentials.password = (document.getElementById("motilalPassword")?.value || "").trim();
    credentials.api_key = (document.getElementById("motilalApiKey")?.value || "").trim();
    credentials.totp = (document.getElementById("motilalTotp")?.value || "").trim();
    if (!credentials.client_code || !credentials.api_key) {
      showToast("Please enter Motilal Oswal Client Code and API Key.", "error");
      return;
    }
  }

  await withActionLock("connect_broker", async () => {
    try {
      const res = await fetchPaperApi("/api/broker/connect", {
        method: "POST",
        body: JSON.stringify({
          user: currentUserName,
          broker: selected,
          credentials: credentials
        })
      });

      if (res && res.success) {
        closeModal("modalConnectBroker");
        showToast(`🎉 Connected to ${res.broker_name || selected} successfully!`, "success");
        await switchTradingMode("real");
      } else {
        showToast(res && res.error ? res.error : "Failed to authenticate with broker.", "error");
      }
    } catch (err) {
      showToast("Network error connecting to broker API.", "error");
    }
  }, btn, "Authenticating...");
}

function disconnectBroker() {
  const modal = document.getElementById("modalDisconnectBroker");
  if (modal) modal.classList.add("active");
}

async function confirmDisconnectBroker() {
  const btn = document.getElementById("btnConfirmDisconnectBroker");
  await withActionLock("disconnect_broker", async () => {
    try {
      const res = await fetchPaperApi(`/api/broker/disconnect?user=${encodeURIComponent(currentUserName)}`, {
        method: "POST",
        body: JSON.stringify({ user: currentUserName })
      });
      closeModal("modalDisconnectBroker");
      if (res && (res.success || res.ok)) {
        activeBrokerData = null;
        window.__realBrokerFunds = null;
        realLastFundsData = null;
        const realBanner = document.getElementById("realModeUnifiedBanner");
        if (realBanner) realBanner.style.setProperty("display", "none", "important");
        await refreshBrokerStatus();
        await switchTradingMode("paper");
        try {
          const tRes = await fetchPaperApi("/api/paper/session/tick", {
            method: "POST",
            body: JSON.stringify({ user_name: currentUserName })
          });
          if (tRes && tRes.state) updateUiWithState(tRes.state);
        } catch (_) {}
        showToast("Live broker disconnected. Moved to Paper Trading mode.", "info");
      } else {
        showToast((res && res.error) || "Failed to disconnect broker.", "error");
      }
    } catch (err) {
      closeModal("modalDisconnectBroker");
      showToast("Error disconnecting broker.", "error");
    }
  }, btn, "Disconnecting...");
}

let currentRealWsTab = localStorage.getItem("fingroww_real_ws_tab") || "all";
let currentRealOrderFilter = "ALL";
let cachedRealBrokerOrders = [];
let realLastFundsData = null;

function switchRealWorkspaceTab(tabKey, btnEl) {
  const valid = ["desk", "positions", "orders", "all"];
  const target = valid.includes(tabKey) ? tabKey : "all";
  currentRealWsTab = target;
  try { localStorage.setItem("fingroww_real_ws_tab", target); } catch (_) {}

  document.querySelectorAll("#realWorkspaceTabs .paper-ws-tab").forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-real-tab") === target);
  });

  const sDesk = document.getElementById("secRealDesk");
  const sPos = document.getElementById("secRealPositions");
  const sOrd = document.getElementById("secRealOrders");
  const map = {
    desk: [sDesk],
    positions: [sPos],
    orders: [sOrd],
    all: [sDesk, sPos, sOrd],
  };
  const visible = new Set(map[target] || [sDesk, sPos, sOrd]);
  [sDesk, sPos, sOrd].forEach(el => {
    if (el) el.classList.toggle("ws-tab-hidden", !visible.has(el));
  });
}

function appendRealTerminalLog(tag, message) {
  const stream = document.getElementById("realTerminalStream");
  if (!stream) return;
  const nowStr = new Date().toLocaleTimeString("en-IN", { hour12: false });
  let cls = "st-sys";
  if (tag === "ORDER" || tag === "CONNECT") cls = "st-order";
  else if (tag === "PANIC" || tag === "ERROR") cls = "st-warn";
  else if (tag === "EXIT" || tag === "CANCEL") cls = "st-exit";
  else if (tag === "SYNC") cls = "st-scan";

  const row = document.createElement("div");
  row.className = "stream-row";
  row.innerHTML = `<span class="stream-time">${nowStr}</span><span class="stream-type ${cls}">${tag}</span><span class="stream-msg"></span>`;
  row.querySelector(".stream-msg").textContent = String(message || "");
  stream.insertBefore(row, stream.firstChild);
  while (stream.children.length > 40) {
    stream.removeChild(stream.lastChild);
  }
}

function renderRealConfirmedSetups(setups) {
  const box = document.getElementById("realConfirmedSetupsList");
  const cnt = document.getElementById("lblRealScannedCount");
  if (!box) return;
  const items = Array.isArray(setups) ? setups.slice(0, 8) : [];
  if (cnt) cnt.textContent = `${(setups || []).length} live signals`;
  if (items.length === 0) {
    box.innerHTML = `<div style="padding:12px;text-align:center;color:var(--text-dim);font-size:12px;">No confirmed 15m setups detected right now.</div>`;
    return;
  }
  box.innerHTML = items.map((s, idx) => {
    const sym = String(s.symbol || "--").replace(/'/g, "");
    const side = s.side === "SELL" ? "SELL" : "BUY";
    const entry = Number(s.entry_price || 0);
    const sl = Number(s.stop_loss || (entry * (side === "BUY" ? 0.985 : 1.015))).toFixed(2);
    const tgt = Number(s.target_price || (entry * (side === "BUY" ? 1.03 : 0.97))).toFixed(2);
    return `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 11px;background:var(--bg-surface);border:1px solid var(--border-subtle);border-radius:var(--radius-sm);font-size:12px;">
        <div style="min-width:0;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="trade-badge ${side === 'BUY' ? 'badge-buy' : 'badge-sell'}">${side}</span>
            <strong style="color:var(--text-main);">${sym}</strong>
            <span style="font-size:10.5px;color:var(--text-dim);">${s.strategy || ''}</span>
          </div>
          <div style="font-size:11px;color:var(--text-muted);margin-top:3px;">
            LTP ${formatInr(entry)} &bull; SL ${formatInr(sl)} &bull; Tgt ${formatInr(tgt)}
          </div>
        </div>
        <button type="button" class="btn btn-sm btn-outline-cyan" style="padding:4px 10px;font-size:11px;flex-shrink:0;" onclick="prefillRealQuickOrder('${sym}', '${side}', ${sl}, ${tgt})">
          <i class="fa-solid fa-bolt"></i> Load
        </button>
      </div>`;
  }).join("");
}

function prefillRealQuickOrder(symbol, side, sl, target) {
  const symEl = document.getElementById("realQuickSymbol");
  const sideEl = document.getElementById("realQuickSide");
  const slEl = document.getElementById("realQuickSL");
  const tgtEl = document.getElementById("realQuickTarget");
  if (symEl) symEl.value = symbol || "";
  if (sideEl) sideEl.value = side === "SELL" ? "SELL" : "BUY";
  if (slEl && sl) slEl.value = Number(sl).toFixed(2);
  if (tgtEl && target) tgtEl.value = Number(target).toFixed(2);
  showToast(`Loaded ${symbol} (${side}) into Real Order Desk`, "info");
  appendRealTerminalLog("SYNC", `Prefilled ${symbol} ${side} with SL ₹${sl} & Target ₹${target}`);
}

async function submitRealQuickOrder() {
  if (!activeBrokerData || !activeBrokerData.connected) {
    showToast("Please connect your broker first.", "error");
    return;
  }
  const symbol = (document.getElementById("realQuickSymbol")?.value || "").trim().toUpperCase();
  const side = (document.getElementById("realQuickSide")?.value || "BUY").toUpperCase();
  const qty = Math.max(1, parseInt(document.getElementById("realQuickQty")?.value || "1", 10) || 1);
  const product = document.getElementById("realQuickProduct")?.value || "MIS";
  const sl = parseFloat(document.getElementById("realQuickSL")?.value || "0") || 0;
  const targetVal = parseFloat(document.getElementById("realQuickTarget")?.value || "0") || 0;

  if (!symbol || sl <= 0) {
    showToast("Symbol and mandatory Stop-Loss (> 0) are required.", "error");
    return;
  }

  const btn = document.getElementById("btnRealQuickExecute");
  return withActionLock("submit_real_quick", async () => {
    const res = await fetchPaperApi("/api/broker/order/place", {
      method: "POST",
      body: JSON.stringify({
        user: currentUserName,
        symbol: symbol,
        side: side,
        quantity: qty,
        product: product,
        order_type: "MARKET",
        stop_loss: sl,
        target_price: targetVal > 0 ? targetVal : undefined
      })
    });
    if (res && (res.ok || res.success)) {
      const oid = (res.order && res.order.order_id) || res.order_id || "OK";
      showToast(`Real Order Placed: ${symbol} ${side} x${qty} (ID: ${oid})`, "success");
      appendRealTerminalLog("ORDER", `${symbol} ${side} x${qty} (${product}) placed with SL ₹${sl.toFixed(2)} | ID: ${oid}`);
      await syncRealTerminalAll(null, true);
    } else {
      const err = (res && res.error) || "Real broker order rejected.";
      showToast(err, "error");
      appendRealTerminalLog("ERROR", `${symbol} ${side} rejected: ${err}`);
    }
  }, btn, "Sending to Broker...");
}

let _brokerStatusSyncInFlight = false;
function handleBrokerDisconnectedResponse(res) {
  if (!res) return false;
  const err = String(res.error || "").toLowerCase();
  if (res.status === 400 && err.includes("no broker connected")) {
    if (activeBrokerData) activeBrokerData.connected = false;
    if (!_brokerStatusSyncInFlight) {
      _brokerStatusSyncInFlight = true;
      Promise.resolve(refreshBrokerStatus()).finally(() => {
        _brokerStatusSyncInFlight = false;
      });
    }
    return true;
  }
  return false;
}

async function syncRealTerminalAll(btnEl = null, silent = false) {
  if (!activeBrokerData || !activeBrokerData.connected) return;
  const run = async () => {
    await Promise.all([
      fetchBrokerFunds(),
      fetchBrokerPositions(),
      fetchBrokerOrders()
    ]);
    if (!silent) {
      showToast("Real broker margins, positions & order book synced.", "success");
      appendRealTerminalLog("SYNC", "Synchronized live funds, open positions, and today's order book.");
    }
  };
  if (btnEl) {
    return withActionLock("sync_real_all", run, btnEl, "Syncing...");
  }
  return run();
}

function setRealOrderFilter(filterKey, btnEl) {
  currentRealOrderFilter = filterKey || "ALL";
  document.querySelectorAll("#secRealOrders .lb-seg-btn").forEach(b => b.classList.remove("active"));
  if (btnEl) btnEl.classList.add("active");
  renderRealOrdersTable();
}

function renderRealOrdersTable() {
  const tbody = document.getElementById("tblRealBrokerOrders");
  if (!tbody) return;
  let rows = Array.isArray(cachedRealBrokerOrders) ? cachedRealBrokerOrders : [];
  if (currentRealOrderFilter === "COMPLETE") {
    rows = rows.filter(o => ["COMPLETE", "TRADED", "EXECUTED"].includes(String(o.status || "").toUpperCase()));
  } else if (currentRealOrderFilter === "OPEN") {
    rows = rows.filter(o => ["OPEN", "PENDING", "TRIGGER PENDING", "VALIDATION PENDING"].includes(String(o.status || "").toUpperCase()));
  }

  if (rows.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-table-state"><i class="fa-solid fa-clock-rotate-left"></i><div>No matching broker orders found.</div></td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map(o => {
    const statusUp = String(o.status || "OPEN").toUpperCase();
    let statusBadge = `<span style="font-size:10px; padding:2px 7px; border-radius: var(--radius-sm); background:rgba(213, 166, 74, 0.16); color:var(--accent-blue); font-weight:700;">${statusUp}</span>`;
    if (statusUp === "COMPLETE" || statusUp === "TRADED") {
      statusBadge = `<span style="font-size:10px; padding:2px 7px; border-radius: var(--radius-sm); background:var(--accent-green-dim); color:var(--accent-green); font-weight:700;">COMPLETE</span>`;
    } else if (statusUp === "REJECTED" || statusUp === "CANCELLED") {
      statusBadge = `<span style="font-size:10px; padding:2px 7px; border-radius: var(--radius-sm); background:var(--accent-red-dim); color:var(--accent-red); font-weight:700;">${statusUp}</span>`;
    }
    const isBuy = String(o.side || "BUY").toUpperCase() === "BUY";
    const oid = String(o.order_id || "").replace(/'/g, "");
    const canCancel = ["OPEN", "PENDING", "TRIGGER PENDING", "VALIDATION PENDING"].includes(statusUp) && oid;
    const cancelBtn = canCancel
      ? `<button type="button" class="btn btn-sm btn-outline" style="padding:2px 8px;font-size:11px;color:var(--accent-red);border-color:rgba(100, 116, 139, 0.35);" onclick="cancelRealBrokerOrder('${oid}')">Cancel</button>`
      : `<span style="font-size:11px;color:var(--text-dim);">—</span>`;

    return `
      <tr>
        <td style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${o.order_id || '--'}</td>
        <td style="font-size:11px; color:var(--text-dim);">${o.order_timestamp ? new Date(o.order_timestamp).toLocaleTimeString() : '--'}</td>
        <td style="font-weight:700; color:var(--text-main);">${o.symbol || '--'}</td>
        <td><span class="trade-badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${o.side || 'BUY'}</span></td>
        <td style="font-family:var(--font-mono);">${o.quantity || 0}</td>
        <td style="font-family:var(--font-mono);">₹${Number(o.price || 0).toFixed(2)}</td>
        <td style="font-size:11px; color:var(--text-dim);">${o.order_type || 'MARKET'}</td>
        <td>${statusBadge}</td>
        <td>${cancelBtn}</td>
      </tr>
    `;
  }).join("");
}

async function cancelRealBrokerOrder(orderId) {
  if (!orderId || !confirm(`Cancel pending broker order ${orderId}?`)) return;
  try {
    const res = await fetchPaperApi("/api/broker/order/cancel", {
      method: "POST",
      body: JSON.stringify({ user: currentUserName, order_id: orderId })
    });
    if (res && (res.ok || res.success)) {
      showToast(`Order cancelled: ${orderId}`, "info");
      appendRealTerminalLog("CANCEL", `Cancelled pending order ${orderId}`);
      await syncRealTerminalAll(null, true);
    } else {
      showToast((res && res.error) || "Could not cancel order.", "error");
    }
  } catch (e) {
    showToast("Network error cancelling order.", "error");
  }
}

async function refreshBrokerStatus() {
  try {
    const res = await fetchPaperApi(`/api/broker/status?user=${encodeURIComponent(currentUserName)}`);
    const statusDot = document.getElementById("brokerLiveStatusDot");
    const statusText = document.getElementById("brokerLiveStatusText");
    const statusBadge = document.getElementById("brokerLiveStatusBadge");
    const lblBrokerName = document.getElementById("lblBrokerActiveName");
    const lblClientId = document.getElementById("lblBrokerClientId");
    const hudBrokerName = document.getElementById("hudRealBrokerName");
    const hudClientId = document.getElementById("hudRealClientId");
    const btnOpenModal = document.getElementById("btnOpenConnectModal");
    const disconnectedHero = document.getElementById("brokerDisconnectedSetup");
    const connectedTerminal = document.getElementById("brokerConnectedTerminal");

    const isConnected = !!(res && (res.connected || (res.status && res.status.is_connected)));
    const brokerName = (res && (res.broker_name || res.broker || (res.status && res.status.broker_name))) || null;
    const clientId = (res && (res.client_id || (res.status && res.status.client_id))) || null;

    if (isConnected) {
      const wasDisconnected = !activeBrokerData;
      activeBrokerData = res;
      if (statusDot) statusDot.style.background = "#D5A64A";
      if (statusText) statusText.textContent = "CONNECTED (LIVE)";
      if (statusBadge) {
        statusBadge.style.background = "rgba(213, 166, 74, 0.15)";
        statusBadge.style.borderColor = "rgba(213, 166, 74, 0.4)";
        statusBadge.style.color = "var(--accent-green)";
      }
      if (lblBrokerName) lblBrokerName.textContent = brokerName || "Live Broker";
      if (lblClientId) lblClientId.textContent = clientId || "--";
      if (hudBrokerName) hudBrokerName.textContent = brokerName || "Live Broker";
      if (hudClientId) hudClientId.textContent = clientId || "Live Session";
      if (btnOpenModal) btnOpenModal.innerHTML = '<i class="fa-solid fa-repeat"></i> Switch Broker';
      if (disconnectedHero) disconnectedHero.style.setProperty("display", "none", "important");
      if (connectedTerminal) connectedTerminal.style.setProperty("display", "block", "important");

      const realBanner = document.getElementById("realModeUnifiedBanner");
      const unifiedBadge = document.getElementById("unifiedBrokerBadge");
      const unifiedClient = document.getElementById("unifiedBrokerClient");
      const unifiedCash = document.getElementById("unifiedBrokerCash");
      const unifiedUsed = document.getElementById("unifiedBrokerUsed");
      if (unifiedBadge) unifiedBadge.textContent = `${brokerName || "BROKER"} LIVE`;
      if (unifiedClient) unifiedClient.textContent = clientId || "--";
      if (currentTradingMode === "real") {
        const viewPaper = document.getElementById("viewPaperTrading");
        const viewReal = document.getElementById("viewRealTrading");
        if (viewPaper) viewPaper.style.setProperty("display", "block", "important");
        if (viewReal) viewReal.style.setProperty("display", "none", "important");
        if (realBanner) realBanner.style.setProperty("display", "flex", "important");
        const heroTag = document.getElementById("unifiedHeroTag");
        const heroTitle = document.getElementById("unifiedHeroTitle");
        if (heroTag) heroTag.innerHTML = `<i class="fa-solid fa-bolt"></i> REAL BROKER EXECUTION · LIVE CAPITAL (${brokerName || "BROKER"})`;
        if (heroTitle) heroTitle.textContent = `AI Auto Real Broker Trading Dashboard`;
        const lblInit = document.getElementById("lblInitialCap");
        const lblAvail = document.getElementById("lblAvailableBal");
        const subInit = document.getElementById("subInitialCap");
        const btnStart = document.getElementById("btnStart");
        if (lblInit) lblInit.innerHTML = `Live Broker Capital <i class="fa-solid fa-wallet"></i>`;
        if (lblAvail) lblAvail.innerHTML = `Available Broker Balance <i class="fa-solid fa-coins"></i>`;
        if (subInit) subInit.textContent = `${brokerName || "Broker"} live funds`;
        if (btnStart) btnStart.innerHTML = `<i class="fa-solid fa-play"></i> Start Real Auto Trading`;
        fetchPaperApi(`/api/broker/funds?user=${encodeURIComponent(currentUserName)}`).then(fRes => {
          const f = (fRes && (fRes.funds || fRes)) || {};
          const avail = Number(f.available_cash || 0);
          const used = Number(f.used_margin || 0);
          const total = Number(f.total_balance || (avail + used));
          if (f.available_cash !== undefined) {
            window.__realBrokerFunds = { total, avail, used };
          }
          if (unifiedCash && f.available_cash !== undefined) unifiedCash.textContent = formatInr(avail);
          if (unifiedUsed && f.used_margin !== undefined) unifiedUsed.textContent = formatInr(used);
          const mInit = document.getElementById("metricInitialCap");
          const mAvail = document.getElementById("metricAvailableBal");
          const mAlloc = document.getElementById("metricAllocatedMargin");
          if (mInit && f.available_cash !== undefined) mInit.textContent = formatInr(total);
          if (mAvail && f.available_cash !== undefined) mAvail.textContent = formatInr(avail);
          if (mAlloc && f.used_margin !== undefined) mAlloc.textContent = formatInr(used);
        }).catch(() => {});
      }

      switchRealWorkspaceTab(currentRealWsTab);
      if (wasDisconnected) {
        appendRealTerminalLog("CONNECT", `Connected to ${brokerName || "Broker"} (${clientId || "Active"}). Real execution unlocked.`);
        if (typeof renderRealConfirmedSetups === "function" && cachedScannedSetups.length > 0) {
          renderRealConfirmedSetups(cachedScannedSetups);
        }
      }

      await syncRealTerminalAll(null, true);
    } else {
      activeBrokerData = null;
      if (statusDot) statusDot.style.background = "#64748B";
      if (statusText) statusText.textContent = "DISCONNECTED";
      if (statusBadge) {
        statusBadge.style.background = "rgba(100, 116, 139, 0.15)";
        statusBadge.style.borderColor = "rgba(100, 116, 139, 0.4)";
        statusBadge.style.color = "var(--accent-red)";
      }
      if (lblBrokerName) lblBrokerName.textContent = "No Broker";
      if (lblClientId) lblClientId.textContent = "--";
      if (btnOpenModal) btnOpenModal.innerHTML = '<i class="fa-solid fa-plug"></i> Connect Broker';
      if (disconnectedHero) disconnectedHero.style.setProperty("display", "block", "important");
      if (connectedTerminal) connectedTerminal.style.setProperty("display", "none", "important");
    }
  } catch (e) {
    console.error("Broker status fetch failed", e);
  }
}

async function fetchBrokerFunds() {
  try {
    const res = await fetchPaperApi(`/api/broker/funds?user=${encodeURIComponent(currentUserName)}`);
    if (handleBrokerDisconnectedResponse(res)) return;
    if (res && (res.ok || res.success) && res.funds) {
      const f = res.funds;
      realLastFundsData = f;
      const avail = Number(f.available_cash || 0);
      const used = Number(f.used_margin || 0);
      const total = Number(f.total_balance || (avail + used));
      const utilPct = total > 0 ? ((used / total) * 100).toFixed(1) : "0.0";

      const cashEl = document.getElementById("lblRealBrokerCash");
      const usedEl = document.getElementById("lblRealBrokerUsedMargin");
      const totEl = document.getElementById("lblRealBrokerTotalBalance");
      const utilEl = document.getElementById("lblRealMarginUtil");
      if (cashEl) cashEl.textContent = `₹${avail.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      if (usedEl) usedEl.textContent = `₹${used.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      if (totEl) totEl.textContent = `₹${total.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      if (utilEl) utilEl.textContent = `${utilPct}% Margin Utilized`;
    }
  } catch (e) {
    console.error("Error fetching broker funds", e);
  }
}

async function fetchBrokerPositions() {
  try {
    const res = await fetchPaperApi(`/api/broker/positions?user=${encodeURIComponent(currentUserName)}`);
    if (handleBrokerDisconnectedResponse(res)) return;
    const tbody = document.getElementById("tblRealBrokerPositions");
    const countEl = document.getElementById("lblRealBrokerPositionsCount");
    const pnlEl = document.getElementById("lblRealBrokerPnl");
    const heroCard = document.getElementById("cardRealNetPnl");
    const posBadge = document.getElementById("tabRealPosBadge");
    if (!tbody) return;

    if (res && (res.ok || res.success) && Array.isArray(res.positions) && res.positions.length > 0) {
      if (countEl) countEl.textContent = `${res.positions.length} Open Position${res.positions.length > 1 ? 's' : ''}`;
      if (posBadge) posBadge.textContent = String(res.positions.length);
      let totalPnl = 0;
      tbody.innerHTML = res.positions.map(p => {
        const pnl = Number(p.pnl || 0);
        totalPnl += pnl;
        const pnlColor = pnl >= 0 ? "var(--accent-green)" : "var(--accent-red)";
        const pnlSign = pnl >= 0 ? "+" : "";
        const isBuy = String(p.side || "BUY").toUpperCase() === "BUY";
        const sym = (p.symbol || "--").replace(/'/g, "\\'");
        const prod = (p.product || "MIS").replace(/'/g, "\\'");
        return `
          <tr>
            <td style="font-weight:700; color:var(--text-main);">${p.symbol || "--"}</td>
            <td><span class="trade-badge ${isBuy ? 'badge-buy' : 'badge-sell'}">${p.side || 'BUY'}</span></td>
            <td style="font-family:var(--font-mono);">${p.quantity || 0}</td>
            <td style="font-family:var(--font-mono);">₹${Number(p.average_price || 0).toFixed(2)}</td>
            <td style="font-family:var(--font-mono);">₹${Number(p.last_price || 0).toFixed(2)}</td>
            <td style="font-weight:800; font-family:var(--font-mono); color:${pnlColor};">${pnlSign}₹${pnl.toFixed(2)}</td>
            <td><span style="font-size:10.5px; color:var(--text-dim); font-weight:700;">${p.product || "MIS"}</span></td>
            <td>
              <button type="button" class="btn btn-sm btn-outline" onclick="squareOffRealPosition('${sym}', '${prod}', ${p.quantity || 0})" style="padding:3px 10px; font-size:11px; color:var(--accent-red); border-color:rgba(100, 116, 139, 0.35);">
                Close
              </button>
            </td>
          </tr>
        `;
      }).join("");

      if (pnlEl) {
        const sign = totalPnl >= 0 ? "+" : "";
        pnlEl.textContent = `${sign}₹${totalPnl.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
        pnlEl.style.color = totalPnl >= 0 ? "var(--accent-green)" : "var(--accent-red)";
      }
      if (heroCard) {
        heroCard.classList.toggle("is-loss", totalPnl < 0);
      }
    } else {
      if (countEl) countEl.textContent = "0 Open Positions";
      if (posBadge) posBadge.textContent = "0";
      if (pnlEl) {
        pnlEl.textContent = "₹0.00";
        pnlEl.style.color = "var(--text-main)";
      }
      if (heroCard) heroCard.classList.remove("is-loss");
      tbody.innerHTML = `<tr><td colspan="8" class="empty-table-state"><i class="fa-solid fa-layer-group"></i><div>No open real positions on broker terminal.</div></td></tr>`;
    }
  } catch (e) {
    console.error("Error fetching broker positions", e);
  }
}

async function fetchBrokerOrders() {
  try {
    const res = await fetchPaperApi(`/api/broker/orders?user=${encodeURIComponent(currentUserName)}`);
    if (handleBrokerDisconnectedResponse(res)) return;
    if (res && (res.ok || res.success) && Array.isArray(res.orders)) {
      cachedRealBrokerOrders = res.orders;
    } else {
      cachedRealBrokerOrders = [];
    }
    const cntVal = document.getElementById("lblRealOrdersCountVal");
    const cntSub = document.getElementById("lblRealOrdersSub");
    const ordBadge = document.getElementById("tabRealOrdersBadge");
    if (cntVal) cntVal.textContent = String(cachedRealBrokerOrders.length);
    if (ordBadge) ordBadge.textContent = String(cachedRealBrokerOrders.length);
    if (cntSub) {
      const doneCount = cachedRealBrokerOrders.filter(o => ["COMPLETE", "TRADED"].includes(String(o.status || "").toUpperCase())).length;
      cntSub.textContent = `${doneCount} Filled Today`;
    }
    renderRealOrdersTable();
  } catch (e) {
    console.error("Error fetching broker orders", e);
  }
}

async function panicSquareOffRealBroker() {
  if (!confirm("PANIC SQUARE-OFF: Are you sure you want to CLOSE ALL real broker positions immediately at market price?")) return;

  try {
    const res = await fetchPaperApi("/api/broker/square-off-all", {
      method: "POST",
      body: JSON.stringify({ user: currentUserName })
    });
    if (res && (res.ok || res.success)) {
      showToast(`Panic square-off completed! Closed ${res.closed_count || 0} positions.`, "warning");
      appendRealTerminalLog("PANIC", `Panic Square-Off executed: closed ${res.closed_count || 0} position(s).`);
      await syncRealTerminalAll(null, true);
    } else {
      showToast(res && res.error ? res.error : "Failed to square off broker positions.", "error");
    }
  } catch (err) {
    showToast("Error executing panic square-off.", "error");
  }
}

async function squareOffRealPosition(symbol, product, quantity) {
  if (!confirm(`Square off position ${symbol} (${quantity} qty)?`)) return;

  try {
    const res = await fetchPaperApi("/api/broker/order/place", {
      method: "POST",
      body: JSON.stringify({
        user: currentUserName,
        symbol: symbol,
        side: "SELL",
        quantity: quantity,
        product: product,
        order_type: "MARKET",
        stop_loss: 1.0
      })
    });
    if (res && (res.ok || res.success)) {
      showToast(`Position squared off: ${symbol}`, "success");
      appendRealTerminalLog("EXIT", `Closed real position: ${symbol} (${quantity} qty, ${product})`);
      await syncRealTerminalAll(null, true);
    } else {
      showToast(res && res.error ? res.error : "Failed to close position.", "error");
    }
  } catch (e) {
    showToast("Error squaring off position.", "error");
  }
}

// -------------------------------------------------------------------------
// INITIALIZATION
// -------------------------------------------------------------------------
window.addEventListener("DOMContentLoaded", async () => {
  // Mode setup: check if user last selected real live broker or paper mode
  const savedTradingMode = localStorage.getItem("fingroww_trading_mode");
  if (savedTradingMode === "real") {
    switchTradingMode("real");
  } else {
    switchTradingMode("paper");
    refreshBrokerStatus();
  }

  // Initialize active Trading Mode & Paper Workspace Section Tabs
  if (typeof switchTradingMode === "function") {
    switchTradingMode(currentTradingMode);
  }
  if (typeof switchPaperWorkspaceTab === "function") {
    switchPaperWorkspaceTab(currentPaperWsTab, null, false);
  }

  // Click listeners for dual-mode navigation tabs
  const tabPaperBtn = document.getElementById("tabModePaper");
  const tabRealBtn = document.getElementById("tabModeReal");
  if (tabPaperBtn) {
    tabPaperBtn.addEventListener("click", function(e) {
      e.preventDefault();
      switchTradingMode("paper");
    });
  }
  if (tabRealBtn) {
    tabRealBtn.addEventListener("click", function(e) {
      e.preventDefault();
      switchTradingMode("real");
    });
  }
  // 0. Instant Optimistic Render from LocalStorage Cache (0ms instant page display!)
  try {
    const cachedStr = localStorage.getItem("fingroww_cached_state_" + currentUserName);
    if (cachedStr) {
      const cached = JSON.parse(cachedStr);
      if (cached && typeof cached === "object") {
        updateUiWithState(cached);
        syncConfigFormWithState(cached);
      }
    }
  } catch (e) {}

  // 1. Fetch active session state first (gives user their immediate live data without blocking)
  const stateUrl = `/api/paper/session/state?user=${encodeURIComponent(currentUserName)}`;
  fetchPaperApi(stateUrl).then(stateRes => {
    if (stateRes) {
      updateUiWithState(stateRes);
      syncConfigFormWithState(stateRes);
    }
  });

  // 2. Sync authenticated user role live, fetch market status and profiles concurrently
  if (localStorage.getItem("fg_access_token")) {
    fetchPaperApi("/api/v2/users/me").then(meRes => {
      if (meRes && meRes.user) {
        localStorage.setItem("fg_auth_user", JSON.stringify(meRes.user));
        __fgLoggedInUser = meRes.user;
        applyRoleSwitchLockUI();
        if (typeof window.syncFinGrowwAuthHeader === "function") window.syncFinGrowwAuthHeader();
        if (cachedLeaderboardList && cachedLeaderboardList.length > 0) {
          renderLeaderboardCurrentPage();
        }
      }
    }).catch(() => {});
  }
  fetchMarketStatus();
  loadProfilesList();

  // 3. Staggered analytics, leaderboard, and setups (avoids cloud server thread contention)
  setTimeout(fetchAndRenderAnalytics, 1500);
  setTimeout(refreshLeaderboard, 2500);
  setTimeout(() => scanConfirmedSetups(null, false), 4000);

  // Smart Background Throttling: Pause polling when browser tab is hidden to save CPU & network
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      pollSessionTick();
      fetchMarketStatus();
    }
  });

  // Periodic polling loops (properly spaced & lightweight)
  setInterval(() => {
    if (document.hidden) return;
    pollSessionTick();
    if (currentTradingMode === "real" && activeBrokerData && activeBrokerData.connected) {
      syncRealTerminalAll(null, true);
    }
  }, 10000);

  setInterval(() => {
    if (document.hidden) return;
    fetchMarketStatus();
  }, 45000);

  setInterval(() => {
    if (document.hidden) return;
    fetchAndRenderAnalytics(false);
  }, 45000);

  setInterval(() => {
    if (document.hidden) return;
    refreshLeaderboard();
  }, 60000);

  setInterval(() => {
    if (document.hidden) return;
    loadProfilesList();
  }, 90000);

  setInterval(() => {
    if (document.hidden) return;
    scanConfirmedSetups(null, false);
  }, 45000);

  setInterval(updateLiveCountdowns, 1000);
});

