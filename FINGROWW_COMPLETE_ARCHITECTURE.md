# FinGroww Trading Intelligence — Complete End-to-End Project Documentation

---

## 1. High-Level System Architecture

FinGroww is a full-stack Indian equity, futures, and options trading intelligence, AI paper trading, multi-agent swarm, and broker execution platform built with a hybrid **Frontend (Static/Vercel) + Backend (Flask + FastAPI Hybrid Bridge on Render) + MongoDB Atlas** architecture.

```text
+-----------------------------------------------------------------------+
|                       FRONTEND (https://fingroww.tech)                |
|  17 HTML Pages + theme.js + theme.css + js/components/* + sw.js (PWA) |
+-----------------------------------+-----------------------------------+
                                    | HTTPS (JWT Bearer + SSE)
                                    v
+-----------------------------------------------------------------------+
|                    BACKEND API (https://api.fingroww.tech)            |
|  Gunicorn (1 worker, 12 gthreads) -> fingroww_market_server.py        |
|  - Zero-Bypass Global Auth Guard (@app.before_request)                |
|  - Gzip Compression + Static Cache-Control (@app.after_request)       |
|  - 10 Flask Blueprints (routes/*.py) + FastAPI v2 Bridge (backend/)   |
|  - Background Autonomous Paper & Radar Worker (15s cycle)             |
+-------------------+-------------------------------+-------------------+
                    |                               |
                    v                               v
+-----------------------------------+   +-------------------------------+
|        DATABASE LAYER             |   |     EXTERNAL INTEGRATIONS     |
|  - MongoDB Atlas (fingroww_db)    |   |  - NSE / Yahoo Market Feeds   |
|    27+ Collections + Indexes      |   |  - Zerodha, Angel, Upstox,    |
|  - Resilient Local JSON / SQLite  |   |    Dhan + 14 Indian Brokers   |
|    Fallback (offline-safe)        |   |  - Telegram Bot Alerts & SMTP |
+-----------------------------------+   +-------------------------------+
```

### Core Entry Points & Config Files
- **[fingroww_market_server.py](file:///d:/Akshay%20Project/fingroww/fingroww_market_server.py)**: Main Flask server, quote/chart resolvers, NSE session, MongoDB connection, background worker (`paper_background_worker`), Global Auth Guard, and Gzip/CORS middleware.
- **[backend/app.py](file:///d:/Akshay%20Project/fingroww/backend/app.py)** & **[backend/wsgi_bridge.py](file:///d:/Akshay%20Project/fingroww/backend/wsgi_bridge.py)**: FastAPI v2 app & OpenAPI schema bridge.
- **[gunicorn.conf.py](file:///d:/Akshay%20Project/fingroww/gunicorn.conf.py)**: `workers = 1`, `worker_class = "gthread"`, `threads = 12`, `timeout = 120`, port `10000` (single-worker threaded model keeps in-memory `paper_manager`, `_ticker_cache`, and SSE `session_stream_hub` consistent).
- **[Procfile](file:///d:/Akshay%20Project/fingroww/Procfile)**: `web: gunicorn -b 0.0.0.0:${PORT:-10000} -c gunicorn.conf.py fingroww_market_server:app`.
- **[vercel.json](file:///d:/Akshay%20Project/fingroww/vercel.json)**: Static hosting with `cleanUrls: true`, `/api/*` rewrite to `https://api.fingroww.tech/api/*`, and friendly aliases (`/terminal`, `/arena`, `/paper-trading`, `/ai-paper`).
- **[sw.js](file:///d:/Akshay%20Project/fingroww/sw.js)**: PWA Service Worker (`fingroww-v2.33`) with network-first for HTML/CSS/JS, network-only for `/api/*` and `/stream`, and stale-while-revalidate for static images/fonts.

---

## 2. All 17 Frontend Pages & Core Scripts

| Page | Purpose & Key Features |
|---|---|
| **[index.html](file:///d:/Akshay%20Project/fingroww/index.html)** | Landing & live intelligence overview: global ticker ribbon, live index cards (`NIFTY 50`, `BANK NIFTY`, `SENSEX`, `FINNIFTY`, `MIDCPNIFTY`), institutional outlook, AI stock scanner & Buy/Sell/Hold research preview, hero CTA. |
| **[auth.html](file:///d:/Akshay%20Project/fingroww/auth.html)** | Sign In, Create Account, Email OTP Verification, Forgot/Reset Password, Google OAuth support, and profile view. Pre-warms `/api/health` on load to minimize cold-start delay. Role-based redirect (`admin.html` for admins, `ai-auto-paper-trading.html` for traders). |
| **[ai-auto-paper-trading.html](file:///d:/Akshay%20Project/fingroww/ai-auto-paper-trading.html)** | Main AI Auto Paper Trading & Real Broker Execution terminal: virtual capital (`₹1,00,000` default), **Confirmed 15-Minute Setups** radar (ranked high-to-low), live open positions, dynamic SL/Target progress, SSE real-time stream (`/api/paper/stream`), 15m candlestick chart modal, holding duration selector, manual order ticket, real broker mode toggle. |
| **[fingroww_trading_intelligence_NSE.html](file:///d:/Akshay%20Project/fingroww/fingroww_trading_intelligence_NSE.html)** | Live NSE Trading Arena: real-time multi-timeframe chart, 15m Fibonacci Golden Zone & EMA/VWAP signals, skills suite breakdown, and live market scanner. |
| **[options.html](file:///d:/Akshay%20Project/fingroww/options.html)** | Institutional Option Chain & Greeks: live CE/PE OI, change in OI, PCR, max pain, IV, strike ladder, and option payoff/Greeks inspection. |
| **[today-options.html](file:///d:/Akshay%20Project/fingroww/today-options.html)** | Today's 15m Options Radar: high-momentum CE/PE setups across NIFTY, BANK NIFTY, FINNIFTY, and F&O stocks. |
| **[trades.html](file:///d:/Akshay%20Project/fingroww/trades.html)** | Stock Radar Scanner & Live Trade Book: filterable equity/F&O setups, entry/SL/targets, and trade execution history. |
| **[ai-agents.html](file:///d:/Akshay%20Project/fingroww/ai-agents.html)** | Autonomous Multi-Agent Quant Swarm console: monitor Scout, Quant Brain, Sniper, Position Guardian, and Risk Supervisor agents; inspect signal bus, approve signals, or toggle Kill Switch. |
| **[dashboard.html](file:///d:/Akshay%20Project/fingroww/dashboard.html)** | Trader Workspace Overview: account equity, P&L summary, win rate, active watchlist, saved signals, notifications, and multi-account switcher. |
| **[journal.html](file:///d:/Akshay%20Project/fingroww/journal.html)** | Trading Journal & AI Coach: log trade notes, emotions/mistakes, tags, setup reviews, and AI performance feedback. |
| **[backtest.html](file:///d:/Akshay%20Project/fingroww/backtest.html)** | Strategy Backtest Engine: simulate historical performance across Nifty/Bank Nifty/Stocks with realistic brokerage, STT, GST, and slippage. |
| **[accuracy.html](file:///d:/Akshay%20Project/fingroww/accuracy.html)** | Accuracy & Telemetry: verified historical signal outcomes, win/loss telemetry, and strategy metrics. |
| **[pricing.html](file:///d:/Akshay%20Project/fingroww/pricing.html)** | Subscriptions & Plans: Free AI Paper Trading vs Pro Algo Swarm (`₹1,499/mo`) checkout & plan comparison. |
| **[admin.html](file:///d:/Akshay%20Project/fingroww/admin.html)** | Admin & Super Admin Control Centre: user CRUD, role management, suspension/session revocation, subscription overrides, feature flags, support tickets, audit logs, and platform stats. |
| **[about.html](file:///d:/Akshay%20Project/fingroww/about.html)** | Platform overview, quantitative methodology, and mission. |
| **[contact.html](file:///d:/Akshay%20Project/fingroww/contact.html)** | Support desk & contact inquiry submission. |
| **[disclaimer.html](file:///d:/Akshay%20Project/fingroww/disclaimer.html)** | SEBI/market risk disclosures and terms of use. |

### Shared Frontend Architecture
- **[theme.js](file:///d:/Akshay%20Project/fingroww/theme.js)**:
  - Light/Dark theme persistence (`data-theme`), critical inline CSS fallback (`ensureLoaderCriticalCss`) for `#fgPageLoader` and `.brand-logo-img`, accessibility skip link, mobile drawer toggle, header auth state sync (`syncFinGrowwAuthHeader`), and global ticker hydration (`hydrateGlobalTicker`).
- **[theme.css](file:///d:/Akshay%20Project/fingroww/theme.css)**:
  - Midnight Explorer & Warm Ivory design tokens, responsive breakpoints (`<= 1120px`, `<= 640px`, `<= 480px`, `<= 380px`), light/dark hero underline (`.fg-grad-text`), setup chips, and loader animations.
- **[js/components/api-client.js](file:///d:/Akshay%20Project/fingroww/js/components/api-client.js)**:
  - Unified `FinGrowwAPI` client with automatic `Bearer` token attachment, 5-second GET cache + in-flight request deduplication, `4xx` no-retry guard, and logged-out request skipping.
- **[js/components/auth-client.js](file:///d:/Akshay%20Project/fingroww/js/components/auth-client.js)**:
  - `FinGrowwAuth` session manager (`fg_access_token`, `fg_refresh_token`, `fg_auth_user`), automatic access-token refresh via `/api/v2/auth/refresh` on `401`, and `saveSession`/`clearSession`.
- **Other Components**: `market-overview.js`, `stock-scanner.js`, `algo-swarm.js`, `dashboard.js`, `journal.js`, `admin.js`, `trading-calculators.js`.

---

## 3. Authentication, Security & RBAC Flow

Implemented in [backend/security.py](file:///d:/Akshay%20Project/fingroww/backend/security.py), [backend/services/auth_service.py](file:///d:/Akshay%20Project/fingroww/backend/services/auth_service.py), and [fingroww_market_server.py](file:///d:/Akshay%20Project/fingroww/fingroww_market_server.py):

1. **Password Hashing**: Salted memory-hard `scrypt` (`n=16384, r=8, p=1`, 16-byte random salt). Legacy SHA-256 hashes are automatically upgraded to `scrypt` on successful login.
2. **JWT Tokens**:
   - `HS256` signed with `settings.JWT_SECRET_KEY` (15-min Access Token, 7-day Refresh Token with `jti` stored hashed in `sessions` collection).
   - Refresh endpoint rotates refresh tokens and revokes old sessions; logout/suspension/password-reset immediately revokes active sessions.
3. **Zero-Bypass Global API Auth Guard (`enforce_strict_authentication`)**:
   - Every `/api/*` route not in `PUBLIC_API_PATHS` requires a valid `Authorization: Bearer <token>` (or `?token=` query param for SSE `/api/paper/stream`). Unauthenticated requests receive `401`.
4. **RBAC Roles (`ROLE_PERMISSIONS`)**:
   - `super_admin`, `admin`, `support`, `analyst`, `content_manager`, `trader`.
5. **Default Super Admin Seeding (`backend/database.py`)**:
   - `_seed_defaults()` idempotently ensures `admin@fingroww.tech` (`FinGroww@Admin`, overridable via `DEFAULT_SUPER_ADMIN_EMAIL` / `DEFAULT_SUPER_ADMIN_PASSWORD`) exists with `role: "super_admin"`, `is_email_verified: True`, `subscription_plan: "pro_algo_swarm"`, and a default `paper_accounts` document even after a DB reset or redeploy.

---

## 4. Market Data, Skills & 15m Setup Logic

1. **Market Data Resolvers (`fingroww_market_server.py`, `routes/market_routes.py`, `cache_manager.py`)**:
   - Live quotes & historical OHLCV candles (`5m`, `15m`, `1h`, `1d`) via NSE/Yahoo feeds with in-memory caching.
   - `/api/market/ticker` uses a **15s cache** + `_ticker_refresh_lock` (single-flight guard) + `3.5s` `concurrent.futures.wait` timeout so concurrent users never trigger thread explosions.
   - Option chain & live strike premium resolver (`resolve_option_quote`) fetches real NSE option LTP, PCR, OI, and weekly/monthly expiry labels.
2. **Skills Engine (`fingroww_skills_engine.py`, `routes/skills_routes.py`)**:
   - Computes multi-indicator technical suite (`/api/skills/suite`), institutional flow (`/api/skills/institutional`), Fibonacci Golden Zone, CPR/ORB, and market-bias metrics.
3. **Paper Setup Scanning (`fingroww_paper_engine.py` -> `_eval_single_item` & `scan_and_evaluate_setups`)**:
   - Scans a rotating batch (max 16 items per cycle, 8 worker threads, 4.5s wait timeout) across indices (`NIFTY 50`, `BANK NIFTY`, `FINNIFTY`), anchor large caps, and mid/small caps matching user config (`instruments`, `market_caps`, `trading_style`).
   - Evaluates 9/21/50 EMA crossovers & alignment, Session VWAP, ATR(14), RSI(14), pullback vs breakout detection, Golden Trading Hours, and Benchmark Index Beta Veto (`NIFTY 50` / `BANK NIFTY` direction alignment).
   - Ranks setups high-to-low (`_rank_setup_key`) by exhaustion status, affordability, `confluence_score`, style fit, `timewise_profit_score`, and margin ROI%.

---

## 5. AI Auto Paper Trading Engine (`fingroww_paper_engine.py`)

### Session & Multi-User Isolation
- `MultiUserPaperSessionManager` manages isolated `PaperTradingSession` and `PaperTradingEngine` instances per user (`user_name`), persisted across **MongoDB Atlas (`paper_sessions`, `paper_profiles`, `paper_positions`, `paper_trades`)**, SQLite, and local datastore.

### Autonomous Execution & Lifecycle
1. **Background Supervisor (`paper_background_worker` in `fingroww_market_server.py`)**:
   - Runs every 15s: retries MongoDB if needed, calls `paper_manager.tick_all_running()`, broadcasts state updates via `session_stream_hub` (SSE `/api/paper/stream`), and refreshes background radar scans.
2. **Auto-Entry Conditions (`tick()` + `execute_trade()`)**:
   - Session `status == "RUNNING"`
   - NSE market open (`09:15–15:15 IST`, Mon–Fri)
   - Kill switch (`RiskManagerAgent.get_kill_switch`) inactive
   - `can_open_new_trade()` passes: circuit breaker not triggered, daily drawdown < `max_daily_drawdown_pct` (default 5%), open positions < `max_open_positions`, `available_balance >= ₹3,000`
   - Setup has `status == "VALIDATED"`, not already open, not exhausted, `scanned_at <= 300s` old, and passes option anti-chasing guard.
3. **Realistic Indian Cost Model (`PaperTradeCostModel`)**:
   - Models slippage + Indian brokerage, STT, exchange turnover charges, GST, SEBI fee, and stamp duty on both entry and exit.
4. **Position Exit & Protection (`update_positions`)**:
   - **Target Hit (`TARGET_HIT`)** & **Stop-Loss Hit (`STOP_LOSS_HIT`)**
   - **Dynamic Trailing Stop-Loss**: `TIERED` (moves SL to Breakeven after favorable move, then locks profits) and `DYNAMIC` (`tsl_trail_pct`).
   - **Theta Stall Protection**: auto-exits stagnant option positions held >45 mins with <= 2% favorable progress and <= 0 gross P&L.
   - **Duration Exit (`TIME_EXPIRED`)**: configurable holding duration (1m, 5m, 15m, 30m, 1h, 1d, etc.).
   - **Intraday Auto Square-Off (`INTRADAY_AUTO_SQUAREOFF`)**: squares off MIS/intraday trades at `auto_square_off_time` (`15:15` IST).

---

## 6. AI Multi-Agent Swarm (`agents/`)

Powered by `SwarmOrchestrator` ([agents/swarm_orchestrator.py](file:///d:/Akshay%20Project/fingroww/agents/swarm_orchestrator.py)) and `EventBus` ([agents/event_bus.py](file:///d:/Akshay%20Project/fingroww/agents/event_bus.py)):
- **Agents**: `sentinel_scout.py` (market scanner), `quant_brain.py` (signal scoring), `mtf_quant_engine.py`, `execution_sniper.py` (linked to `paper_manager.get_session`), `position_guardian.py` (position monitoring), `risk_supervisor.py` (portfolio limits & Kill Switch), `analysis_agents.py`, `decision_execution_agents.py`, `market_intelligence_agents.py`, `orchestrator_12.py`.
- Exposes `/api/agents/status`, signal approval, swarm scan trigger, and global/user Kill Switch controls via [routes/agent_routes.py](file:///d:/Akshay%20Project/fingroww/routes/agent_routes.py) & [backend/routers/agents_v2.py](file:///d:/Akshay%20Project/fingroww/backend/routers/agents_v2.py).

---

## 7. Indian Broker Integrations (`brokers/`)

- **[brokers/broker_manager.py](file:///d:/Akshay%20Project/fingroww/brokers/broker_manager.py)**: Per-user mode isolation (`PAPER` vs `REAL`) and unified order routing.
- **Supported Brokers**:
  - [zerodha_kite.py](file:///d:/Akshay%20Project/fingroww/brokers/zerodha_kite.py) (Zerodha Kite Connect)
  - [angel_smartapi.py](file:///d:/Akshay%20Project/fingroww/brokers/angel_smartapi.py) (Angel One SmartAPI)
  - [upstox.py](file:///d:/Akshay%20Project/fingroww/brokers/upstox.py) (Upstox API v2)
  - [dhan_hq.py](file:///d:/Akshay%20Project/fingroww/brokers/dhan_hq.py) (Dhan HQ)
  - [indian_brokers.py](file:///d:/Akshay%20Project/fingroww/brokers/indian_brokers.py) (14 Indian brokers ecosystem metadata & instant search).
- Broker credentials are encrypted at rest using [backend/security.py](file:///d:/Akshay%20Project/fingroww/backend/security.py) and exposed via [routes/broker_routes.py](file:///d:/Akshay%20Project/fingroww/routes/broker_routes.py).

---

## 8. MongoDB Atlas Collections (`fingroww_db`)

Managed by [backend/database.py](file:///d:/Akshay%20Project/fingroww/backend/database.py) (`DatabaseManager`, main-thread `MongoClient` with `certifi-ca` + `tlsAllowInvalidCertificates` fallback, `6000ms` timeout, background index creation, and local-to-Mongo sync) and `fingroww_paper_engine.py`:

| Domain | Collections |
|---|---|
| **Auth, Users & RBAC** | `users`, `sessions`, `login_history`, `roles`, `permissions`, `preferences`, `audit_logs`, `tokens` |
| **Paper Trading** | `paper_accounts`, `paper_sessions`, `paper_profiles`, `paper_positions`, `paper_orders`, `paper_trades` |
| **Signals & Strategies** | `signals`, `signal_outcomes`, `saved_signals`, `strategies`, `strategy_runs`, `trade_outcomes` |
| **Journal & Watchlists** | `trading_journals`, `watchlists` |
| **AI Swarm** | `agent_executions`, `risk_events` |
| **Billing, LMS & Support** | `plans`, `subscriptions`, `payments`, `invoices`, `academy_courses`, `academy_progress`, `notifications`, `support_tickets`, `feature_flags` |

---

## 9. API Route Blueprints (`routes/*.py`)

- **[routes/auth_v2_routes.py](file:///d:/Akshay%20Project/fingroww/routes/auth_v2_routes.py)**: `/api/v2/health`, `/api/v2/auth/{register,login,verify-email,resend-verification,google,refresh,forgot-password,reset-password,logout}`, `/api/v2/users/*`.
- **[routes/paper_routes.py](file:///d:/Akshay%20Project/fingroww/routes/paper_routes.py)**: `/api/paper/{config,start,control,tick,scan,state,positions,trades,analytics,order/execute,stream,leaderboard,backtest}`.
- **[routes/market_routes.py](file:///d:/Akshay%20Project/fingroww/routes/market_routes.py)**: `/api/health`, `/api/market/ticker`, `/api/market-status`, `/api/quote`, `/api/chart`, `/api/live`, `/api/option-chain`, `/api/option-quote`, `/api/symbols`.
- **[routes/skills_routes.py](file:///d:/Akshay%20Project/fingroww/routes/skills_routes.py)**: `/api/skills/suite`, `/api/skills/institutional`.
- **[routes/agent_routes.py](file:///d:/Akshay%20Project/fingroww/routes/agent_routes.py)**: `/api/agents/{status,scan,approve,kill-switch}`.
- **[routes/broker_routes.py](file:///d:/Akshay%20Project/fingroww/routes/broker_routes.py)**: `/api/broker/{status,connect,mode,order,list}`.
- **[routes/dashboard_v2_routes.py](file:///d:/Akshay%20Project/fingroww/routes/dashboard_v2_routes.py)**, **[routes/phase3_v2_routes.py](file:///d:/Akshay%20Project/fingroww/routes/phase3_v2_routes.py)**, **[routes/admin_v2_routes.py](file:///d:/Akshay%20Project/fingroww/routes/admin_v2_routes.py)**, **[routes/phase5_v2_routes.py](file:///d:/Akshay%20Project/fingroww/routes/phase5_v2_routes.py)**: Dashboard overview, watchlists, notifications, multi-paper accounts, trading journal, admin CRUD, billing/checkout, and Academy LMS.

---

## 10. Environment Variables, Deployment & Testing

### Required Environment Variables (`.env` / Render)
- `MONGO_URL` or `MONGODB_URI` — MongoDB Atlas connection string (`mongodb+srv://...`, no spaces)
- `MONGODB_DB_NAME` — `fingroww_db`
- `JWT_SECRET_KEY` — 32+ char secret key for JWT signing
- `DEFAULT_SUPER_ADMIN_EMAIL` / `DEFAULT_SUPER_ADMIN_PASSWORD` — optional override (defaults: `admin@fingroww.tech` / `FinGroww@Admin`)
- Optional: `GOOGLE_CLIENT_ID`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `FRONTEND_URL`

### Verification & Test Suites
Run locally with:
```powershell
python -m unittest test_phase1_auth_and_security.py test_phase2_dashboard.py test_phase3_accounts_and_journal.py test_phase4_admin_and_rbac.py test_phase5_billing_and_academy.py test_full_platform_e2e_auth_flow.py -v
```
All 35 tests across Phases 1–5 + Full E2E Auth Flow pass cleanly.
