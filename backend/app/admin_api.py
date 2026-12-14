"""管理员接口（独立鉴权，不复用用户接口）。SPEC-01 §7.5、§8.2。"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from . import auth, db, enums, records, stats, storage, tasks
from .config import settings
from .errors import ApiError

log = logging.getLogger("app.admin_api")

admin_router = APIRouter(prefix="/api/admin")
system_router = APIRouter(prefix="/api")

IDEMPOTENCY_WINDOW = "5 minutes"


class CreateUserIn(BaseModel):
    username: str = Field(default="")
    password: str = Field(default="")
    role: str = Field(default="user")


def _page_args(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    return page, page_size


def _cached_response(user_id: str, key: str, endpoint: str) -> dict | None:
    """5 分钟内同 (user_id, key) 返回首次结果（ADR-0004）。"""
    row = db.fetch_one(
        f"""SELECT response FROM idempotency_key
            WHERE user_id = %s AND key = %s AND endpoint = %s
              AND created_at > now() - interval '{IDEMPOTENCY_WINDOW}'""",
        (user_id, key, endpoint),
    )
    return row["response"] if row else None


def _replay_or_conflict(user_id: str, key: str, timeout_ms: int = 2000) -> dict | None:
    """重名但同 key：等最多 timeout_ms 让首个事务落幂等缓存，拿到就重放，拿不到才算 409。"""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        cached = _cached_response(user_id, key, "/api/admin/users")
        if cached is not None:
            return cached
        time.sleep(0.05)
    return None


def _user_row(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "username": row["username"],
        "role": row["role"],
        "status": row["status"],
        "taskCount": int(row["task_count"] or 0),
        "succeededImageCount": int(row["succeeded_image_count"] or 0),
        "lastLoginAt": auth._iso(row["last_login_at"]),
        "createdAt": auth._iso(row["created_at"]),
    }


_LIST_SQL = """
SELECT u.id, u.username, u.role, u.status, u.created_at, u.last_login_at,
       COALESCE(t.task_count, 0) AS task_count,
       COALESCE(i.image_count, 0) AS succeeded_image_count
FROM app_user u
LEFT JOIN (
    SELECT owner_id, count(*) AS task_count FROM gen_task GROUP BY owner_id
) t ON t.owner_id = u.id
LEFT JOIN (
    SELECT gt.owner_id, count(*) AS image_count
    FROM gen_image gi JOIN gen_task gt ON gt.id = gi.task_id
    WHERE gi.status = 'succeeded'
    GROUP BY gt.owner_id
) i ON i.owner_id = u.id
WHERE (%(q)s::text IS NULL OR u.username ILIKE '%%' || %(q)s || '%%')
  AND (%(role)s::text IS NULL OR u.role = %(role)s)
  AND (%(status)s::text IS NULL OR u.status = %(status)s)
ORDER BY u.created_at, u.username
LIMIT %(limit)s OFFSET %(offset)s
"""


@admin_router.get("/users")
def list_users(
    q: str | None = None,
    role: str | None = None,
    status: str | None = None,
    page: int = Query(default=1),
    pageSize: int = Query(default=20),
    admin: dict = Depends(auth.require_admin),
):
    page, page_size = _page_args(page, pageSize)
    params = {
        "q": q or None,
        "role": role if role in enums.USER_ROLES else None,
        "status": status if status in enums.USER_STATUSES else None,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }
    rows = db.fetch_all(_LIST_SQL, params)
    total = db.fetch_value(
        """SELECT count(*) FROM app_user u
           WHERE (%(q)s::text IS NULL OR u.username ILIKE '%%' || %(q)s || '%%')
             AND (%(role)s::text IS NULL OR u.role = %(role)s)
             AND (%(status)s::text IS NULL OR u.status = %(status)s)""",
        params,
    )
    return {
        "items": [_user_row(r) for r in rows],
        "total": int(total or 0),
        "page": page,
        "pageSize": page_size,
    }


@admin_router.get("/users/{user_id}")
def get_user(
    user_id: str,
    request: Request,
    admin: dict = Depends(auth.require_admin),
):
    try:
        uid = uuid.UUID(user_id)
    except (ValueError, TypeError):
        raise ApiError("E-SYS-004") from None

    row = db.fetch_one(
        """SELECT u.id, u.username, u.role, u.status, u.created_at, u.last_login_at,
                  COALESCE(t.task_count, 0) AS task_count,
                  COALESCE(i.image_count, 0) AS succeeded_image_count
           FROM app_user u
           LEFT JOIN (SELECT owner_id, count(*) AS task_count FROM gen_task GROUP BY owner_id) t
                  ON t.owner_id = u.id
           LEFT JOIN (SELECT gt.owner_id, count(*) AS image_count
                      FROM gen_image gi JOIN gen_task gt ON gt.id = gi.task_id
                      WHERE gi.status = 'succeeded' GROUP BY gt.owner_id) i
                  ON i.owner_id = u.id
           WHERE u.id = %s""",
        (uid,),
    )
    if not row:
        raise ApiError("E-SYS-004")

    stats = db.fetch_one(
        """SELECT
             count(*) FILTER (WHERE gi.status = 'succeeded') AS ok,
             count(*) FILTER (WHERE gi.status IN ('failed','persist_failed')) AS bad,
             avg(gi.elapsed_ms) FILTER (WHERE gi.status = 'succeeded') AS avg_ms
           FROM gen_image gi JOIN gen_task gt ON gt.id = gi.task_id
           WHERE gt.owner_id = %s""",
        (uid,),
    ) or {"ok": 0, "bad": 0, "avg_ms": None}

    ok_count = int(stats["ok"] or 0)
    bad_count = int(stats["bad"] or 0)
    denominator = ok_count + bad_count
    success_rate = round(ok_count * 100.0 / denominator, 1) if denominator else None
    avg_seconds = round(float(stats["avg_ms"]) / 1000.0, 1) if stats["avg_ms"] is not None else None

    recent = db.fetch_all(
        """SELECT id, mode, status, total_images, success_count, fail_count, submitted_at
           FROM gen_task WHERE owner_id = %s
           ORDER BY submitted_at DESC LIMIT 20""",
        (uid,),
    )

    with db.tx() as cur:
        auth.audit(
            cur,
            admin["id"],
            enums.AUDIT_ADMIN_VIEW_USER_IMAGES,
            target_type="app_user",
            target_id=str(uid),
            ip=auth.client_ip(request),
        )

    body = _user_row(row)
    body.update(
        {
            "successRate": success_rate,
            "avgSeconds": avg_seconds,
            "recentTasks": [
                {
                    "id": str(t["id"]),
                    "mode": t["mode"],
                    "status": t["status"],
                    "totalImages": t["total_images"],
                    "successCount": t["success_count"],
                    "failCount": t["fail_count"],
                    "submittedAt": auth._iso(t["submitted_at"]),
                }
                for t in recent
            ],
        }
    )
    return body


@admin_router.post("/users", status_code=201)
def create_user(
    payload: CreateUserIn,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    admin: dict = Depends(auth.require_admin),
):
    if not idempotency_key:
        raise ApiError("E-API-001")  # R6：强制

    cached = _cached_response(admin["id"], idempotency_key, "/api/admin/users")
    if cached is not None:
        return JSONResponse(cached, status_code=201)

    username = payload.username.strip()
    if not auth.username_valid(username):
        raise ApiError("E-API-002", {"field": "username", "reason": "format"})
    if not auth.password_valid(payload.password)[0]:
        raise ApiError("E-API-002", {"field": "password", "reason": "weak"})
    if payload.role not in enums.USER_ROLES:
        raise ApiError("E-API-002", {"field": "role", "reason": "invalid"})

    try:
        with db.tx() as cur:
            cur.execute(
                """INSERT INTO app_user (username, password_hash, role)
                   VALUES (%s, %s, %s)
                   RETURNING id, username, role, status, created_at, last_login_at""",
                (username, auth.hash_password(payload.password), payload.role),
            )
            created = cur.fetchone()
    except UniqueViolation as exc:
        # 并发的同 Idempotency-Key 请求：首个仍在提交中 → 等它落库后按幂等缓存返回首次结果
        if exc.diag.constraint_name == "app_user_username_key":
            replayed = _replay_or_conflict(admin["id"], idempotency_key)
            if replayed is not None:
                return JSONResponse(replayed, status_code=201)
        raise ApiError("E-AUTH-407", {"field": "username"}) from None

    body = {
        "user": {
            "id": str(created["id"]),
            "username": created["username"],
            "role": created["role"],
            "status": created["status"],
            "createdAt": auth._iso(created["created_at"]),
            "lastLoginAt": auth._iso(created["last_login_at"]),
        }
    }
    with db.tx() as cur:
        cur.execute(
            """INSERT INTO idempotency_key (user_id, key, endpoint, response)
               VALUES (%s, %s, '/api/admin/users', %s)
               ON CONFLICT (user_id, key) DO UPDATE
                 SET response = EXCLUDED.response, created_at = now()""",
            (admin["id"], idempotency_key, Jsonb(body)),
        )
        auth.audit(
            cur,
            admin["id"],
            enums.AUDIT_ADMIN_CREATE_USER,
            target_type="app_user",
            target_id=str(created["id"]),
            ip=auth.client_ip(request),
            detail={"username": username, "role": payload.role},
        )
    return JSONResponse(body, status_code=201)


@admin_router.get("/records")
def admin_list_records(
    q: str | None = None,
    ownerId: str | None = None,
    status: str | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    page: int = 1,
    pageSize: int = 20,
    admin: dict = Depends(auth.require_admin),
):
    """`SPEC-02` §7.2：全量记录，额外 `ownerId`/`ownerUsername` 字段与用户名模糊搜索。"""
    return records.list_records(
        owner_id=ownerId,
        status=status,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=pageSize,
        with_owner=True,
        q=q,
    )


@admin_router.get("/records/{task_id}")
def admin_record_detail(task_id: str, request: Request, admin: dict = Depends(auth.require_admin)):
    """`SPEC-02` §7.3：结构同用户详情，`isOwner=false`、`canRetry=false`，写审计。"""
    try:
        uuid.UUID(task_id)
    except (ValueError, TypeError):
        raise ApiError("E-AUTH-403") from None
    return tasks.get_detail(task_id, admin, ip=auth.client_ip(request))


@admin_router.get("/stats")
def admin_stats(
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    granularity: str = "day",
    ownerId: str | None = None,
    admin: dict = Depends(auth.require_admin),
):
    """与 `/api/stats/me` 共用 `stats.aggregate()`（`C-STAT-01`，`AC-STAT-03`）。"""
    return stats.aggregate(ownerId, date_from, date_to, granularity)


@system_router.get("/system/info")
def system_info(request: Request, response: Response, admin: dict = Depends(auth.require_admin)):
    db_ok = db.ping()
    storage_ok = storage.probe()
    with db.tx() as cur:
        auth.audit(
            cur,
            admin["id"],
            enums.AUDIT_SETTING_VIEW,
            target_type="system",
            ip=auth.client_ip(request),
        )
    return {
        "version": settings.version,
        "textModel": settings.ark_text_model,
        "imageModel": settings.ark_image_model,
        "defaultSizeTier": enums.DEFAULT_SIZE_TIER,
        "defaultAspect": enums.DEFAULT_ASPECT,
        "taskConcurrency": settings.gen_task_concurrency,
        "globalConcurrency": settings.gen_global_concurrency,
        "bucket": settings.minio_bucket,
        "db": "ok" if db_ok else "down",
        "storage": "ok" if storage_ok else "down",
        "arkKeyConfigured": bool(settings.ark_api_key),  # 只暴露布尔，不暴露任何字符
    }
