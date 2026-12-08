import mongoose, { Schema } from "mongoose";

const flexOpts = { strict: false, versionKey: false as const, minimize: false };

const UserSchema = new Schema(
  {
    user_id: { type: String, required: true, unique: true, index: true },
    email: { type: String, required: true, unique: true, index: true },
    username: { type: String, required: true, unique: true, index: true },
    full_name: { type: String, required: true },
    name: { type: String },
    trading_profile_name: { type: String },
    mobile_number: { type: String, default: null },
    profile_image: { type: String, default: null },
    password_hash: { type: String, required: true },
    role: { type: String, default: "trader", index: true },
    account_status: { type: String, default: "active" },
    is_email_verified: { type: Boolean, default: false },
    experience_level: { type: String, default: "beginner" },
    trading_style: { type: String, default: "intraday_momentum" },
    subscription_plan: { type: String, default: "free" },
    registered_at: { type: String },
    created_at: { type: String },
    last_login_at: { type: String },
    updated_at: { type: String },
  },
  { ...flexOpts, collection: "users" }
);

const SessionSchema = new Schema(
  {
    session_id: { type: String, required: true, unique: true, index: true },
    user_id: { type: String, required: true, index: true },
    refresh_token_hash: { type: String, required: true },
    refresh_jti: { type: String, required: true, index: true },
    ip_address: { type: String },
    user_agent: { type: String },
    is_revoked: { type: Boolean, default: false },
    expires_at: { type: Date },
    created_at: { type: String },
    last_used_at: { type: String },
  },
  { ...flexOpts, collection: "sessions" }
);

function makeFlexModel(name: string, collection: string, indexFields: Record<string, 1 | -1>[] = []) {
  const s = new Schema({}, { ...flexOpts, collection });
  for (const idx of indexFields) s.index(idx);
  return mongoose.models[name] || mongoose.model(name, s);
}

export const UserModel = mongoose.models.User || mongoose.model("User", UserSchema);
export const SessionModel = mongoose.models.Session || mongoose.model("Session", SessionSchema);
export const LoginHistoryModel = makeFlexModel("LoginHistory", "login_history", [{ user_id: 1 }]);
export const RoleModel = makeFlexModel("Role", "roles", [{ role: 1 }]);
export const PreferenceModel = makeFlexModel("Preference", "preferences", [{ user_id: 1 }]);
export const WatchlistModel = makeFlexModel("Watchlist", "watchlists", [{ user_id: 1 }]);
export const PlanModel = makeFlexModel("Plan", "plans", [{ plan_code: 1 }]);
export const SubscriptionModel = makeFlexModel("Subscription", "subscriptions", [{ user_id: 1 }]);
export const PaymentModel = makeFlexModel("Payment", "payments", [{ user_id: 1 }]);
export const InvoiceModel = makeFlexModel("Invoice", "invoices", [{ user_id: 1 }]);
export const PaperAccountModel = makeFlexModel("PaperAccount", "paper_accounts", [{ user_id: 1 }]);
export const PaperSessionModel = makeFlexModel("PaperSession", "paper_sessions", [{ user_name: 1 }]);
export const PaperProfileModel = makeFlexModel("PaperProfile", "paper_profiles", [{ user_name: 1 }]);
export const PaperPositionModel = makeFlexModel("PaperPosition", "paper_positions", [{ user_name: 1 }]);
export const PaperTradeModel = makeFlexModel("PaperTrade", "paper_trades", [{ user_name: 1 }]);
export const TradingJournalModel = makeFlexModel("TradingJournal", "trading_journals", [{ user_id: 1 }]);
export const SignalModel = makeFlexModel("Signal", "signals", [{ symbol: 1 }]);
export const SavedSignalModel = makeFlexModel("SavedSignal", "saved_signals", [{ user_id: 1 }]);
export const AcademyCourseModel = makeFlexModel("AcademyCourse", "academy_courses", [{ course_id: 1 }]);
export const AcademyProgressModel = makeFlexModel("AcademyProgress", "academy_progress", [{ user_id: 1 }]);
export const NotificationModel = makeFlexModel("Notification", "notifications", [{ user_id: 1 }]);
export const SupportTicketModel = makeFlexModel("SupportTicket", "support_tickets", [{ user_id: 1 }]);
export const AuditLogModel = makeFlexModel("AuditLog", "audit_logs", [{ actor_id: 1 }]);
export const FeatureFlagModel = makeFlexModel("FeatureFlag", "feature_flags", [{ key: 1 }]);
export const BrokerConfigModel = makeFlexModel("BrokerConfig", "broker_configs", [{ user_name: 1 }]);
