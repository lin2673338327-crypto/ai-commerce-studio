"""上传图的抽取、文本抽取与商品信息草稿（`SPEC-02` §2、§3.1、`FR-INFO-010~030`）。"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from . import ark, db, enums, prompts, storage
from .errors import ApiError

log = logging.getLogger("app.uploads")

MSG_SELLING_POINTS_EMPTY = "TXT-EXTRACT-004"
MSG_CONFIDENCE_LOW = "TXT-EXTRACT-005"
MSG_SCREENSHOT = "TXT-UPLOAD-010"

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)


def now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------- 草稿读写


def profile_public(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "category": row["category"],
        "subject": row["subject"],
        "colors": list(row["colors"] or []),
        "material": row["material"],
        "parts": list(row["parts"] or []),
        "sellingPoints": list(row["selling_points"] or []),
        "targetUser": row["target_user"],
        "source": row["source"],
        "fieldSources": dict(row.get("field_sources") or {}),
    }


def get_or_create_profile(owner_id: str, profile_id: str | None = None) -> dict:
    """`profileId` 为空 → 取本人草稿，没有就建一份（AC5：首次调用自动建草稿）。"""
    if profile_id:
        row = db.fetch_one(
            "SELECT * FROM product_profile WHERE id = %s AND owner_id = %s",
            (profile_id, owner_id),
        )
        if not row:
            raise ApiError("E-AUTH-403")  # 越权与非本人同一响应（C-API-07）
        return row

    row = db.fetch_one(
        "SELECT * FROM product_profile WHERE owner_id = %s ORDER BY created_at LIMIT 1",
        (owner_id,),
    )
    if row:
        return row
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO product_profile (owner_id, source) VALUES (%s, 'manual') RETURNING *",
            (owner_id,),
        )
        return cur.fetchone()


def upload_brief(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "url": f"/api/files/{row['id']}",
        "isScreenshot": row["is_screenshot"],
        "position": row["position"],
    }


def profile_bundle(owner_id: str, profile_id: str | None) -> dict:
    row = get_or_create_profile(owner_id, profile_id)
    images = db.fetch_all(
        """SELECT id, is_screenshot, purpose, position FROM upload_image
           WHERE owner_id = %s AND (profile_id IS NOT DISTINCT FROM %s::uuid OR profile_id IS NULL)
           ORDER BY position, created_at""",
        (owner_id, row["id"]),
    )
    plan_inputs = db.fetch_all(
        """SELECT id, is_screenshot, position FROM upload_image
           WHERE owner_id = %s AND purpose = 'plan_input'
           ORDER BY created_at""",
        (owner_id,),
    )
    plan_ids = {str(p["id"]) for p in plan_inputs}
    references = [
        upload_brief(img)
        for img in images
        if str(img["id"]) not in plan_ids and not img["is_screenshot"]
    ]
    return {
        "profile": profile_public(row),
        "references": references,
        "planInputs": [upload_brief(p) for p in plan_inputs],
    }


# --------------------------------------------------------- 草稿合并写入

# 草稿字段 ← 抽取字段
_PROFILE_FROM_EXTRACT = {
    "category": "category",
    "subject": "subject",
    "colors": "colors",
    "material": "material",
    "parts": "parts",
    "selling_points": "sellingPoints",
    "target_user": "targetUser",
}


def merge_extraction_into_profile(
    *,
    owner_id: str,
    profile_row: dict,
    fields: dict,
    confidence: str,
    source: str,
    extract_raw: str,
    force: bool,
    mark_manual_fields: set[str] | None = None,
) -> dict:
    """`SPEC-02` §2.4：非空才覆盖；人工改过的字段（field_sources=manual）不被静默覆盖，除非 force。"""
    existing = dict(profile_row)
    field_sources = dict(existing.get("field_sources") or {})
    updates: dict[str, object] = {}
    manual_fields = set(mark_manual_fields or set())

    for key, value in fields.items():
        if key in manual_fields:
            field_sources[key] = "manual"
        col = _PROFILE_FROM_EXTRACT.get(key)
        if not col:
            continue
        empty = value in (None, "", [])
        if empty:
            continue
        if field_sources.get(key) == "manual" and not force:
            continue
        updates[col] = value
        field_sources[key] = "auto"

    # fieldSources 与 product_profile 同表落 `extract_confidence`/`extract_raw`；
    # field_sources 是本工单新增的 JSONB 列（见 schema.sql）。
    updates["source"] = source
    updates["extract_raw"] = extract_raw[:8000] or None
    updates["extract_confidence"] = confidence
    updates["field_sources"] = Jsonb(field_sources)

    sets = ", ".join(f"{col} = %s" for col in updates)
    params = list(updates.values()) + [str(profile_row["id"])]
    with db.tx() as cur:
        cur.execute(f"UPDATE product_profile SET {sets}, updated_at = now() WHERE id = %s RETURNING *", params)
        return cur.fetchone()


# ------------------------------------------------------------- 读图抽取


def extract_image(*, user: dict, image_id: str, force: bool = False) -> dict:
    image = db.fetch_one(
        "SELECT * FROM upload_image WHERE id = %s AND owner_id = %s",
        (image_id, user["id"]),
    )
    if not image:
        raise ApiError("E-AUTH-403")  # 越权与不存在同一响应（C-API-07）

    profile_row = get_or_create_profile(user["id"], str(image["profile_id"]) if image["profile_id"] else None)

    if image["extracted"] and not force and image["extraction"]:
        return _cached_response(image, profile_row)

    try:
        body, _ct, _len = storage.get_object(image["object_key"])
        raw = body.read()
    except Exception as exc:  # noqa: BLE001
        log.error("读取上传图失败 key=%s: %s", image["object_key"], exc)
        raise ApiError("E-SYS-001") from exc

    try:
        b64 = ark.file_to_jpeg_base64(raw)
    except Exception as exc:  # noqa: BLE001
        log.error("图片转 jpeg 失败 key=%s: %s", image["object_key"], exc)
        raise ApiError("E-INFO-004") from exc

    # 截图与否的「先验」来自 UI 证据；判定与字段抽取在同一次响应里完成（C-ARK-05 禁止二次调用）
    look_like_screenshot = bool(image["is_screenshot"])
    instruction = prompts.P_EXTRACT_USER_SCREENSHOT if look_like_screenshot else prompts.P_EXTRACT_USER_IMAGE
    user_content = [
        {"type": "text", "text": instruction},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
    ]

    data = _call_extract(user_content, image_id=str(image["id"]), max_attempts=2)
    fields = prompts.normalize_extraction(data)
    if not fields["category"] and not fields["subject"]:
        raise ApiError("E-INFO-005", {"reason": "insufficient"})  # 不写脏数据，前端可手填

    ui_evidence = fields["uiEvidence"]
    is_screenshot = bool(fields["isScreenshot"]) or bool(ui_evidence) or look_like_screenshot
    messages = []
    if fields["confidence"] == "low":
        messages.append(MSG_CONFIDENCE_LOW)
    if not fields["sellingPoints"]:
        messages.append(MSG_SELLING_POINTS_EMPTY)
    if is_screenshot:
        messages.append(MSG_SCREENSHOT)

    extraction_payload = {
        "fields": {k: v for k, v in fields.items() if k not in ("isScreenshot", "uiEvidence", "confidence")},
        "isScreenshot": is_screenshot,
        "uiEvidence": ui_evidence,
        "confidence": fields["confidence"],
        "raw": (data.get("__raw__") or "")[:prompts.EXTRACT_STORE_RAW_MAX],
        "at": now().isoformat(),
    }

    with db.tx() as cur:
        cur.execute(
            """UPDATE upload_image
               SET extracted = true, extraction = %s, is_screenshot = %s, ui_evidence = %s,
                   purpose = %s
               WHERE id = %s RETURNING *""",
            (
                Jsonb(extraction_payload),
                is_screenshot,
                ui_evidence,
                enums.PURPOSE_PLAN_INPUT if is_screenshot else image["purpose"],
                image["id"],
            ),
        )
        image = cur.fetchone()

    profile_row = merge_extraction_into_profile(
        owner_id=user["id"],
        profile_row=profile_row,
        fields={k: v for k, v in fields.items() if k not in ("isScreenshot", "uiEvidence", "confidence")},
        confidence=fields["confidence"],
        source=enums.PROFILE_SOURCES[0],  # image_extract
        extract_raw=extraction_payload["raw"],
        force=force,
    )

    return {
        "imageId": str(image["id"]),
        "profileId": str(profile_row["id"]),
        "isScreenshot": is_screenshot,
        "uiEvidence": ui_evidence,
        "confidence": fields["confidence"],
        "source": "image_extract",
        "fields": extraction_payload["fields"],
        "messages": messages,
        "raw": extraction_payload["raw"][:prompts.EXTRACT_STORE_RAW_MAX],
    }


def _cached_response(image: dict, profile_row: dict) -> dict:
    cached = image["extraction"] or {}
    fields = cached.get("fields") or {}
    messages = []
    if cached.get("confidence") == "low":
        messages.append(MSG_CONFIDENCE_LOW)
    if not fields.get("sellingPoints"):
        messages.append(MSG_SELLING_POINTS_EMPTY)
    if cached.get("isScreenshot") or cached.get("uiEvidence"):
        messages.append(MSG_SCREENSHOT)
    return {
        "imageId": str(image["id"]),
        "profileId": str(profile_row["id"]),
        "isScreenshot": bool(cached.get("isScreenshot")),
        "uiEvidence": list(cached.get("uiEvidence") or []),
        "confidence": cached.get("confidence"),
        "source": "image_extract",
        "fields": fields,
        "messages": messages,
        "raw": cached.get("raw") or "",
        "cached": True,
    }


def _call_extract(user_content, *, image_id: str | None, max_attempts: int, task_id: str | None = None) -> dict:
    """调用 `P-EXTRACT-v1` 并解析；JSON 失败重试一次（`07` §3.6 步骤 2）。"""
    last_raw = ""
    for attempt in range(2):
        try:
            result = ark.chat_logged(
                template_id=prompts.P_EXTRACT_V1,
                system=prompts.P_EXTRACT_SYSTEM,
                user_content=user_content,
                image_id=image_id,
                task_id=task_id,
                max_attempts=max_attempts,
            )
        except ark.ArkError as exc:
            code = getattr(exc, "business_code", None) or exc.mapped()[0]
            if code == "E-GEN-009":
                raise ApiError("E-INFO-005", {"reason": "upstream_auth"}) from exc
            if code == "E-GEN-007":
                raise ApiError("E-INFO-005", {"reason": "timeout"}) from exc
            raise ApiError("E-INFO-005", {"reason": "upstream"}) from exc

        last_raw = result.text or ""
        data = prompts.extract_json_object(last_raw)
        if data is not None:
            data["__raw__"] = last_raw
            return data
        log.warning("P-EXTRACT-v1 返回非 JSON（attempt %s）：%s", attempt + 1, last_raw[:200])
    raise ApiError("E-INFO-005", {"reason": "invalid_json"})


# ------------------------------------------------------------- 文本抽取


def looks_like_link_only(text: str) -> bool:
    """纯链接：去掉 URL 后有效字符 < 10，或 URL 字符占比 > 60%（`SPEC-02` §2.5）。"""
    stripped = text or ""
    without_url = URL_RE.sub(" ", stripped)
    meaningful = re.sub(r"\s+", "", without_url)
    if len(meaningful) < 10:
        return True
    url_chars = sum(len(m.group(0)) for m in URL_RE.finditer(stripped))
    return url_chars / max(1, len(stripped)) > 0.6


def extract_text(*, user: dict, text: str) -> dict:
    content = (text or "").strip()
    if len(content) > prompts.TEXT_MAX_CHARS:
        raise ApiError("E-INFO-007", {"max": prompts.TEXT_MAX_CHARS})
    if not content or looks_like_link_only(content):
        # 不做任何出站请求（FR-INFO-023）：这里只做本地字符串判断
        raise ApiError("E-INFO-006", {"reason": "link_only" if URL_RE.search(content) else "empty"})

    if not _has_product_words(content):
        raise ApiError("E-INFO-006", {"reason": "no_product_info"})

    user_content = prompts.P_EXTRACT_USER_TEXT.format(text=content)
    data = _call_extract(user_content, image_id=None, max_attempts=2)
    fields = prompts.normalize_extraction(data)
    if not fields["category"] and not fields["subject"]:
        raise ApiError("E-INFO-006", {"reason": "no_product_info"})

    messages = []
    if fields["confidence"] == "low":
        messages.append(MSG_CONFIDENCE_LOW)
    if not fields["sellingPoints"]:
        messages.append(MSG_SELLING_POINTS_EMPTY)

    return {
        "imageId": None,
        "profileId": None,
        "isScreenshot": False,
        "uiEvidence": [],
        "confidence": fields["confidence"],
        "source": "text_extract",
        "fields": {k: v for k, v in fields.items() if k not in ("isScreenshot", "uiEvidence", "confidence")},
        "messages": messages,
        "raw": (data.get("__raw__") or "")[:prompts.EXTRACT_STORE_RAW_MAX],
    }


def _has_product_words(text: str) -> bool:
    """本地粗筛：至少含一个商品相关词，避免把随机文字丢给模型（省一次调用，`E-INFO-006`）。"""
    keywords = (
        "商品", "产品", "款", "型号", "材质", "颜色", "规格", "尺寸", "品牌", "卖点", "功能",
        "箱", "包", "杯", "椅", "灯", "鞋", "衣", "杯", "锅", "架", "机", "表", "盒", "枕",
        "收纳", "保温", "防水", "便携", "轻量", "耐磨", "静音", "折叠",
    )
    return any(word in text for word in keywords)


# ------------------------------------------------------------- 草稿校验

PATCH_LIMITS = {
    "category": 50,
    "subject": 500,
    "material": 60,
    "targetUser": 60,
}


def validate_profile_patch(payload: dict) -> dict:
    """`FR-INFO-014` + `SPEC-02` §3.1：越界 → 400 `E-API-002`，`vars.field` 指出字段。"""
    out: dict = {}
    for field_name, limit in PATCH_LIMITS.items():
        if field_name in payload and payload[field_name] is not None:
            value = str(payload[field_name]).strip()
            if len(value) > limit:
                raise ApiError("E-API-002", {"field": field_name, "max": limit})
            out[field_name] = value

    for field_name, max_items, item_limit in (("colors", 5, None), ("parts", 10, None), ("sellingPoints", 10, 30)):
        if field_name in payload and payload[field_name] is not None:
            values = payload[field_name]
            if not isinstance(values, list):
                raise ApiError("E-API-002", {"field": field_name, "reason": "not_array"})
            if len(values) > max_items:
                raise ApiError("E-API-002", {"field": field_name, "max": max_items})
            cleaned = []
            for item in values:
                text = str(item).strip()
                if item_limit and len(text) > item_limit:
                    raise ApiError("E-API-002", {"field": field_name, "itemMax": item_limit})
                if text:
                    cleaned.append(text)
            out[field_name] = cleaned
    return out


def patch_profile(*, user: dict, profile_id: str | None, payload: dict) -> dict:
    row = get_or_create_profile(user["id"], profile_id)
    updates = validate_profile_patch(payload)
    if not updates:
        return profile_public(row)

    column_map = {
        "category": "category",
        "subject": "subject",
        "colors": "colors",
        "material": "material",
        "parts": "parts",
        "sellingPoints": "selling_points",
        "targetUser": "target_user",
    }
    field_sources = dict(row.get("field_sources") or {})
    sets = []
    params: list = []
    for key, value in updates.items():
        sets.append(f"{column_map[key]} = %s")
        params.append(value)
        field_sources[key] = "manual"
    sets.append("source = %s")
    params.append("manual")
    sets.append("field_sources = %s")
    params.append(Jsonb(field_sources))
    sets.append("updated_at = now()")
    params.append(str(row["id"]))

    with db.tx() as cur:
        cur.execute(f"UPDATE product_profile SET {', '.join(sets)} WHERE id = %s RETURNING *", params)
        return profile_public(cur.fetchone())
