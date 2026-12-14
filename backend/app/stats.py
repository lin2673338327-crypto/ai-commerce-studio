"""统计聚合的唯一实现（`SPEC-02` §8、`03` §5 口径）。

`owner_id=None` 表示全局。两端口径必须同源（`C-STAT-01`），所以只有这一份 SQL。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import db, enums
from .errors import ApiError

MAX_RANGE_DAYS = 90
GRANULARITIES = ("day", "week", "month")

_BUCKET_SQL = {
    "day": "to_char(t.submitted_at AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD')",
    "week": "to_char(date_trunc('week', t.submitted_at AT TIME ZONE 'Asia/Shanghai'), 'YYYY-MM-DD')",
    "month": "to_char(date_trunc('month', t.submitted_at AT TIME ZONE 'Asia/Shanghai'), 'YYYY-MM')",
}

# 口径（03 §5）：
# - 任务数按 gen_task.submitted_at 归属；张数按图计
# - 成功= succeeded；失败= failed + persist_failed；cancelled 图既不算成功也不算失败
# - 重试产生的图仍挂在原任务上，故自然按原任务提交时间归属（C-STAT-03）
_OWNER_FILTER = "AND (%(owner_id)s::uuid IS NULL OR t.owner_id = %(owner_id)s::uuid)"


def _window(date_from: str | None, date_to: str | None) -> tuple[date, date]:
    today = datetime.now(timezone(timedelta(hours=8))).date()
    end = _parse_date(date_to) or today
    start = _parse_date(date_from) or (end - timedelta(days=6))
    if start > end:
        raise ApiError("E-API-002", {"field": "from", "reason": "after_to"})
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ApiError("E-API-002", {"maxDays": MAX_RANGE_DAYS})
    return start, end


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ApiError("E-API-002", {"field": "from/to", "reason": "format"}) from None


def aggregate(
    owner_id: str | None,
    date_from: str | None,
    date_to: str | None,
    granularity: str = "day",
) -> dict:
    """唯一一份统计聚合。所有统计接口都必须调它。"""
    if granularity not in GRANULARITIES:
        raise ApiError("E-API-002", {"field": "granularity"})
    start, end = _window(date_from, date_to)
    params = {
        "owner_id": owner_id,
        "from": datetime.combine(start, datetime.min.time()).replace(tzinfo=timezone(timedelta(hours=8))),
        "to": datetime.combine(end + timedelta(days=1), datetime.min.time()).replace(tzinfo=timezone(timedelta(hours=8))),
    }

    metrics = db.fetch_one(
        f"""
        SELECT
          (SELECT count(*) FROM gen_task t
            WHERE t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}) AS task_count,
          (SELECT count(DISTINCT t.owner_id) FROM gen_task t
            WHERE t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}) AS active_users,
          count(*) FILTER (WHERE i.status = 'succeeded') AS success_count,
          count(*) FILTER (WHERE i.status IN ('failed','persist_failed')) AS fail_count,
          count(*) FILTER (WHERE i.status = 'succeeded') AS image_count,
          avg(i.elapsed_ms) FILTER (WHERE i.status = 'succeeded') AS avg_ms
        FROM gen_image i JOIN gen_task t ON t.id = i.task_id
        WHERE t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}
        """,
        params,
    )

    success = int(metrics["success_count"] or 0)
    fail = int(metrics["fail_count"] or 0)
    denominator = success + fail
    success_rate = round(success * 100.0 / denominator, 1) if denominator else None
    avg_seconds = round(float(metrics["avg_ms"]) / 1000.0, 1) if metrics["avg_ms"] is not None else None

    bucket = _BUCKET_SQL[granularity]
    trend_rows = db.fetch_all(
        f"""
        SELECT {bucket} AS bucket,
               count(DISTINCT t.id) AS task_count,
               count(*) FILTER (WHERE i.status = 'succeeded') AS image_count,
               count(*) FILTER (WHERE i.status = 'succeeded') AS success_count,
               count(*) FILTER (WHERE i.status IN ('failed','persist_failed')) AS fail_count
        FROM gen_image i JOIN gen_task t ON t.id = i.task_id
        WHERE t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}
        GROUP BY 1 ORDER BY 1
        """,
        params,
    )
    # 没有图片的任务也要出现在趋势里（任务数是独立口径）
    task_only = db.fetch_all(
        f"""
        SELECT {bucket} AS bucket, count(*) AS n
        FROM gen_task t
        WHERE t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}
          AND NOT EXISTS (SELECT 1 FROM gen_image i WHERE i.task_id = t.id)
        GROUP BY 1
        """,
        params,
    )
    extra = {row["bucket"]: int(row["n"]) for row in task_only}
    trend = [
        {
            "bucket": row["bucket"],
            "taskCount": int(row["task_count"]) + extra.pop(row["bucket"], 0),
            "imageCount": int(row["image_count"]),
            "successCount": int(row["success_count"]),
            "failCount": int(row["fail_count"]),
        }
        for row in trend_rows
    ]
    for bkt, n in extra.items():
        trend.append({"bucket": bkt, "taskCount": n, "imageCount": 0, "successCount": 0, "failCount": 0})
    trend.sort(key=lambda item: item["bucket"])

    failures = db.fetch_all(
        f"""
        SELECT i.error_code, count(*) AS count
        FROM gen_image i JOIN gen_task t ON t.id = i.task_id
        WHERE i.status IN ('failed','persist_failed') AND i.error_code IS NOT NULL
          AND t.submitted_at >= %(from)s AND t.submitted_at < %(to)s {_OWNER_FILTER}
        GROUP BY 1 ORDER BY count DESC, 1
        """,
        params,
    )
    from .errors import ERRORS

    return {
        "range": {"from": start.isoformat(), "to": end.isoformat(), "granularity": granularity},
        "metrics": {
            "taskCount": int(metrics["task_count"] or 0),
            "imageCount": success,  # 出图张数 = succeeded 张数（03 §5）
            "successCount": success,
            "failCount": fail,
            "successRate": success_rate,
            "avgSeconds": avg_seconds,
            "activeUsers": int(metrics["active_users"] or 0),
        },
        "trend": trend,
        "failures": [
            {
                "errorCode": row["error_code"],
                "textId": (ERRORS.get(row["error_code"]).text_id if ERRORS.get(row["error_code"]) else None),
                "count": int(row["count"]),
            }
            for row in failures
        ],
    }
