"""
FinGroww Trading Intelligence — Flask Parity Blueprint for v2 Auth & User Management.
Allows existing Flask runtime (python fingroww_market_server.py / Gunicorn) to expose
all /api/v2/auth/* and /api/v2/users/* endpoints using the shared Pydantic + AuthService layer.
"""

from functools import wraps
from flask import Blueprint, jsonify, request
from pydantic import ValidationError

from backend.database import db_manager
from backend.schemas import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    EmailVerifyRequest,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    MfaDisableRequest,
    MfaEnableRequest,
    RefreshTokenRequest,
    ResendVerifyRequest,
    ResetPasswordRequest,
    UserLoginRequest,
    UserProfileUpdateRequest,
    UserRegisterRequest,
)
from backend.security import has_permission
from backend.services import auth_service, mfa_service

auth_v2_bp = Blueprint("auth_v2_api", __name__)


def _client_ip() -> str:
    from backend.net_security import client_ip
    return client_ip(request)


def _validation_error_response(exc: ValidationError):
    errs = exc.errors(include_context=False, include_url=False)
    msg = errs[0].get("msg", "Invalid input") if errs else "Validation error"
    return jsonify({"ok": False, "error": msg, "detail": errs}), 422


def require_jwt_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"ok": False, "error": "Missing or invalid Authorization Bearer token"}), 401
        token = auth_header.split(" ", 1)[1].strip()
        user = auth_service.get_user_from_access_token(token)
        if not user:
            return jsonify({"ok": False, "error": "Invalid, expired, or revoked access token"}), 401
        return fn(user, *args, **kwargs)
    return wrapper


@auth_v2_bp.get("/api/v2/health")
def v2_health_flask():
    db_manager.init()
    from backend.config import settings
    from fingroww_paper_engine import PAPER_DB_STATUS
    # Read the live paper manager so this is true even if it got its handle at construction time.
    import sys
    srv = sys.modules.get("fingroww_market_server") or sys.modules.get("__main__")
    manager = getattr(srv, "paper_manager", None)
    paper_db = getattr(manager, "db", None)
    paper_db_profiles = None
    if paper_db is not None:
        try:
            paper_db_profiles = paper_db["paper_profiles"].estimated_document_count()
        except Exception:
            pass
    return jsonify({
        "ok": True,
        "engine": "Flask-FastAPI Hybrid Bridge",
        "paper_db_profiles": paper_db_profiles,
        "paper_worker_ticks": (getattr(srv, "_sre_metrics", None) or {}).get("bg_worker_ticks"),
        "paper_sessions_loaded": len(getattr(manager, "sessions", {}) or {}),
        "db_mode": db_manager.mode,
        "paper_db_connected": paper_db is not None,
        "paper_db_last_write": PAPER_DB_STATUS["last_write"],
        "paper_db_error": PAPER_DB_STATUS["error"],
        "mongo_configured": bool(settings.MONGODB_URI and "<db_username>" not in settings.MONGODB_URI),
        "mongo_error": getattr(db_manager, "_last_error", None) if db_manager.mode != "mongodb_atlas" else None,
    })


@auth_v2_bp.post("/api/v2/auth/register")
def v2_register():
    try:
        payload = UserRegisterRequest.model_validate(request.get_json(silent=True) or {})
        res = auth_service.register_user(
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
            username=payload.username,
            mobile_number=payload.mobile_number,
            experience_level=payload.experience_level,
            trading_style=payload.trading_style,
            ip_address=_client_ip(),
            user_agent=request.headers.get("User-Agent", "unknown"),
        )
        return jsonify(res), 201
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/verify-email")
def v2_verify_email():
    try:
        payload = EmailVerifyRequest.model_validate(request.get_json(silent=True) or {})
        res = auth_service.verify_email(payload.email, payload.otp_or_token, _client_ip())
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/resend-verification")
def v2_resend_verification():
    try:
        payload = ResendVerifyRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(auth_service.resend_verification(payload.email))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/login")
def v2_login():
    try:
        payload = UserLoginRequest.model_validate(request.get_json(silent=True) or {})
        res = auth_service.login_user(
            email=payload.email,
            password=payload.password,
            ip_address=_client_ip(),
            user_agent=request.headers.get("User-Agent", "unknown"),
            mfa_code=payload.mfa_code,
        )
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message, **exc.extra}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/google")
def v2_google_login():
    try:
        payload = GoogleAuthRequest.model_validate(request.get_json(silent=True) or {})
        res = auth_service.google_auth(
            id_token=payload.id_token,
            ip_address=_client_ip(),
            user_agent=request.headers.get("User-Agent", "unknown"),
            mfa_code=payload.mfa_code,
        )
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message, **exc.extra}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/refresh")
def v2_refresh():
    try:
        payload = RefreshTokenRequest.model_validate(request.get_json(silent=True) or {})
        res = auth_service.refresh_tokens(
            payload.refresh_token,
            ip_address=_client_ip(),
            user_agent=request.headers.get("User-Agent", "unknown"),
        )
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/logout")
@require_jwt_auth
def v2_logout(user):
    res = auth_service.logout_user(user.get("session_id", ""), user["user_id"], _client_ip())
    return jsonify(res)


@auth_v2_bp.post("/api/v2/auth/forgot-password")
def v2_forgot_password():
    try:
        payload = ForgotPasswordRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(auth_service.forgot_password(payload.email, _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/auth/reset-password")
def v2_reset_password():
    try:
        payload = ResetPasswordRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(auth_service.reset_password(payload.token, payload.new_password, _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.delete("/api/v2/auth/account")
@require_jwt_auth
def v2_delete_account(user):
    try:
        payload = DeleteAccountRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            auth_service.delete_account(
                user["user_id"],
                payload.password,
                payload.confirmation_text,
                _client_ip(),
            )
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.put("/api/v2/users/me/password")
@require_jwt_auth
def v2_change_password(user):
    try:
        payload = ChangePasswordRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(auth_service.change_password(user, payload.current_password, payload.new_password, _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.get("/api/v2/users/me/export")
@require_jwt_auth
def v2_export_my_data(user):
    try:
        return jsonify(auth_service.export_my_data(user["user_id"]))
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.get("/api/v2/users/me")
@require_jwt_auth
def v2_get_me(user):
    try:
        from backend.services import grants_service
        grants_service.expire_due()
    except Exception:
        pass
    prefs = auth_service.get_user_preferences(user["user_id"])
    return jsonify({"ok": True, "user": user, "preferences": prefs})


@auth_v2_bp.put("/api/v2/users/me")
@require_jwt_auth
def v2_update_me(user):
    try:
        payload = UserProfileUpdateRequest.model_validate(request.get_json(silent=True) or {})
        updates = payload.model_dump(exclude_none=True)
        res = auth_service.update_user_profile(user["user_id"], updates, _client_ip())
        res["preferences"] = auth_service.get_user_preferences(user["user_id"])
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.get("/api/v2/users/me/mfa")
@require_jwt_auth
def v2_mfa_status(user):
    return jsonify(mfa_service.status(user["user_id"]))


@auth_v2_bp.post("/api/v2/users/me/mfa/setup")
@require_jwt_auth
def v2_mfa_setup(user):
    try:
        return jsonify(mfa_service.begin_setup(user["user_id"], user.get("email") or user["user_id"]))
    except mfa_service.MfaError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/users/me/mfa/enable")
@require_jwt_auth
def v2_mfa_enable(user):
    try:
        payload = MfaEnableRequest.model_validate(request.get_json(silent=True) or {})
        auth_service.check_rate_limit(user["user_id"], "mfa")
        res = mfa_service.enable(user["user_id"], payload.code)
        auth_service.record_audit_log(user["user_id"], user.get("role", "trader"), "MFA_ENABLED", f"users/{user['user_id']}", _client_ip())
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except mfa_service.MfaError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.post("/api/v2/users/me/mfa/disable")
@require_jwt_auth
def v2_mfa_disable(user):
    try:
        payload = MfaDisableRequest.model_validate(request.get_json(silent=True) or {})
        auth_service.check_rate_limit(user["user_id"], "mfa")
        res = mfa_service.disable(user["user_id"], payload.password, payload.code)
        auth_service.record_audit_log(user["user_id"], user.get("role", "trader"), "MFA_DISABLED", f"users/{user['user_id']}", _client_ip())
        return jsonify(res)
    except ValidationError as exc:
        return _validation_error_response(exc)
    except mfa_service.MfaError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.get("/api/v2/users/me/sessions")
@require_jwt_auth
def v2_get_sessions(user):
    sessions = auth_service.list_active_sessions(user["user_id"], user.get("session_id"))
    return jsonify({"ok": True, "count": len(sessions), "sessions": sessions})


@auth_v2_bp.delete("/api/v2/users/me/sessions/<session_id>")
@require_jwt_auth
def v2_revoke_session(user, session_id):
    try:
        return jsonify(auth_service.revoke_session(user["user_id"], session_id, _client_ip()))
    except auth_service.AuthError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@auth_v2_bp.get("/api/v2/users/me/login-history")
@require_jwt_auth
def v2_login_history(user):
    history = auth_service.get_login_history(user["user_id"])
    return jsonify({"ok": True, "count": len(history), "history": history})


@auth_v2_bp.get("/api/v2/users/me/notifications")
@require_jwt_auth
def v2_user_notifications(user):
    """Returns active admin broadcasts, support ticket replies, and broker reconnect status for the user."""
    from backend.database import db_manager
    uid = user["user_id"]
    profile_name = (user.get("trading_profile_name") or user.get("username") or user.get("full_name") or "Akshay").strip()

    broadcasts = []
    try:
        rows = list(db_manager.collection("admin_broadcasts").find({}, {"_id": 0}))
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        for b in rows[:8]:
            broadcasts.append({
                "id": b.get("broadcast_id") or b.get("id"),
                "type": "BROADCAST",
                "title": b.get("title") or "Platform Announcement",
                "message": b.get("message") or "",
                "severity": b.get("severity") or "info",
                "created_at": b.get("created_at") or "",
            })
    except Exception:
        pass

    ticket_updates = []
    try:
        t_rows = list(db_manager.collection("support_tickets").find({"user_id": uid}, {"_id": 0}))
        for t in t_rows:
            replies = t.get("replies") or []
            if replies or t.get("status") in ("investigating", "resolved"):
                last_msg = replies[-1].get("message") if replies else f"Ticket status: {t.get('status')}"
                ticket_updates.append({
                    "id": t.get("ticket_id"),
                    "type": "TICKET_UPDATE",
                    "title": f"Support: {t.get('subject') or 'Ticket Update'}",
                    "message": last_msg,
                    "status": t.get("status"),
                    "created_at": t.get("updated_at") or t.get("created_at") or "",
                })
    except Exception:
        pass

    broker_status = {"trading_mode": "PAPER", "broker_connected": False, "broker_name": None, "reconnect_needed": False}
    try:
        from brokers import broker_manager
        tmode = broker_manager.get_trading_mode(profile_name)
        cli = broker_manager.get_client(profile_name)
        is_conn = bool(cli and cli.is_connected)
        broker_status = {
            "trading_mode": tmode,
            "broker_connected": is_conn,
            "broker_name": getattr(cli, "broker_name", None) if cli else None,
            "reconnect_needed": (tmode == "REAL" and not is_conn),
        }
    except Exception:
        pass

    items = broadcasts + ticket_updates
    return jsonify({
        "ok": True,
        "count": len(items),
        "notifications": items,
        "broker_status": broker_status,
    })
