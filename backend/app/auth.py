"""会话、RBAC 依赖、登录限流（`05-FR4` `FR-AUTH-002`、SPEC-01 §6）。"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Request, Response
from psycopg.types.json import Jsonb

from . import db, enums
from .config import settings
from .errors import ApiError

log = logging.getLogger("app.auth")

COOKIE_NAME = "sid"
BCRYPT_ROUNDS = 12
ROTATE_AFTER = timedelta(hours=24)
LOGIN_FAIL_LIMIT = 5
LOGIN_LOCK_MINUTES = 15
_DUMMY_HASH: bytes | None = None


def now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


def _dummy_verify(password: str) -> None:
    """用户不存在时也走一次 bcrypt，避免用响应时间枚举用户名。"""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt(rounds=BCRYPT_ROUNDS))
    bcrypt.checkpw(password.encode("utf-8"), _DUMMY_HASH)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


# --------------------------------------------------------------------------- 审计


def audit(
    cur,
    user_id: str | None,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    ip: str | None = None,
    detail: dict | None = None,
) -> None:
    """写审计。detail 只允许放非敏感字段（禁止密码、token、哈希）。"""
    cur.execute(
        """INSERT INTO audit_log (user_id, action, target_type, target_id, ip, detail)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (user_id, action, target_type, target_id, ip, Jsonb(detail) if detail is not None else None),
    )


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# --------------------------------------------------------------------- 登录限流


def login_locked(cur, username: str) -> bool:
    cur.execute(
        "SELECT counter, reset_at FROM rate_counter WHERE scope = %s AND window_key = 'fails'",
        (f"login:{username}",),
    )
    row = cur.fetchone()
    if not row:
        return False
    return row["counter"] >= LOGIN_FAIL_LIMIT and row["reset_at"] is not None and row["reset_at"] > now()


def register_login_failure(cur, username: str) -> None:
    cur.execute(
        """INSERT INTO rate_counter (scope, window_key, counter, reset_at)
           VALUES (%s, 'fails', 1, now() + make_interval(mins => %s))
           ON CONFLICT (scope, window_key) DO UPDATE SET
             counter = CASE WHEN rate_counter.reset_at IS NULL OR rate_counter.reset_at <= now()
                            THEN 1 ELSE rate_counter.counter + 1 END,
             reset_at = CASE WHEN rate_counter.reset_at IS NULL OR rate_counter.reset_at <= now()
                             THEN now() + make_interval(mins => %s) ELSE rate_counter.reset_at END""",
        (f"login:{username}", LOGIN_LOCK_MINUTES, LOGIN_LOCK_MINUTES),
    )


def clear_login_failures(cur, username: str) -> None:
    cur.execute(
        "DELETE FROM rate_counter WHERE scope = %s AND window_key = 'fails'",
        (f"login:{username}",),
    )


# ------------------------------------------------------------------ 会话读写


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=settings.app_session_ttl_days * 86400,
        httponly=True,
        samesite="lax",
        path="/",
        secure=False,  # 本机 HTTP，不设 Secure（SPEC-01 §6.1）
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path="/")


def _insert_session(cur, user_id: str) -> tuple[str, str]:
    """先保证同用户有效会话 ≤ 上限（踢最早），再插入新会话。返回 (token, session_id)。"""
    # 行锁串行化同用户的并发登录，否则两个并发登录各自数到 5 条就都放行
    cur.execute("SELECT 1 FROM app_user WHERE id = %s FOR UPDATE", (user_id,))
    cur.execute(
        """SELECT id FROM user_session
           WHERE user_id = %s AND revoked = false AND expires_at > now()
           ORDER BY created_at ASC""",
        (user_id,),
    )
    active = cur.fetchall()
    limit = settings.app_session_max_per_user
    overflow = len(active) - limit + 1
    if overflow > 0:
        for row in active[:overflow]:
            cur.execute(
                "UPDATE user_session SET revoked = true, revoke_reason = 'max_sessions' WHERE id = %s",
                (row["id"],),
            )
    token = new_token()
    cur.execute(
        """INSERT INTO user_session (user_id, token_hash, expires_at)
           VALUES (%s, %s, now() + make_interval(days => %s)) RETURNING id""",
        (user_id, token_hash(token), settings.app_session_ttl_days),
    )
    return token, str(cur.fetchone()["id"])


def login_session(user_id: str, ip: str | None = None, username: str | None = None) -> str:
    """建会话 + 更新 last_login_at + 写 login 审计，同一事务内完成。"""
    with db.tx() as cur:
        token, _ = _insert_session(cur, user_id)
        cur.execute("UPDATE app_user SET last_login_at = now() WHERE id = %s", (user_id,))
        audit(
            cur,
            user_id,
            enums.AUDIT_LOGIN,
            target_type="app_user",
            target_id=str(user_id),
            ip=ip,
            detail={"username": username} if username else None,
        )
    return token


def revoke_session(token: str, reason: str) -> bool:
    if not token:
        return False
    with db.tx() as cur:
        cur.execute(
            "UPDATE user_session SET revoked = true, revoke_reason = %s WHERE token_hash = %s AND revoked = false",
            (reason, token_hash(token)),
        )
        return cur.rowcount > 0


def _user_public(row: dict) -> dict:
    return {
        "id": str(row.get("user_id") or row["id"]),
        "username": row["username"],
        "role": row["role"],
        "createdAt": _iso(row["user_created_at"]),
        "lastLoginAt": _iso(row["last_login_at"]),
    }


def permissions_for(role: str) -> dict:
    return {"menus": list(enums.MENUS_BY_ROLE.get(role, []))}


def _iso(value) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


# ------------------------------------------------------------------- 鉴权依赖


def _load_session(token: str) -> dict | None:
    row = db.fetch_one(
        """SELECT s.id AS session_id, s.user_id, s.created_at AS session_created_at,
                  s.expires_at, s.revoked, s.revoke_reason,
                  u.username, u.role, u.status,
                  u.created_at AS user_created_at, u.last_login_at
           FROM user_session s JOIN app_user u ON u.id = s.user_id
           WHERE s.token_hash = %s""",
        (token_hash(token),),
    )
    return row


def require_user(request: Request, response: Response) -> dict:
    """Cookie 有效 + 未撤销 + 未过期 + 用户 active（SPEC-01 §6.3）。"""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise ApiError("E-AUTH-401")
    row = _load_session(token)
    if not row or row["revoked"] or row["expires_at"] <= now():
        raise ApiError("E-AUTH-401")
    if row["status"] != enums.USER_ACTIVE:
        # 停用账号：会话立即全部失效（FR-AUTH-006）
        with db.tx() as cur:
            cur.execute(
                "UPDATE user_session SET revoked = true, revoke_reason = 'user_disabled' "
                "WHERE user_id = %s AND revoked = false",
                (row["user_id"],),
            )
        raise ApiError("E-AUTH-402")

    rotate = (now() - row["session_created_at"]) > ROTATE_AFTER
    if rotate:
        new = new_token()
        with db.tx() as cur:
            cur.execute(
                """INSERT INTO user_session (user_id, token_hash, expires_at)
                   VALUES (%s, %s, now() + make_interval(days => %s)) RETURNING id""",
                (row["user_id"], token_hash(new), settings.app_session_ttl_days),
            )
            cur.execute(
                "UPDATE user_session SET revoked = true, revoke_reason = 'rotated' WHERE id = %s",
                (row["session_id"],),
            )
        token = new
        set_session_cookie(response, token)
    else:
        # R7：只刷 last_seen_at，不动 expires_at
        db.execute("UPDATE user_session SET last_seen_at = now() WHERE id = %s", (row["session_id"],))

    request.state.user = _user_public(row)
    request.state.session_id = str(row["session_id"])
    request.state.token = token
    return request.state.user


def require_admin(request: Request, response: Response) -> dict:
    user = require_user(request, response)
    if user["role"] != enums.ROLE_ADMIN:
        raise ApiError("E-AUTH-403")
    return user


def current_user(request: Request) -> dict:
    return getattr(request.state, "user", None) or {}


def current_token(request: Request) -> str:
    return getattr(request.state, "token", "") or ""


def change_password(user_id: str, session_id: str, new_password: str) -> str:
    """改密：更新哈希 → 其他会话 password_changed → 当前会话就地换 token（AC4）。"""
    new = new_token()
    with db.tx() as cur:
        cur.execute(
            "UPDATE app_user SET password_hash = %s WHERE id = %s",
            (hash_password(new_password), user_id),
        )
        cur.execute(
            """UPDATE user_session SET revoked = true, revoke_reason = 'password_changed'
               WHERE user_id = %s AND id <> %s AND revoked = false""",
            (user_id, session_id),
        )
        cur.execute(
            """UPDATE user_session SET token_hash = %s, last_seen_at = now(),
                      expires_at = now() + make_interval(days => %s)
               WHERE id = %s""",
            (token_hash(new), settings.app_session_ttl_days, session_id),
        )
    return new


def username_valid(username: str) -> bool:
    if not (4 <= len(username) <= 32):
        return False
    return all(ch.isalnum() or ch == "_" for ch in username) and username.isascii()


def password_valid(password: str) -> tuple[bool, str]:
    if not (8 <= len(password) <= 64):
        return False, "length"
    has_alpha = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_alpha and has_digit):
        return False, "weak"
    return True, ""
