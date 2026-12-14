"""提示词优化与套图策划（`SPEC-02` §3.2/§3.3、`FR-PROMPT-*`、`FR-GEN-023`）。"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from . import ark, db, enums, prompts
from .errors import ApiError

log = logging.getLogger("app.planning")

PROMPT_RATE_LIMIT = 10
PROMPT_RATE_WINDOW_SECONDS = 60


def now() -> datetime:
    return datetime.now(timezone.utc)


def _minutes_key(moment: datetime) -> str:
    return moment.strftime("%Y%m%d%H%M")


# --------------------------------------------------------------- 限流


def hit_prompt_limit(user_id: str) -> bool:
    """同用户 60s 内 10 次 → True（`FR-PROMPT-011`，计数落 `rate_counter`，不用 Redis）。"""
    scope = f"prompt:{user_id}"
    with db.tx() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (scope,))
        cur.execute(
            """SELECT COALESCE(sum(counter), 0) AS n FROM rate_counter
               WHERE scope = %s AND reset_at IS NOT NULL AND reset_at > now()""",
            (scope,),
        )
        used = int(cur.fetchone()["n"] or 0)
        if used >= PROMPT_RATE_LIMIT:
            return True
        key = _minutes_key(now())
        cur.execute(
            """INSERT INTO rate_counter (scope, window_key, counter, reset_at)
               VALUES (%s, %s, 1, now() + make_interval(secs => %s))
               ON CONFLICT (scope, window_key) DO UPDATE
                 SET counter = CASE WHEN rate_counter.reset_at > now() THEN rate_counter.counter + 1 ELSE 1 END,
                     reset_at = CASE WHEN rate_counter.reset_at > now() THEN rate_counter.reset_at
                                     ELSE now() + make_interval(secs => %s) END""",
            (scope, key, PROMPT_RATE_WINDOW_SECONDS, PROMPT_RATE_WINDOW_SECONDS),
        )
        cur.execute("DELETE FROM rate_counter WHERE scope = %s AND reset_at <= now()", (scope,))
    return False


# ------------------------------------------------------------ 优化记录


def record_optimization(
    *,
    optimization_id: str,
    owner_id: str,
    input_text: str,
    output_text: str | None,
    status: str,
    error_code: str | None = None,
    upstream_raw: str | None = None,
    usage_tokens: int | None = None,
    elapsed_ms: int | None = None,
    task_id: str | None = None,
) -> None:
    db.execute(
        """INSERT INTO prompt_optimization
             (id, owner_id, task_id, input_text, output_text, status, error_code,
              upstream_raw, usage_tokens, elapsed_ms)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            optimization_id,
            owner_id,
            task_id,
            input_text,
            output_text,
            status,
            error_code,
            (upstream_raw or "")[:8000] or None,
            usage_tokens,
            elapsed_ms,
        ),
    )


# --------------------------------------------------------------- 优化


def optimize_prompt(*, owner_id: str, text: str, usage: str, aspect: str, task_id: str | None) -> dict:
    """`P-OPT-v1` + 7 步后处理。一次用户可见调用只写一条 `prompt_optimization`（含失败）。"""
    source = (text or "").strip()
    if not source:
        raise ApiError("E-PROMPT-001")

    if hit_prompt_limit(owner_id):
        raise ApiError("E-PROMPT-004", {"limit": PROMPT_RATE_LIMIT})

    optimization_id = str(uuid.uuid4())
    user_content = prompts.P_OPT_USER.format(user_input=source, usage=usage, aspect=aspect)

    total_ms = 0
    total_tokens: int | None = None
    last_raw = ""
    finished: tuple[str, bool] | None = None
    error_code: str | None = None
    error_detail = ""

    # 最多 2 次：首次不合规时重调一次（`FR-PROMPT-005`）
    for attempt in range(2):
        try:
            result = ark.chat_logged(
                template_id=prompts.P_OPT_V1,
                system=prompts.P_OPT_SYSTEM,
                user_content=user_content,
                task_id=task_id,
                max_attempts=3,
            )
        except ark.ArkError as exc:
            error_code = "E-PROMPT-002"
            error_detail = exc.body or exc.message
            break

        total_ms += result.elapsed_ms
        tokens = (result.usage or {}).get("total_tokens")
        if isinstance(tokens, int):
            total_tokens = (total_tokens or 0) + tokens
        last_raw = result.text or ""

        cleaned, appended = prompts.postprocess_optimized(last_raw, aspect)
        if not prompts.is_meaningful(cleaned):
            error_code = "E-PROMPT-003"
            error_detail = last_raw
            continue
        if len(last_raw.strip()) > prompts.P_OPT_MAX_CHARS and attempt == 0:
            continue  # 超长：重调一次，仍超出则由 postprocess 截断
        finished = (cleaned, appended)
        break

    if finished is None:
        record_optimization(
            optimization_id=optimization_id,
            owner_id=owner_id,
            input_text=source,
            output_text=None,
            status="failed",
            error_code=error_code or "E-PROMPT-002",
            upstream_raw=error_detail or last_raw,
            usage_tokens=total_tokens,
            elapsed_ms=total_ms or None,
            task_id=task_id,
        )
        raise ApiError(error_code or "E-PROMPT-002")

    cleaned, appended = finished
    record_optimization(
        optimization_id=optimization_id,
        owner_id=owner_id,
        input_text=source,
        output_text=cleaned,
        status="succeeded",
        usage_tokens=total_tokens,
        elapsed_ms=total_ms,
        task_id=task_id,
    )
    return {
        "optimizationId": optimization_id,
        "text": cleaned,
        "elapsedMs": total_ms,
        "length": len(cleaned),
        "appendedAspect": appended,
        "usage": {"tokens": total_tokens},
    }


# --------------------------------------------------------------- 策划


def generate_plan(profile: dict) -> tuple[list[dict], bool]:
    """`P-BOOK-v1`：解析失败重试 1 次；仍失败或结构不符 → 内置兜底（HTTP 200，`fallback=true`）。"""
    user_content = prompts.plan_user_message(profile)
    for attempt in range(2):
        try:
            result = ark.chat_logged(
                template_id=prompts.P_BOOK_V1,
                system=prompts.P_BOOK_SYSTEM,
                user_content=user_content,
                max_attempts=3,
            )
        except ark.ArkError as exc:
            code = exc.mapped()[0]
            if code in ("E-GEN-003", "E-GEN-005", "E-GEN-007") and attempt == 0:
                continue
            log.warning("P-BOOK-v1 调用失败，走兜底策划: %s", exc)
            return prompts.fallback_plan(), True

        steps = prompts.normalize_plan(prompts.extract_json_object(result.text))
        if steps:
            return steps, False
        log.warning(
            "P-BOOK-v1 返回结构不合规（attempt %s），原文前 200 字: %s",
            attempt + 1,
            (result.text or "")[:200],
        )

    return prompts.fallback_plan(), True


def public_steps(steps: list[dict]) -> list[dict]:
    return [
        {
            "position": step["position"],
            "stepCode": step["stepCode"],
            "stepName": step["stepName"],
            "title": step["title"],
            "intent": step["intent"],
            "note": step.get("note") or "",
        }
        for step in steps
    ]


def rewrite_intent(prompt_step_title: str, intent: str, limit: int = 40) -> str | None:
    """`07` §5.8 第 3 步：把 intent 回传 `P-BOOK-v1` 要求重写为 ≤40 字（一次）。"""
    user = (
        prompts.plan_user_message({"category": "", "subject": ""})
        + f"\n\n请把下面这一张图的 intent 重写为不超过 {limit} 字，仍输出同样的 5 步 JSON 结构，"
        f"只把 intent 改短，其余不变。当前 title：{prompt_step_title}；当前 intent：{intent}"
    )
    try:
        result = ark.chat_logged(
            template_id=prompts.P_BOOK_V1,
            system=prompts.P_BOOK_SYSTEM,
            user_content=user,
            max_attempts=1,
        )
    except ark.ArkError:
        return None
    steps = prompts.normalize_plan(prompts.extract_json_object(result.text))
    if not steps:
        return None
    for step in steps:
        if step["intent"] and len(step["intent"]) <= limit:
            return step["intent"]
    return None
