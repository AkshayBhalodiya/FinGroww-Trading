import crypto from "node:crypto";
import { ROLE_PERMISSIONS } from "@fingroww/shared";
import { env } from "../config/env.js";
import { hashPassword, verifyPassword } from "../modules/auth/security.js";
import {
  AcademyCourseModel,
  FeatureFlagModel,
  PaperAccountModel,
  PlanModel,
  RoleModel,
  UserModel,
} from "./models/index.js";

export async function seedDefaults(): Promise<void> {
  const nowIso = new Date().toISOString();

  if ((await PlanModel.countDocuments({})) === 0) {
    await PlanModel.insertMany([
      {
        plan_code: "free",
        name: "Free AI Paper Trading",
        price_inr: 0,
        billing_cycle: "forever",
        features: [
          "₹1,00,000 Free Virtual Capital",
          "Real-time NSE Quotes & Charts",
          "Dynamic Trailing Stop-Loss",
          "5% Daily Drawdown Circuit Breaker",
          "1-Click Paper Trade Simulator",
        ],
        max_paper_accounts: 1,
        created_at: nowIso,
      },
      {
        plan_code: "pro_algo_swarm",
        name: "Pro Algo Swarm",
        price_inr: 1499,
        billing_cycle: "monthly",
        features: [
          "Everything in Free Plan",
          "4-Agent Autonomous Algo Trading Swarm",
          "Zerodha, Angel One, Upstox & Dhan Live Webhooks",
          "Multiple Virtual Paper Accounts",
          "AI Trading Coach & Journal Analytics",
        ],
        max_paper_accounts: 10,
        created_at: nowIso,
      },
    ]);
  }

  if ((await RoleModel.countDocuments({})) === 0) {
    for (const [role, permissions] of Object.entries(ROLE_PERMISSIONS)) {
      await RoleModel.create({ role, permissions, updated_at: nowIso });
    }
  }

  const defaultFlags = [
    { key: "enable_google_oauth", enabled: true, description: "Allow Sign in with Google" },
    { key: "enable_email_verification", enabled: true, description: "Require email OTP verification" },
    { key: "enable_multi_paper_accounts", enabled: true, description: "Allow multiple paper accounts per user" },
    { key: "enable_live_broker_execution", enabled: true, description: "Allow live broker webhooks for Pro users" },
    { key: "enable_academy_lms", enabled: true, description: "Enable Academy LMS tracking" },
  ];
  for (const f of defaultFlags) {
    await FeatureFlagModel.updateOne(
      { key: f.key },
      { $setOnInsert: { ...f, updated_at: nowIso } },
      { upsert: true }
    );
  }

  if ((await AcademyCourseModel.countDocuments({})) === 0) {
    await AcademyCourseModel.insertMany([
      {
        course_id: "COURSE-01",
        stage: 1,
        title: "Market Foundations & Capital Preservation",
        description: "Master NSE market hours, lot sizing, slippage, and the 5% daily drawdown circuit breaker.",
        level: "Beginner",
        created_at: nowIso,
      },
      {
        course_id: "COURSE-02",
        stage: 2,
        title: "15m Fibonacci Golden Zone & Price Action",
        description: "High-probability pullback setups combining VWAP, 9/21 EMA, and multi-timeframe confirmation.",
        level: "Intermediate",
        created_at: nowIso,
      },
      {
        course_id: "COURSE-03",
        stage: 3,
        title: "NSE Option Chain, PCR & Volatility Mastery",
        description: "Decode Open Interest, PCR shifts, Theta decay, and strike selection.",
        level: "Intermediate",
        created_at: nowIso,
      },
      {
        course_id: "COURSE-04",
        stage: 4,
        title: "Multi-Agent Algo Swarm & Backtest Validation",
        description: "Operate autonomous trading pipelines and live broker execution safely.",
        level: "Pro Algo",
        created_at: nowIso,
      },
    ]);
  }

  // Idempotent Default Super Admin
  const adminEmail = env.DEFAULT_SUPER_ADMIN_EMAIL;
  const adminPass = env.DEFAULT_SUPER_ADMIN_PASSWORD;
  const existing = await UserModel.findOne({ email: adminEmail });
  if (!existing) {
    const uid =
      "USR-" +
      crypto.createHash("sha1").update(`fingroww-user:${adminEmail}`).digest("hex").slice(0, 12).toUpperCase();
    await UserModel.create({
      user_id: uid,
      email: adminEmail,
      username: "superadmin",
      full_name: "FinGroww Super Admin",
      name: "FinGroww Super Admin",
      trading_profile_name: "FinGroww Super Admin",
      password_hash: hashPassword(adminPass),
      role: "super_admin",
      experience_level: "pro_algo",
      trading_style: "intraday_momentum",
      subscription_plan: "pro_algo_swarm",
      account_status: "active",
      is_email_verified: true,
      created_at: nowIso,
      updated_at: nowIso,
    });
    const hasAcc = await PaperAccountModel.findOne({ user_id: uid });
    if (!hasAcc) {
      await PaperAccountModel.create({
        account_id: "PA-" + crypto.randomBytes(5).toString("hex").toUpperCase(),
        user_id: uid,
        name: "Super Admin Primary",
        initial_capital: 100000,
        available_balance: 100000,
        allocated_margin: 0,
        realized_pnl: 0,
        is_default: true,
        status: "active",
        created_at: nowIso,
      });
    }
  } else {
    const { valid } = verifyPassword(adminPass, String(existing.password_hash || ""));
    if (existing.role !== "super_admin" || !existing.is_email_verified || !valid) {
      const patch: Record<string, unknown> = {
        role: "super_admin",
        subscription_plan: "pro_algo_swarm",
        account_status: "active",
        is_email_verified: true,
        updated_at: nowIso,
      };
      if (!valid) patch.password_hash = hashPassword(adminPass);
      await UserModel.updateOne({ email: adminEmail }, { $set: patch });
    }
  }
}
