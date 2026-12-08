import type { FastifyReply, FastifyRequest } from "fastify";
import { SessionModel, UserModel } from "../db/models/index.js";
import { verifyJwtToken } from "../modules/auth/security.js";

export interface AuthenticatedUser {
  user_id: string;
  email: string;
  username: string;
  full_name: string;
  trading_profile_name: string;
  role: string;
  subscription_plan: string;
  session_id: string;
}

declare module "fastify" {
  interface FastifyRequest {
    authUser?: AuthenticatedUser;
  }
}

export async function authenticateRequest(
  request: FastifyRequest,
  reply: FastifyReply
): Promise<AuthenticatedUser | null> {
  const authHeader = request.headers.authorization || "";
  const queryToken = (request.query as Record<string, string | undefined>)?.token;
  const token = authHeader.startsWith("Bearer ")
    ? authHeader.slice(7).trim()
    : queryToken?.trim() || "";

  if (!token) {
    reply.code(401).send({ ok: false, error: "Authentication required. Please log in." });
    return null;
  }

  const decoded = verifyJwtToken(token);
  if (!decoded || decoded.type !== "access") {
    reply.code(401).send({ ok: false, error: "Invalid or expired access token." });
    return null;
  }

  const session = await SessionModel.findOne({ session_id: decoded.sid, is_revoked: false }).lean();
  if (!session) {
    reply.code(401).send({ ok: false, error: "Session revoked or expired." });
    return null;
  }

  const user = await UserModel.findOne(
    { user_id: decoded.sub },
    { _id: 0, password_hash: 0 }
  ).lean<Record<string, any>>();
  if (!user || ["suspended", "banned", "deleted"].includes(String(user.account_status || ""))) {
    reply.code(401).send({ ok: false, error: "Account unavailable or suspended." });
    return null;
  }

  const authUser: AuthenticatedUser = {
    user_id: String(user.user_id),
    email: String(user.email),
    username: String(user.username),
    full_name: String(user.full_name || user.username),
    trading_profile_name: String(user.trading_profile_name || user.full_name || user.username),
    role: String(user.role || "trader"),
    subscription_plan: String(user.subscription_plan || "free"),
    session_id: decoded.sid,
  };
  request.authUser = authUser;
  return authUser;
}

export function requireRoles(...allowed: string[]) {
  const set = new Set(allowed.map((r) => r.toLowerCase()));
  return async (request: FastifyRequest, reply: FastifyReply) => {
    const user = request.authUser ?? (await authenticateRequest(request, reply));
    if (!user) return;
    if (!set.has(user.role.toLowerCase())) {
      return reply.code(403).send({
        ok: false,
        error: `Forbidden: requires role [${allowed.join(", ")}]`,
      });
    }
  };
}
