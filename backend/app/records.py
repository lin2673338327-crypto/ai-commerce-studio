"""记录列表 / 详情复用 / 统计入口（`SPEC-02` §7、§8）。"""

from __future__ import annotations

import logging

from psycopg.types.json import Jsonb

from . import auth, db, enums, prompts, uploads
from .errors import ApiError

log = logging.getLogger("app.records")

MAX_PAGE_SIZE = 100


def _page(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, page)
    page_size = max(1, min(MAX_PAGE_SIZE, page_size))
    return page, page_size


_RECORD_SELECT = """
SELECT t.id, t.owner_id, t.mode, t.status, t.total_images, t.success_count, t.fail_count,
       t.submitted_at, t.snapshot,
       u.username AS owner_username,
       (SELECT i.id FROM gen_image i
         WHERE i.task_id = t.id AND i.status = 'succeeded' AND i.storage_key IS NOT NULL
         ORDER BY i.position LIMIT 1) AS thumb_id
FROM gen_task t JOIN app_user u ON u.id = t.owner_id
"""


def _record_item(row: dict, *, with_owner: bool) -> dict:
    snapshot = row["snapshot"] or {}
    product = snapshot.get("productProfile") or {}
    item = {
        "id": str(row["id"]),
        "mode": row["mode"],
        "status": row["status"],
        "total": row["total_images"],
        "succeeded": row["success_count"],
        "failed": row["fail_count"],
        "thumbnailUrl": f"/api/files/{row['thumb_id']}" if row["thumb_id"] else None,
        "productCategory": product.get("category", ""),
        "submittedAt": auth._iso(row["submitted_at"]),
    }
    if with_owner:
        item["ownerId"] = str(row["owner_id"])
        item["ownerUsername"] = row["owner_username"]
    return item


def list_records(
    *,
    owner_id: str | None,
    status: str | None,
    date_from: str | None,
    date_to: str | None,
    page: int,
    page_size: int,
    with_owner: bool = False,
    q: str | None = None,
) -> dict:
    """`owner_id=None` 仅管理员全量使用；普通用户的路由层强制传本人 id（`FR-TASK-010`）。"""
    page, page_size = _page(page, page_size)
    where = ["TRUE"]
    params: dict = {}

    if owner_id is not None:
        where.append("t.owner_id = %(owner_id)s::uuid")
        params["owner_id"] = owner_id
    if status:
        wanted = [s.strip() for s in status.split(",") if s.strip()]
        invalid = [s for s in wanted if s not in enums.TASK_STATUSES]
        if not wanted or invalid:
            # BUG-002：支持逗号分隔多值（?status=queued,running），逐值校验，任一非法才 400
            raise ApiError("E-API-002", {"field": "status", "invalid": ",".join(invalid)})
        where.append("t.status = ANY(%(status)s::text[])")
        params["status"] = list(dict.fromkeys(wanted))
    if date_from:
        where.append("t.submitted_at >= %(from)s::date")
        params["from"] = date_from
    if date_to:
        where.append("t.submitted_at < (%(to)s::date + 1)")
        params["to"] = date_to
    if q:
        where.append("u.username ILIKE '%%' || %(q)s || '%%'")
        params["q"] = q

    clause = " AND ".join(where)
    params["limit"] = page_size
    params["offset"] = (page - 1) * page_size

    rows = db.fetch_all(
        f"""{_RECORD_SELECT} WHERE {clause}
            ORDER BY t.submitted_at DESC, t.id
            LIMIT %(limit)s OFFSET %(offset)s""",
        params,
    )
    total = db.fetch_value(f"SELECT count(*) FROM gen_task t JOIN app_user u ON u.id = t.owner_id WHERE {clause}", params)
    return {
        "items": [_record_item(r, with_owner=with_owner) for r in rows],
        "total": int(total or 0),
        "page": page,
        "pageSize": page_size,
    }


def reuse_to_profile(*, task_id: str, user: dict) -> dict:
    """`FR-TASK-013`：把快照里的商品信息写入**当前用户草稿**，不建任务、不改历史。"""
    row = db.fetch_one("SELECT * FROM gen_task WHERE id = %s", (task_id,))
    if not row or (str(row["owner_id"]) != user["id"] and user.get("role") != enums.ROLE_ADMIN):
        raise ApiError("E-AUTH-403")

    snapshot = row["snapshot"] or {}
    product = snapshot.get("productProfile") or {}
    profile_row = uploads.get_or_create_profile(user["id"], None)

    fields = {
        "category": product.get("category", ""),
        "subject": product.get("subject", ""),
        "colors": list(product.get("colors") or []),
        "material": product.get("material", ""),
        "parts": list(product.get("parts") or []),
        "sellingPoints": list(product.get("selling_points") or product.get("sellingPoints") or []),
        "targetUser": product.get("target_user") or product.get("targetUser") or "",
    }
    field_sources = {key: "manual" for key in fields}
    with db.tx() as cur:
        cur.execute(
            """UPDATE product_profile
               SET category=%s, subject=%s, colors=%s, material=%s, parts=%s,
                   selling_points=%s, target_user=%s, source='manual',
                   field_sources=%s, updated_at=now()
               WHERE id=%s RETURNING id""",
            (
                fields["category"],
                fields["subject"],
                fields["colors"],
                fields["material"],
                fields["parts"],
                fields["sellingPoints"],
                fields["targetUser"],
                Jsonb(field_sources),
                str(profile_row["id"]),
            ),
        )
        cur.fetchone()
    return {"profileId": str(profile_row["id"])}


def recommended_cards(task_id: str, user: dict) -> list[dict]:
    """供工作台回填卡片（`reuse` 的伴随物）：从快照 steps 还原 title/intent/stepCode。"""
    row = db.fetch_one("SELECT owner_id, snapshot FROM gen_task WHERE id = %s", (task_id,))
    if not row or (str(row["owner_id"]) != user["id"] and user.get("role") != enums.ROLE_ADMIN):
        raise ApiError("E-AUTH-403")
    steps = (row["snapshot"] or {}).get("steps") or []
    return [
        {
            "position": step.get("position"),
            "stepCode": step.get("stepCode"),
            "stepName": prompts.STEP_NAME.get(step.get("stepCode")) if step.get("stepCode") else None,
            "title": step.get("title", ""),
            "intent": step.get("intent", ""),
        }
        for step in steps
    ]
