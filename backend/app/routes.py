"""用户接口路由表（薄：参数校验 + 调底层模块）。SPEC-01 §7、§8.1、§9。"""

from __future__ import annotations

import io
import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from botocore.exceptions import ClientError

from . import auth, db, enums, planning, prompts, records, stats, storage, tasks, uploads
from .config import settings
from .errors import ApiError

log = logging.getLogger("app.routes")

router = APIRouter(prefix="/api")


# --------------------------------------------------------------------- 入参模型


class LoginIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(default="")
    password: str = Field(default="")


class PasswordIn(BaseModel):
    oldPassword: str = Field(default="")
    newPassword: str = Field(default="")


class OrderIn(BaseModel):
    # 工作台的图不挂商品档案，profileId 允许 null（与 GET /api/uploads 的 IS NOT DISTINCT FROM 语义一致）
    profileId: str | None = None
    orderedIds: list[str] = Field(default_factory=list)


class ExtractIn(BaseModel):
    force: bool = False


class TextExtractIn(BaseModel):
    text: str = Field(default="")


class ProfilePatchIn(BaseModel):
    profileId: str | None = None
    category: str | None = None
    subject: str | None = None
    colors: list[str] | None = None
    material: str | None = None
    parts: list[str] | None = None
    sellingPoints: list[str] | None = None
    targetUser: str | None = None


class OptimizeIn(BaseModel):
    text: str = Field(default="")
    usage: str = Field(default="商品主图")
    aspect: str = Field(default=enums.DEFAULT_ASPECT)
    taskId: str | None = None


class PlanIn(BaseModel):
    profileId: str | None = None


class CreateTaskIn(BaseModel):
    mode: str = "set"
    profileId: str | None = None
    referenceImageIds: list[str] = Field(default_factory=list)
    optimizedPromptId: str | None = None
    cards: list[dict] | None = None
    promptText: str | None = None
    sizeTier: str | None = None
    aspect: str | None = None
    outputFormat: str | None = None


class RetryImageIn(BaseModel):
    type: str = Field(default="regenerate")


# ------------------------------------------------------------------------ 工具


def as_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def is_admin(user: dict) -> bool:
    return user.get("role") == enums.ROLE_ADMIN


def iso(value) -> str | None:
    return auth._iso(value)


def user_brief(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "username": row["username"],
        "role": row["role"],
        "createdAt": auth._iso(row["created_at"]),
        "lastLoginAt": auth._iso(row["last_login_at"]),
    }


def upload_public(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "url": f"/api/files/{row['id']}",
        "originalName": row["original_name"],
        "format": row["format"],
        "width": row["width"],
        "height": row["height"],
        "sizeBytes": int(row["size_bytes"]),
        "compressed": row["is_compressed"],
        "isScreenshot": row["is_screenshot"],
        "uiEvidence": list(row["ui_evidence"] or []),
        "position": row["position"],
    }


def _assert_profile(user: dict, profile_id: str) -> uuid.UUID:
    pid = as_uuid(profile_id)
    row = db.fetch_one("SELECT owner_id FROM product_profile WHERE id = %s", (pid,)) if pid else None
    if not row or str(row["owner_id"]) != user["id"]:
        # 越权与不存在同一响应（C-API-07）
        raise ApiError("E-AUTH-403")
    return pid


def _reposition(cur, owner_id: str, profile_id) -> None:
    cur.execute(
        """WITH ranked AS (
               SELECT id, row_number() OVER (ORDER BY position, created_at) AS rn
               FROM upload_image
               WHERE owner_id = %s AND profile_id IS NOT DISTINCT FROM %s::uuid
           )
           UPDATE upload_image u SET position = r.rn
           FROM ranked r WHERE u.id = r.id AND u.position <> r.rn""",
        (owner_id, profile_id),
    )


# ---------------------------------------------------------------------- 认证


@router.post("/auth/login")
def login(payload: LoginIn, request: Request):
    username = payload.username.strip()
    ip = auth.client_ip(request)

    with db.tx() as cur:
        if auth.login_locked(cur, username):
            raise ApiError("E-AUTH-405", {"limit": auth.LOGIN_FAIL_LIMIT})
        cur.execute(
            """SELECT id, username, role, status, password_hash,
                      created_at, last_login_at
               FROM app_user WHERE username = %s""",
            (username,),
        )
        row = cur.fetchone()

    if row is None:
        auth._dummy_verify(payload.password)
        ok = False
    else:
        ok = auth.verify_password(payload.password, row["password_hash"])

    if not ok:
        with db.tx() as cur:
            auth.register_login_failure(cur, username)
            auth.audit(
                cur,
                row["id"] if row else None,
                enums.AUDIT_LOGIN_FAILED,
                target_type="app_user",
                target_id=str(row["id"]) if row else None,
                ip=ip,
                detail={"username": username},
            )
        raise ApiError("E-AUTH-404")

    if row["status"] != enums.USER_ACTIVE:
        with db.tx() as cur:
            auth.audit(
                cur,
                row["id"],
                enums.AUDIT_LOGIN_FAILED,
                target_type="app_user",
                target_id=str(row["id"]),
                ip=ip,
                detail={"reason": "disabled"},
            )
        raise ApiError("E-AUTH-402")

    token = auth.login_session(row["id"], ip=ip, username=row["username"])
    with db.tx() as cur:
        auth.clear_login_failures(cur, username)
    fresh = db.fetch_one("SELECT created_at, last_login_at FROM app_user WHERE id = %s", (row["id"],))

    body = {
        "user": {
            "id": str(row["id"]),
            "username": row["username"],
            "role": row["role"],
            "createdAt": auth._iso(fresh["created_at"]),
            "lastLoginAt": auth._iso(fresh["last_login_at"]),
        },
        "permissions": auth.permissions_for(row["role"]),
    }
    resp = JSONResponse(body, status_code=200)
    auth.set_session_cookie(resp, token)
    return resp


@router.post("/auth/logout", status_code=204)
def logout(request: Request):
    token = request.cookies.get(auth.COOKIE_NAME, "")
    ip = auth.client_ip(request)
    if token:
        row = db.fetch_one(
            "SELECT id, user_id FROM user_session WHERE token_hash = %s AND revoked = false",
            (auth.token_hash(token),),
        )
        if row:
            auth.revoke_session(token, "logout")
            with db.tx() as cur:
                auth.audit(
                    cur,
                    row["user_id"],
                    enums.AUDIT_LOGOUT,
                    target_type="user_session",
                    target_id=str(row["id"]),
                    ip=ip,
                )
    resp = Response(status_code=204)
    auth.clear_session_cookie(resp)
    return resp


@router.get("/auth/me")
def me(user: dict = Depends(auth.require_user)):
    return {"user": user, "permissions": auth.permissions_for(user["role"])}


@router.post("/auth/password", status_code=204)
def change_password(
    payload: PasswordIn,
    request: Request,
    user: dict = Depends(auth.require_user),
):
    row = db.fetch_one("SELECT password_hash FROM app_user WHERE id = %s", (user["id"],))
    if not row or not auth.verify_password(payload.oldPassword, row["password_hash"]):
        raise ApiError("E-AUTH-406", {"field": "oldPassword", "reason": "wrong"})
    ok, reason = auth.password_valid(payload.newPassword)
    if not ok:
        raise ApiError("E-AUTH-406", {"field": "newPassword", "reason": reason})

    token = auth.change_password(user["id"], request.state.session_id, payload.newPassword)
    with db.tx() as cur:
        auth.audit(
            cur,
            user["id"],
            enums.AUDIT_PASSWORD_CHANGE,
            target_type="app_user",
            target_id=user["id"],
            ip=auth.client_ip(request),
        )
    resp = Response(status_code=204)
    auth.set_session_cookie(resp, token)
    return resp


# ---------------------------------------------------------------------- 上传


@router.post("/uploads")
def upload(
    request: Request,
    files: list[UploadFile] = File(default_factory=list),
    profileId: str | None = Form(default=None),
    user: dict = Depends(auth.require_user),
):
    if not files:
        raise ApiError("E-API-002", {"field": "files"})
    if len(files) > settings.upload_max_count:
        raise ApiError("E-API-002", {"field": "files", "reason": "too_many"})
    profile_uuid = _assert_profile(user, profileId) if profileId else None

    counts = db.fetch_one(
        """SELECT count(*) AS n, COALESCE(MAX(position), 0) AS maxpos
           FROM upload_image
           WHERE owner_id = %s AND profile_id IS NOT DISTINCT FROM %s::uuid""",
        (user["id"], profile_uuid),
    )
    existing = int(counts["n"])
    next_pos = int(counts["maxpos"]) + 1
    limit_count = settings.upload_max_count
    limit_bytes = settings.upload_max_mb * 1024 * 1024

    accepted: list[dict] = []
    rejected: list[dict] = []

    for upload_file in files:
        name = upload_file.filename or ""
        data = upload_file.file.read()
        # 超限必须在预处理（解码/压缩）之前拦掉，否则 12MB 图会白跑一次 Pillow（AC7）
        if len(data) > limit_bytes:
            rejected.append({"originalName": name, "code": "E-INFO-002", "textId": "TXT-ERR-INFO-002"})
            continue
        if existing + len(accepted) >= limit_count:
            rejected.append({"originalName": name, "code": "E-INFO-003", "textId": "TXT-ERR-INFO-003"})
            continue

        fmt, width, height, encoded, compressed, decodable = storage.preprocess(data)
        if fmt is None:
            rejected.append({"originalName": name, "code": "E-INFO-001", "textId": "TXT-ERR-INFO-001"})
            continue
        if not decodable:
            # 文件头认得但解不开：HEIF 无插件 / 截断损坏，一律 E-INFO-001（R3 不静默失败）
            rejected.append({"originalName": name, "code": "E-INFO-001", "textId": "TXT-ERR-INFO-001"})
            continue

        image_id = uuid.uuid4()
        ext = enums.FORMAT_EXT.get(fmt, "bin")
        key = f"ref/{user['id']}/{image_id}.{ext}"
        try:
            storage.put_bytes(key, encoded, storage.mime_of_format(fmt))
        except Exception as exc:  # noqa: BLE001
            log.error("minio put failed: %s", exc)
            raise ApiError("E-SYS-001") from exc

        with db.tx() as cur:
            cur.execute(
                """INSERT INTO upload_image
                     (id, owner_id, profile_id, object_key, original_name, format,
                      width, height, size_bytes, is_compressed, purpose, position)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING *""",
                (
                    image_id,
                    user["id"],
                    profile_uuid,
                    key,
                    name,
                    fmt,
                    width,
                    height,
                    len(encoded),
                    compressed,
                    enums.PURPOSE_WORKBENCH,
                    next_pos,
                ),
            )
            accepted.append(upload_public(cur.fetchone()))
        next_pos += 1

    return {
        "accepted": accepted,
        "rejected": rejected,
        "referenceCount": existing + len(accepted),
    }


@router.get("/uploads")
def list_uploads(profileId: str | None = None, user: dict = Depends(auth.require_user)):
    profile_uuid = _assert_profile(user, profileId) if profileId else None
    rows = db.fetch_all(
        """SELECT * FROM upload_image
           WHERE owner_id = %s AND profile_id IS NOT DISTINCT FROM %s::uuid
           ORDER BY position, created_at""",
        (user["id"], profile_uuid),
    )
    return {"items": [upload_public(r) for r in rows]}


@router.delete("/uploads/{upload_id}", status_code=204)
def delete_upload(upload_id: str, user: dict = Depends(auth.require_user)):
    uid = as_uuid(upload_id)
    row = db.fetch_one("SELECT * FROM upload_image WHERE id = %s", (uid,)) if uid else None
    if not row or (str(row["owner_id"]) != user["id"] and not is_admin(user)):
        raise ApiError("E-AUTH-403")

    with db.tx() as cur:
        cur.execute("DELETE FROM upload_image WHERE id = %s", (uid,))
        _reposition(cur, row["owner_id"], row["profile_id"])
    try:
        storage.delete_object(row["object_key"])
    except Exception as exc:  # noqa: BLE001 - 行已删，对象清理失败只记日志
        log.warning("orphan object %s: %s", row["object_key"], exc)
    return Response(status_code=204)


@router.patch("/uploads/order", status_code=204)
def reorder_uploads(payload: OrderIn, user: dict = Depends(auth.require_user)):
    profile_uuid = _assert_profile(user, payload.profileId) if payload.profileId else None
    ids: list[uuid.UUID] = []
    for raw in payload.orderedIds:
        parsed = as_uuid(raw)
        if parsed is None:
            raise ApiError("E-API-002", {"field": "orderedIds"})
        ids.append(parsed)

    rows = db.fetch_all(
        """SELECT id FROM upload_image
           WHERE owner_id = %s AND profile_id IS NOT DISTINCT FROM %s::uuid""",
        (user["id"], profile_uuid),
    )
    owned = {str(r["id"]) for r in rows}
    # 必须传完整集合：漏传/多传/重复一律 400，避免"部分排序"把 position 排乱
    if set(map(str, ids)) != owned or len(ids) != len(owned):
        raise ApiError("E-API-002", {"field": "orderedIds"})

    with db.tx() as cur:
        for index, image_uuid in enumerate(ids, start=1):
            cur.execute(
                """UPDATE upload_image SET position = %s
                   WHERE id = %s AND owner_id = %s AND profile_id IS NOT DISTINCT FROM %s::uuid""",
                (index, image_uuid, user["id"], profile_uuid),
            )
    return Response(status_code=204)


# ------------------------------------------------------------------ 图片读取


@router.get("/files/{file_id}")
def get_file(file_id: str, user: dict = Depends(auth.require_user)):
    fid = as_uuid(file_id)
    if fid is None:
        raise ApiError("E-AUTH-403")

    # R5：① 先查 upload_image
    row = db.fetch_one("SELECT owner_id, object_key, format FROM upload_image WHERE id = %s", (fid,))
    if row:
        if str(row["owner_id"]) != user["id"] and not is_admin(user):
            raise ApiError("E-AUTH-403")
        key = row["object_key"]
        fallback_type = storage.mime_of_format(row["format"])
    else:
        # ② 再查 gen_image（R4：Content-Type 由 storage_key 后缀判定）
        row = db.fetch_one(
            """SELECT gt.owner_id, gi.storage_key, gt.output_format
               FROM gen_image gi JOIN gen_task gt ON gt.id = gi.task_id
               WHERE gi.id = %s""",
            (fid,),
        )
        # ③ 不存在与非本人同一个 403（C-API-07，绝不区分 404）
        if not row or not row["storage_key"]:
            raise ApiError("E-AUTH-403")
        if str(row["owner_id"]) != user["id"] and not is_admin(user):
            raise ApiError("E-AUTH-403")
        key = row["storage_key"]
        fallback_type = storage.mime_of_format(row["output_format"])

    try:
        body, stored_type, length = storage.get_object(key)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        log.error("minio get failed key=%s code=%s", key, code)
        # 行在库里、对象丢了 → 存疑的系统错误；不让前端拿到 boto 原始报文
        raise ApiError("E-SYS-004") from exc
    except Exception as exc:  # noqa: BLE001 - MinIO 不可达
        log.exception("minio get failed key=%s", key)
        raise ApiError("E-SYS-001") from exc

    # 主路径按 storage_key 后缀；后缀不认识才退回库里的 format 列
    content_type = storage.mime_of_key(key)
    if content_type == "application/octet-stream":
        content_type = fallback_type or stored_type or "application/octet-stream"

    headers = {"Cache-Control": "private, max-age=3600"}  # 不设 Content-Disposition（C-FE-07）
    if length is not None:
        headers["Content-Length"] = str(length)
    return StreamingResponse(
        body.iter_chunks(chunk_size=64 * 1024),
        media_type=content_type,
        headers=headers,
    )


# ----------------------------------------------------- AI 策划链（T-003）


@router.post("/uploads/{image_id}/extract")
def extract_upload(
    image_id: str,
    request: Request,
    payload: ExtractIn | None = None,
    user: dict = Depends(auth.require_user),
):
    """读图抽取（`SPEC-02` §2.1）。同一次响应给出截图判定与字段；已抽取且非 force 直接回缓存。"""
    if as_uuid(image_id) is None:
        raise ApiError("E-AUTH-403")
    force = bool(payload.force) if payload else False
    body = uploads.extract_image(user=user, image_id=image_id, force=force)
    if "cached" in body:
        body = {k: v for k, v in body.items() if k != "cached"}
    return body


@router.post("/extract/text")
def extract_text(payload: TextExtractIn, user: dict = Depends(auth.require_user)):
    """文本抽取（`SPEC-02` §2.5）。不修改草稿；链接只作字符串处理，不发任何出站请求。"""
    return uploads.extract_text(user=user, text=payload.text)


@router.get("/profile")
def get_profile(profileId: str | None = None, user: dict = Depends(auth.require_user)):
    return uploads.profile_bundle(user["id"], profileId)


@router.patch("/profile")
def patch_profile(payload: ProfilePatchIn, user: dict = Depends(auth.require_user)):
    data = payload.model_dump(exclude_unset=True)
    profile_id = data.pop("profileId", None)
    return uploads.patch_profile(user=user, profile_id=profile_id, payload=data)


@router.post("/prompts/optimize")
def optimize_prompt(payload: OptimizeIn, user: dict = Depends(auth.require_user)):
    """`P-OPT-v1` + 7 步后处理 + 60s/10 次限流（`FR-PROMPT-005/011`）。"""
    usage = payload.usage if payload.usage in prompts.OPT_USAGES else prompts.OPT_USAGES[0]
    aspect = payload.aspect if payload.aspect in enums.ASPECT_RATIOS else enums.DEFAULT_ASPECT
    return planning.optimize_prompt(
        owner_id=user["id"],
        text=payload.text,
        usage=usage,
        aspect=aspect,
        task_id=payload.taskId,
    )


@router.post("/plan")
def plan(payload: PlanIn, user: dict = Depends(auth.require_user)):
    """`P-BOOK-v1` 5 步套图策划；模型失败或结构不符走内置兜底，HTTP 200（`07` §4.4/§4.5）。"""
    bundle = uploads.profile_bundle(user["id"], payload.profileId)
    steps, fallback = planning.generate_plan(bundle["profile"])
    return {"steps": planning.public_steps(steps), "fallback": fallback}


# ------------------------------------------------- 生图任务（T-004）


@router.post("/tasks", status_code=202)
def create_task(
    payload: CreateTaskIn,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(auth.require_user),
):
    """`FR-GEN-040`：立即 202 + taskId；快照不可变；幂等键强制（R6 / ADR-0004）。"""
    body = tasks.create_task(
        user=user,
        payload=payload.model_dump(exclude_none=True),
        idempotency_key=idempotency_key,
        ip=auth.client_ip(request),
    )
    return JSONResponse(body, status_code=202)


@router.get("/tasks/{task_id}/progress")
def task_progress(task_id: str, user: dict = Depends(auth.require_user)):
    if as_uuid(task_id) is None:
        raise ApiError("E-AUTH-403")
    return tasks.get_progress(task_id, user)


@router.get("/tasks/{task_id}")
def task_detail(task_id: str, request: Request, user: dict = Depends(auth.require_user)):
    if as_uuid(task_id) is None:
        raise ApiError("E-AUTH-403")
    return tasks.get_detail(task_id, user, ip=auth.client_ip(request))


@router.post("/tasks/{task_id}/images/{image_id}/retry", status_code=202)
def retry_task_image(
    task_id: str,
    image_id: str,
    payload: RetryImageIn,
    request: Request,
    user: dict = Depends(auth.require_user),
):
    """`FR-GEN-052`：regenerate 重新生图（计费）/ persist 只重做转存（不计费）。"""
    if as_uuid(task_id) is None or as_uuid(image_id) is None:
        raise ApiError("E-AUTH-403")
    body = tasks.retry_image(
        task_id=task_id,
        image_id=image_id,
        retry_type=payload.type,
        user=user,
        ip=auth.client_ip(request),
    )
    return JSONResponse(body, status_code=202)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str, request: Request, user: dict = Depends(auth.require_user)):
    if as_uuid(task_id) is None:
        raise ApiError("E-AUTH-403")
    return tasks.cancel_task(task_id=task_id, user=user, ip=auth.client_ip(request))


@router.post("/tasks/{task_id}/rerun", status_code=202)
def rerun_task(
    task_id: str,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict = Depends(auth.require_user),
):
    if as_uuid(task_id) is None:
        raise ApiError("E-AUTH-403")
    body = tasks.rerun_task(
        task_id=task_id,
        user=user,
        idempotency_key=idempotency_key,
        ip=auth.client_ip(request),
    )
    return JSONResponse(body, status_code=202)


# ------------------------------------------------- 记录与统计（T-004）


@router.get("/records")
def list_my_records(
    status: str | None = None,
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    page: int = 1,
    pageSize: int = 20,
    user: dict = Depends(auth.require_user),
):
    """用户标识一律取自会话，不接受前端传入用户 id（`FR-TASK-010`、`04` §4 规则 1）。"""
    return records.list_records(
        owner_id=user["id"],
        status=status,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=pageSize,
    )


@router.post("/records/{task_id}/reuse")
def reuse_record(task_id: str, user: dict = Depends(auth.require_user)):
    if as_uuid(task_id) is None:
        raise ApiError("E-AUTH-403")
    body = records.reuse_to_profile(task_id=task_id, user=user)
    body["cards"] = records.recommended_cards(task_id, user)
    return body


@router.get("/stats/me")
def stats_me(
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    granularity: str = "day",
    user: dict = Depends(auth.require_user),
):
    return stats.aggregate(user["id"], date_from, date_to, granularity)


# --------------------------------------------------------------------- 健康检查

@router.get("/health")
def health():
    checks = {
        "api": True,
        "db": db.ping(),
        "storage": storage.probe(),
        "arkConfigured": bool(settings.ark_api_key),
    }
    failed = [name for name in ("db", "storage", "arkConfigured") if not checks[name]]
    ok = not failed
    body = {
        "status": "ok" if ok else "degraded",
        "checks": checks,
        "version": settings.version,
        "time": auth._iso(auth.now()),
    }
    if not ok:
        body["failed"] = failed
        return JSONResponse(body, status_code=503)
    return body
