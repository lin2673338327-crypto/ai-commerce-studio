"""生图任务：创建/快照/状态派生/进度/详情/单张重试/取消/重跑（`SPEC-02` §4、§6）。"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable

from psycopg.types.json import Jsonb

from . import ark, auth, db, enums, prompts, storage
from .config import settings
from .errors import ApiError

log = logging.getLogger("app.tasks")

IDEMPOTENCY_WINDOW_MINUTES = 5
PERSIST_WINDOW_HOURS = settings.gen_persist_retry_window_hours
PERSIST_API = "/api/tasks"


def now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------- 状态派生


def derive_task_status(cancelled_at, image_statuses: Iterable[str]) -> str:
    """`ADR-0002` + `SPEC-02` §5.3：纯函数，顺序不可改。"""
    statuses = list(image_statuses)
    if cancelled_at is not None:
        return enums.TASK_CANCELLED
    if any(s == enums.IMAGE_GENERATING for s in statuses):
        return enums.TASK_RUNNING
    if any(s == enums.IMAGE_UPLOADING for s in statuses):
        return enums.TASK_RUNNING
    if any(s == enums.IMAGE_QUEUED for s in statuses):
        return enums.TASK_QUEUED
    ok = sum(1 for s in statuses if s == enums.IMAGE_SUCCEEDED)
    fail = sum(1 for s in statuses if s in enums.IMAGE_FAILED_STATES)
    if ok and fail:
        return enums.TASK_PARTIAL
    if ok:
        return enums.TASK_SUCCEEDED
    if fail:
        return enums.TASK_FAILED
    return enums.TASK_CANCELLED


def recompute_task_status(cur, task_id: str) -> str:
    """唯一的任务状态写入点（`C-API-08`）。必须与图片状态变更处于同一事务。"""
    cur.execute("SELECT cancelled_at, finished_at, started_at, submitted_at FROM gen_task WHERE id = %s FOR UPDATE", (task_id,))
    task = cur.fetchone()
    if not task:
        return ""
    cur.execute("SELECT status, elapsed_ms FROM gen_image WHERE task_id = %s", (task_id,))
    images = cur.fetchall()
    statuses = [row["status"] for row in images]
    new_status = derive_task_status(task["cancelled_at"], statuses)

    ok = sum(1 for s in statuses if s == enums.IMAGE_SUCCEEDED)
    fail = sum(1 for s in statuses if s in enums.IMAGE_FAILED_STATES)
    elapsed = [row["elapsed_ms"] for row in images if row["status"] == enums.IMAGE_SUCCEEDED and row["elapsed_ms"]]

    finished_at = task["finished_at"]
    if new_status in enums.TASK_TERMINAL:
        if finished_at is None:
            finished_at = now()
    else:
        finished_at = None

    total_ms = None
    if finished_at is not None and task["started_at"] is not None:
        total_ms = int((finished_at - task["started_at"]).total_seconds() * 1000)

    cur.execute(
        """UPDATE gen_task
           SET status = %s, success_count = %s, fail_count = %s,
               finished_at = %s, elapsed_ms = %s, updated_at = now()
           WHERE id = %s""",
        (new_status, ok, fail, finished_at, total_ms, task_id),
    )
    return new_status


# --------------------------------------------------------------- 视图


def _iso(value) -> str | None:
    return auth._iso(value)


def _step_name(code: str | None) -> str | None:
    return prompts.STEP_NAME.get(code) if code else None


def _retry_type(row: dict) -> str | None:
    """`SPEC-02` §6.1：failed→regenerate；persist_failed 且未超窗→persist；超窗→regenerate。"""
    status = row["status"]
    if status == enums.IMAGE_FAILED:
        return "regenerate"
    if status == enums.IMAGE_PERSIST_FAILED:
        if row.get("ark_temp_url") and _within_persist_window(row.get("generated_at")):
            return "persist"
        return "regenerate"
    return None


def _within_persist_window(generated_at) -> bool:
    # 旧记录无法证明临时地址的签发时间，不使用最近一次失败时间续期。
    if generated_at is None:
        return False
    return timedelta(0) <= now() - generated_at < timedelta(hours=PERSIST_WINDOW_HOURS)


def _error_text_id(code: str | None) -> str | None:
    if not code:
        return None
    from .errors import ERRORS

    spec = ERRORS.get(code)
    return spec.text_id if spec else None


def progress_view(task: dict, images: list[dict]) -> dict:
    total = len(images)
    succeeded = sum(1 for r in images if r["status"] == enums.IMAGE_SUCCEEDED)
    failed = sum(1 for r in images if r["status"] in enums.IMAGE_FAILED_STATES)
    pending = total - succeeded - failed - sum(1 for r in images if r["status"] == enums.IMAGE_CANCELLED)
    return {
        "taskId": str(task["id"]),
        "status": task["status"],
        "mode": task["mode"],
        "total": total,
        "succeeded": succeeded,
        "failed": failed,
        "pending": max(0, pending),
        "startedAt": _iso(task["started_at"]),
        "finishedAt": _iso(task["finished_at"]),
        "images": [
            {
                "imageId": str(r["id"]),
                "position": r["position"],
                "stepCode": r["step_code"],
                "stepName": _step_name(r["step_code"]),
                # 缩略图地址只对已转存的图给出，且多次轮询不变（C-FE-02）
                "thumbUrl": f"/api/files/{r['id']}" if r["status"] == enums.IMAGE_SUCCEEDED and r["storage_key"] else None,
                "status": r["status"],
                "elapsedMs": r["elapsed_ms"],
                "retryType": _retry_type(r),
                "errorCode": r["error_code"],
                "errorTextId": _error_text_id(r["error_code"]),
            }
            for r in images
        ],
    }


def detail_view(task: dict, images: list[dict], *, is_owner: bool) -> dict:
    snapshot = task["snapshot"] or {}
    steps = snapshot.get("steps") or []
    product = snapshot.get("productProfile") or {}
    body = {
        "taskId": str(task["id"]),
        "mode": task["mode"],
        "status": task["status"],
        "sizeTier": task["size_tier"],
        "aspect": task["aspect"],
        "outputFormat": task["output_format"],
        "submittedAt": _iso(task["submitted_at"]),
        "finishedAt": _iso(task["finished_at"]),
        "elapsedMs": task["elapsed_ms"],
        "counts": {
            "total": len(images),
            "succeeded": sum(1 for r in images if r["status"] == enums.IMAGE_SUCCEEDED),
            "failed": sum(1 for r in images if r["status"] in enums.IMAGE_FAILED_STATES),
        },
        "product": {
            "category": product.get("category", ""),
            "subject": product.get("subject", ""),
            "colors": product.get("colors", []),
            "material": product.get("material", ""),
            "parts": product.get("parts", []),
            "sellingPoints": product.get("selling_points") or product.get("sellingPoints") or [],
            "targetUser": product.get("target_user") or product.get("targetUser") or "",
        },
        "promptBefore": snapshot.get("promptBefore", ""),
        "promptAfter": snapshot.get("promptAfter", ""),
        "steps": [
            {
                "position": step.get("position"),
                "stepCode": step.get("stepCode"),
                "stepName": _step_name(step.get("stepCode")),
                "title": step.get("title", ""),
                "prompt": step.get("prompt", ""),
                "trimmed": bool(step.get("trimmed")),
            }
            for step in steps
        ],
        "images": [
            {
                "imageId": str(r["id"]),
                "position": r["position"],
                "stepName": _step_name(r["step_code"]),
                "status": r["status"],
                "url": f"/api/files/{r['id']}" if r["status"] == enums.IMAGE_SUCCEEDED and r["storage_key"] else None,
                "width": r["width"],
                "height": r["height"],
                "elapsedMs": r["elapsed_ms"],
                "failureStage": r["failure_stage"],
                "errorCode": r["error_code"],
                "errorTextId": _error_text_id(r["error_code"]),
                "retryType": _retry_type(r),
            }
            for r in images
        ],
        "canRetry": is_owner,
        "canRerun": is_owner,
        "isOwner": is_owner,
    }
    return body


# --------------------------------------------------------------- 读取


def load_task(task_id: str, user: dict, *, allow_admin: bool = True) -> dict:
    """越权与不存在返回同一个 403（`C-API-07`）。"""
    row = db.fetch_one("SELECT * FROM gen_task WHERE id = %s", (task_id,))
    if not row:
        raise ApiError("E-AUTH-403")
    is_owner = str(row["owner_id"]) == user["id"]
    if not is_owner and not (allow_admin and user.get("role") == enums.ROLE_ADMIN):
        raise ApiError("E-AUTH-403")
    return row


def load_task_strict(task_id: str, user: dict) -> dict:
    """只有本人（admin 也不能操作他人任务，`FR-TASK-023`）。"""
    row = db.fetch_one("SELECT * FROM gen_task WHERE id = %s", (task_id,))
    if not row or str(row["owner_id"]) != user["id"]:
        raise ApiError("E-AUTH-403")
    return row


def task_images(task_id: str) -> list[dict]:
    return db.fetch_all("SELECT * FROM gen_image WHERE task_id = %s ORDER BY position", (task_id,))


# ----------------------------------------------------------- 参考图读取


def load_reference_images(user_id: str, image_ids: list[str]) -> list[dict]:
    """按用户给的顺序取参考图；非本人或不存在一律 403。"""
    if not image_ids:
        raise ApiError("E-GEN-001")
    rows = db.fetch_all(
        "SELECT * FROM upload_image WHERE owner_id = %s AND id = ANY(%s::uuid[])",
        (user_id, image_ids),
    )
    by_id = {str(r["id"]): r for r in rows}
    ordered = []
    for image_id in image_ids:
        row = by_id.get(image_id)
        if not row or row["is_screenshot"] or row["purpose"] == enums.PURPOSE_PLAN_INPUT:
            # 截图不算参考图（FR-GEN-030），也不进 image 数组
            continue
        ordered.append(row)
    if not ordered:
        raise ApiError("E-GEN-001")
    return ordered


def reference_b64(rows: list[dict]) -> list[str]:
    """一律转 jpeg base64 送模型（C-ARK-04，禁止 127.0.0.1 URL）。"""
    out = []
    for row in rows:
        body, _ct, _len = storage.get_object(row["object_key"])
        out.append(ark.file_to_jpeg_base64(body.read()))
    return out


def load_reference_rows(image_ids: list[str]) -> list[dict]:
    """按快照里的顺序取参考图行（worker 用；顺序即 C-ARK-01 的 image 数组顺序）。"""
    if not image_ids:
        return []
    rows = db.fetch_all("SELECT * FROM upload_image WHERE id = ANY(%s::uuid[])", (image_ids,))
    by_id = {str(r["id"]): r for r in rows}
    return [by_id[i] for i in image_ids if i in by_id]


# --------------------------------------------------------------- 创建


def _check_idempotency(user_id: str, key: str, endpoint: str) -> dict | None:
    row = db.fetch_one(
        f"""SELECT response FROM idempotency_key
            WHERE user_id = %s AND key = %s AND endpoint = %s
              AND created_at > now() - interval '{IDEMPOTENCY_WINDOW_MINUTES} minutes'""",
        (user_id, key, endpoint),
    )
    return row["response"] if row else None


def _store_idempotency(cur, user_id: str, key: str, endpoint: str, response: dict) -> None:
    cur.execute(
        """INSERT INTO idempotency_key (user_id, key, endpoint, response)
           VALUES (%s,%s,%s,%s)
           ON CONFLICT (user_id, key) DO UPDATE SET response = EXCLUDED.response, endpoint = EXCLUDED.endpoint,
                                                    created_at = now()""",
        (user_id, key, endpoint, Jsonb(response)),
    )


def create_task(*, user: dict, payload: dict, idempotency_key: str | None, ip: str | None) -> dict:
    if not idempotency_key:
        raise ApiError("E-API-001")  # R6：POST /api/tasks 强制

    cached = _check_idempotency(user["id"], idempotency_key, PERSIST_API)
    if cached is not None:
        return cached

    mode = payload.get("mode") or "set"
    if mode not in ("set", "single"):
        raise ApiError("E-API-002", {"field": "mode"})
    size_tier = payload.get("sizeTier") or enums.DEFAULT_SIZE_TIER
    aspect = payload.get("aspect") or enums.DEFAULT_ASPECT
    output_format = payload.get("outputFormat") or "jpeg"
    if size_tier not in enums.SIZE_TIERS:
        raise ApiError("E-API-002", {"field": "sizeTier"})
    if aspect not in enums.ASPECT_RATIOS:
        raise ApiError("E-API-002", {"field": "aspect"})
    if output_format not in enums.OUTPUT_FORMATS:
        raise ApiError("E-API-002", {"field": "outputFormat"})

    reference_ids = [str(x) for x in (payload.get("referenceImageIds") or [])]
    refs = load_reference_images(user["id"], reference_ids)

    profile_bundle = _resolve_profile(user["id"], payload.get("profileId"))
    profile = profile_bundle
    width, height = ark.size_for(size_tier, aspect)
    subject = prompts.subject_block(profile)

    prompt_before, prompt_after = _resolve_prompts(user["id"], payload)

    steps: list[dict] = []
    if mode == "set":
        cards = payload.get("cards") or []
        if not cards:
            raise ApiError("E-API-002", {"field": "cards"})
        if len(cards) > len(enums.SET_STEPS):
            raise ApiError("E-API-002", {"field": "cards", "max": len(enums.SET_STEPS)})
        seen = set()
        for index, card in enumerate(cards, start=1):
            code = card.get("stepCode")
            if code not in enums.SET_STEPS:
                raise ApiError("E-API-002", {"field": f"cards[{index - 1}].stepCode"})
            if code in seen:
                raise ApiError("E-API-002", {"field": f"cards[{index - 1}].stepCode", "reason": "duplicate"})
            seen.add(code)
            title = (card.get("title") or "").strip()
            intent = (card.get("intent") or "").strip()
            if not title or len(title) > 20:
                raise ApiError("E-API-002", {"field": f"cards[{index - 1}].title"})
            if len(intent) > 60:
                raise ApiError("E-API-002", {"field": f"cards[{index - 1}].intent"})
            assembled = prompts.assemble_set_prompt(
                profile=profile, intent=intent, step_code=code, aspect=aspect, extra=card.get("extra") or ""
            )
            if len(assembled.text) > prompts.PROMPT_MAX_CHARS:
                raise ApiError("E-GEN-002", {"field": f"cards[{index - 1}]", "length": len(assembled.text)})
            steps.append(
                {
                    "position": index,
                    "stepCode": code,
                    "stepName": prompts.STEP_NAME[code],
                    "title": title,
                    "intent": intent,
                    "prompt": assembled.text,
                    "trimmed": assembled.trimmed,
                }
            )
    else:
        scene = (payload.get("promptText") or "").strip()
        if not scene:
            raise ApiError("E-API-002", {"field": "promptText"})
        if len(scene) > prompts.TEXT_MAX_CHARS:
            raise ApiError("E-API-002", {"field": "promptText", "max": prompts.TEXT_MAX_CHARS})
        assembled = prompts.assemble_single_prompt(profile=profile, user_scene=scene, aspect=aspect)
        if len(assembled.text) > prompts.PROMPT_MAX_CHARS:
            raise ApiError("E-GEN-002", {"length": len(assembled.text)})
        steps.append(
            {
                "position": 1,
                "stepCode": None,
                "stepName": None,
                "title": "",
                "intent": scene,
                "prompt": assembled.text,
                "trimmed": assembled.trimmed,
            }
        )

    snapshot = {
        "schemaVersion": 1,
        "templateIds": [prompts.P_SET_V1 if mode == "set" else prompts.P_SINGLE_V1],
        "productProfile": _profile_snapshot(profile),
        "subjectBlock": subject,
        "referenceImageIds": [str(r["id"]) for r in refs],
        "referenceObjectKeys": [r["object_key"] for r in refs],
        "size": {"tier": size_tier, "width": width, "height": height},
        "aspect": aspect,
        "outputFormat": output_format,
        "watermark": False,
        "promptBefore": prompt_before,
        "promptAfter": prompt_after,
        "steps": steps,
    }

    task_id = str(uuid.uuid4())
    with db.tx() as cur:
        cur.execute(
            """INSERT INTO gen_task
                 (id, owner_id, mode, snapshot, size_tier, aspect, output_format,
                  status, total_images, idem_key)
               VALUES (%s,%s,%s,%s,%s,%s,%s,'queued',%s,%s)""",
            (task_id, user["id"], mode, Jsonb(snapshot), size_tier, aspect, output_format, len(steps), idempotency_key),
        )
        image_ids = []
        for step in steps:
            cur.execute(
                """INSERT INTO gen_image (task_id, step_code, position, title, prompt, status)
                   VALUES (%s,%s,%s,%s,%s,'queued') RETURNING id""",
                (task_id, step["stepCode"], step["position"], step["title"], step["prompt"]),
            )
            image_ids.append(str(cur.fetchone()["id"]))
        auth.audit(
            cur,
            user["id"],
            enums.AUDIT_TASK_SUBMIT,
            target_type="gen_task",
            target_id=task_id,
            ip=ip,
            detail={"mode": mode, "imageCount": len(steps), "sizeTier": size_tier, "aspect": aspect},
        )
        cur.execute("SELECT submitted_at FROM gen_task WHERE id = %s", (task_id,))
        submitted_at = cur.fetchone()["submitted_at"]
        response = {
            "taskId": task_id,
            "mode": mode,
            "imageCount": len(steps),
            "status": enums.TASK_QUEUED,
            "placeholderHint": True,
            "submittedAt": _iso(submitted_at),
        }
        _store_idempotency(cur, user["id"], idempotency_key, PERSIST_API, response)
    return response


def _profile_snapshot(profile: dict) -> dict:
    """`SPEC-01` §4.1 的 productProfile 结构（字段名与快照约定一致，用下划线）。"""
    return {
        "category": profile.get("category", ""),
        "subject": profile.get("subject", ""),
        "colors": list(profile.get("colors") or []),
        "material": profile.get("material", ""),
        "parts": list(profile.get("parts") or []),
        "selling_points": list(profile.get("sellingPoints") or []),
        "target_user": profile.get("targetUser", ""),
        "source": profile.get("source") or "manual",
    }


def _resolve_profile(owner_id: str, profile_id: str | None) -> dict:
    from . import uploads

    row = uploads.get_or_create_profile(owner_id, profile_id)
    return uploads.profile_public(row)


def _resolve_prompts(owner_id: str, payload: dict) -> tuple[str, str]:
    """取 `promptBefore`（用户原始输入）/`promptAfter`（优化后），供记录详情两栏对比。"""
    optimization_id = payload.get("optimizedPromptId")
    if not optimization_id:
        return "", ""
    row = db.fetch_one(
        "SELECT input_text, output_text FROM prompt_optimization WHERE id = %s AND owner_id = %s",
        (optimization_id, owner_id),
    )
    if not row:
        return "", ""
    return row["input_text"] or "", row["output_text"] or ""


# --------------------------------------------------------------- 进度/详情


def get_progress(task_id: str, user: dict) -> dict:
    task = load_task(task_id, user)
    return progress_view(task, task_images(task_id))


def get_detail(task_id: str, user: dict, *, ip: str | None = None) -> dict:
    task = load_task(task_id, user)
    is_owner = str(task["owner_id"]) == user["id"]
    if not is_owner:
        with db.tx() as cur:
            auth.audit(
                cur,
                user["id"],
                enums.AUDIT_ADMIN_VIEW_USER_IMAGES,
                target_type="gen_task",
                target_id=task_id,
                ip=ip,
            )
    return detail_view(task, task_images(task_id), is_owner=is_owner)


# --------------------------------------------------------------- 单张重试


def retry_image(*, task_id: str, image_id: str, retry_type: str, user: dict, ip: str | None) -> dict:
    if retry_type not in ("regenerate", "persist"):
        raise ApiError("E-API-002", {"field": "type"})
    task = load_task_strict(task_id, user)
    image = db.fetch_one("SELECT * FROM gen_image WHERE id = %s AND task_id = %s", (image_id, task_id))
    if not image:
        raise ApiError("E-AUTH-403")

    # 幂等：已在进行态重复点击，直接返回当前状态，不重复入队、不重复计费（`SPEC-02` §6.3）
    if image["status"] in (enums.IMAGE_QUEUED, enums.IMAGE_GENERATING, enums.IMAGE_UPLOADING):
        with db.tx() as cur:
            cur.execute("SELECT status FROM gen_task WHERE id = %s", (task_id,))
            task_status = cur.fetchone()["status"]
        return {
            "imageId": image_id,
            "status": image["status"],
            "taskStatus": task_status,
            "retryType": _retry_type(image),
        }

    if retry_type == "persist":
        if image["status"] != enums.IMAGE_PERSIST_FAILED:
            raise ApiError("E-GEN-010")
        if not image["ark_temp_url"] or not _within_persist_window(image.get("generated_at")):
            raise ApiError("E-GEN-010")

    if image["status"] not in (enums.IMAGE_FAILED, enums.IMAGE_PERSIST_FAILED):
        raise ApiError("E-GEN-010")

    with db.tx() as cur:
        if retry_type == "regenerate":
            cur.execute(
                """UPDATE gen_image
                   SET status = 'queued', pending_action = 'regenerate', ark_temp_url = NULL, generated_at = NULL,
                       failure_stage = NULL, error_code = NULL, upstream_raw = NULL,
                       retry_count = retry_count + 1, elapsed_ms = NULL, finished_at = NULL
                   WHERE id = %s AND task_id = %s""",
                (image_id, task_id),
            )
            cur.execute("UPDATE gen_task SET retry_count = retry_count + 1, updated_at = now() WHERE id = %s", (task_id,))
        else:
            # 只重做转存：保留 ark_temp_url，worker 见到 pending_action='persist' 直接转存
            cur.execute(
                """UPDATE gen_image
                   SET status = 'queued', pending_action = 'persist',
                       failure_stage = NULL, error_code = NULL,
                       retry_count = retry_count + 1, finished_at = NULL
                   WHERE id = %s AND task_id = %s""",
                (image_id, task_id),
            )
        task_status = recompute_task_status(cur, task_id)
        auth.audit(
            cur,
            user["id"],
            enums.AUDIT_TASK_RETRY_IMAGE,
            target_type="gen_image",
            target_id=image_id,
            ip=ip,
            detail={"type": retry_type, "taskId": task_id},
        )
    return {
        "imageId": image_id,
        "status": enums.IMAGE_QUEUED,
        "taskStatus": task_status,
        "retryType": retry_type,
    }


# --------------------------------------------------------------- 取消


def cancel_task(*, task_id: str, user: dict, ip: str | None) -> dict:
    """`C-API-02`：条件更新在 `status='queued'` 上做，与 worker 领取互斥。"""
    load_task_strict(task_id, user)
    with db.tx() as cur:
        cur.execute(
            """UPDATE gen_task SET cancelled_at = now(), updated_at = now()
               WHERE id = %s AND owner_id = %s AND status = 'queued'
               RETURNING id""",
            (task_id, user["id"]),
        )
        if cur.fetchone() is None:
            raise ApiError("E-GEN-010")
        cur.execute(
            "UPDATE gen_image SET status = 'cancelled', finished_at = now() WHERE task_id = %s AND status = 'queued'",
            (task_id,),
        )
        status = recompute_task_status(cur, task_id)
        auth.audit(
            cur,
            user["id"],
            "task_cancel",
            target_type="gen_task",
            target_id=task_id,
            ip=ip,
        )
    return {"status": status}


# --------------------------------------------------------------- 重跑


def rerun_task(*, task_id: str, user: dict, idempotency_key: str | None, ip: str | None) -> dict:
    """`C-API-05`：复制快照建新任务，不读草稿、不回写原快照。"""
    if not idempotency_key:
        raise ApiError("E-API-001")
    endpoint = f"/api/tasks/{task_id}/rerun"
    cached = _check_idempotency(user["id"], idempotency_key, endpoint)
    if cached is not None:
        return cached

    task = load_task_strict(task_id, user)
    snapshot = task["snapshot"]
    new_task_id = str(uuid.uuid4())
    with db.tx() as cur:
        cur.execute(
            """INSERT INTO gen_task
                 (id, owner_id, mode, snapshot, size_tier, aspect, output_format,
                  status, total_images, idem_key)
               VALUES (%s,%s,%s,%s,%s,%s,%s,'queued',%s,%s)""",
            (
                new_task_id,
                user["id"],
                task["mode"],
                Jsonb(snapshot),
                task["size_tier"],
                task["aspect"],
                task["output_format"],
                task["total_images"],
                idempotency_key,
            ),
        )
        for step in snapshot.get("steps") or []:
            cur.execute(
                """INSERT INTO gen_image (task_id, step_code, position, title, prompt, status)
                   VALUES (%s,%s,%s,%s,%s,'queued')""",
                (new_task_id, step.get("stepCode"), step.get("position"), step.get("title") or "", step.get("prompt") or ""),
            )
        auth.audit(
            cur,
            user["id"],
            enums.AUDIT_TASK_SUBMIT,
            target_type="gen_task",
            target_id=new_task_id,
            ip=ip,
            detail={"rerunOf": task_id},
        )
        cur.execute("SELECT submitted_at FROM gen_task WHERE id = %s", (new_task_id,))
        submitted_at = cur.fetchone()["submitted_at"]
        response = {
            "taskId": new_task_id,
            "mode": task["mode"],
            "imageCount": task["total_images"],
            "status": enums.TASK_QUEUED,
            "placeholderHint": True,
            "submittedAt": _iso(submitted_at),
        }
        _store_idempotency(cur, user["id"], idempotency_key, endpoint, response)
    return response
