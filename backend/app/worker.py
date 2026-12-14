"""生图 worker：`python -m app.worker`（`SPEC-02` §5）。

- 领取：`FOR UPDATE SKIP LOCKED`，与取消在 `status='queued'` 上做条件更新，二者互斥（`C-API-02`）。
- 状态机：queued → generating → uploading → succeeded；失败分 failed / persist_failed。
- 任务状态只经 `tasks.recompute_task_status()` 写入（`C-API-08`）。
- 心跳 10s；超过 `WORKER_HEARTBEAT_TIMEOUT` 的 running 任务回退 queued，其下 generating/uploading 图一并回退（`C-API-09`）。
"""

from __future__ import annotations

import asyncio
import io
import logging
import tempfile
import time
from datetime import datetime, timezone

from botocore.exceptions import ClientError

from . import ark, config, db, enums, storage, tasks
from .config import settings

log = logging.getLogger("app.worker")

IMAGE_TIMEOUT_SECONDS = 90
TASK_TIMEOUT_SECONDS = settings.gen_task_timeout
HEARTBEAT_INTERVAL = 10
PERSIST_RETRY_DELAYS = (1, 3)
RATE_LIMITED_CONCURRENCY = 2  # 遇到 429 后任务内降到 2 路（SPEC-02 §5.2）
# 全局出图并发（跨任务，`GEN_GLOBAL_CONCURRENCY`=12）；单进程 worker 内等价于 advisory 计数
GLOBAL_SEMAPHORE: asyncio.Semaphore | None = None


def global_semaphore() -> asyncio.Semaphore:
    global GLOBAL_SEMAPHORE
    if GLOBAL_SEMAPHORE is None:
        GLOBAL_SEMAPHORE = asyncio.Semaphore(settings.gen_global_concurrency)
    return GLOBAL_SEMAPHORE


class TaskGate:
    """任务内并发门。初始 `GEN_TASK_CONCURRENCY`(5)；命中 429 后收紧到 2 并保持。

    用独立门而不是改 `asyncio.Semaphore._value`：后者会破坏 release 的计数，
    已进入的协程退出时把 value 抬高，收紧即告失效。
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._active = 0
        self._cond = asyncio.Condition()

    @property
    def limit(self) -> int:
        return self._limit

    async def shrink_to(self, limit: int) -> None:
        async with self._cond:
            if limit < self._limit:
                self._limit = limit
                self._cond.notify_all()

    async def __aenter__(self) -> "TaskGate":
        async with self._cond:
            while self._active >= self._limit:
                await self._cond.wait()
            self._active += 1
        return self

    async def __aexit__(self, *exc_info) -> None:
        async with self._cond:
            self._active -= 1
            self._cond.notify()


def now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------- 领取


CLAIM_SQL = """
UPDATE gen_task SET
  status='running', started_at=COALESCE(started_at, now()), heartbeat_at=now(), updated_at=now()
WHERE id = (
  SELECT t.id FROM gen_task t
   WHERE t.status='queued'
     AND (SELECT count(*) FROM gen_task t2
           WHERE t2.owner_id = t.owner_id AND t2.status IN ('queued','running')) > 0
   ORDER BY t.submitted_at
   FOR UPDATE SKIP LOCKED
   LIMIT 1
)
RETURNING *;
"""


def claim_one() -> dict | None:
    with db.tx() as cur:
        cur.execute(CLAIM_SQL)
        task = cur.fetchone()
        if not task:
            return None
        # 领取后把该任务下 queued 图置 generating（persist 专用图除外，它们只需转存）
        cur.execute(
            """UPDATE gen_image SET status='generating'
               WHERE task_id=%s AND status='queued' AND pending_action IS DISTINCT FROM 'persist'""",
            (task["id"],),
        )
        # persist 图直接进入 uploading，不调方舟
        cur.execute(
            """UPDATE gen_image SET status='uploading'
               WHERE task_id=%s AND status='queued' AND pending_action = 'persist'""",
            (task["id"],),
        )
        tasks.recompute_task_status(cur, task["id"])
        log.info("claimed task %s (images -> generating)", task["id"])
        return task


# ------------------------------------------------------------- 心跳


async def heartbeat(task_id: str, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_INTERVAL)
            return
        except asyncio.TimeoutError:
            pass
        try:
            db.execute("UPDATE gen_task SET heartbeat_at=now(), updated_at=now() WHERE id=%s", (task_id,))
        except Exception as exc:  # noqa: BLE001
            log.warning("heartbeat failed for %s: %s", task_id, exc)


# ------------------------------------------------------------- 回退


RECOVER_SQL_STUCK = """
SELECT id FROM gen_task
 WHERE status='running'
   AND heartbeat_at IS NOT NULL
   AND heartbeat_at < now() - make_interval(secs => %s)
 FOR UPDATE SKIP LOCKED
"""


def recover_stuck_tasks() -> int:
    """心跳超时的 running 任务回退 queued，其下 generating/uploading 图回退 queued（`C-API-09`）。"""
    recovered = 0
    with db.tx() as cur:
        cur.execute(RECOVER_SQL_STUCK, (settings.worker_heartbeat_timeout,))
        stuck = cur.fetchall()
        for row in stuck:
            task_id = row["id"]
            cur.execute(
                """UPDATE gen_image SET status='queued',
                     pending_action=CASE WHEN status='uploading' AND ark_temp_url IS NOT NULL
                                         THEN 'persist' ELSE pending_action END
                   WHERE task_id=%s AND status IN ('generating','uploading')""",
                (task_id,),
            )
            cur.execute("UPDATE gen_task SET heartbeat_at=now(), updated_at=now() WHERE id=%s", (task_id,))
            tasks.recompute_task_status(cur, task_id)
            recovered += 1
            log.warning("recovered stuck task %s -> queued (images rolled back)", task_id)
    return recovered


# ------------------------------------------------------------- 单图执行


def _set_image_status(image_id: str, status: str, **fields) -> None:
    sets = ["status = %s"]
    params: list = [status]
    for key, value in fields.items():
        sets.append(f"{key} = %s")
        params.append(value)
    params.append(image_id)
    db.execute(f"UPDATE gen_image SET {', '.join(sets)} WHERE id = %s", params)


def _finish_image_failure(task_id: str, image_id: str, *, stage: str, code: str, raw: str) -> None:
    with db.tx() as cur:
        cur.execute(
            """UPDATE gen_image
               SET status=%s, failure_stage=%s, error_code=%s, upstream_raw=%s, finished_at=now()
               WHERE id=%s""",
            ("persist_failed" if stage=="persist" else "failed", stage, code, raw[:4000], image_id),
        )
        tasks.recompute_task_status(cur, task_id)


async def run_image(
    task: dict,
    image: dict,
    images_b64: list[str],
    gate: "TaskGate",
    global_sem: asyncio.Semaphore,
) -> None:
    snapshot = task["snapshot"] or {}
    size = snapshot.get("size") or {}
    size_str = f"{size.get('width', 1024)}x{size.get('height', 1024)}"
    output_format = task["output_format"]
    task_id = str(task["id"])
    image_id = str(image["id"])

    loop = asyncio.get_running_loop()
    started = time.perf_counter()
    latest = db.fetch_one("SELECT * FROM gen_image WHERE id = %s", (image_id,)) or image
    image = latest

    async with global_sem, gate:
        if image.get("pending_action") == "persist":
            if not image.get("ark_temp_url") or not tasks._within_persist_window(image.get("generated_at")):
                _finish_image_failure(task_id, image_id, stage="persist", code="E-GEN-008",
                                      raw="临时地址已失效或缺少签发时间，请确认后重新生成")
                return
            # 只重做转存：不调方舟、不写 llm_call_log（AC-GEN-38）
            ok = await loop.run_in_executor(None, lambda: _persist(task_id, image_id, image["ark_temp_url"], output_format))
            if ok:
                db.execute("UPDATE gen_image SET pending_action=NULL WHERE id=%s", (image_id,))
                log.info("image %s persist retried -> succeeded", image_id)
            else:
                log.warning("image %s persist retry failed", image_id)
            return
        # 1) 调方舟出图（同步 httpx，放线程池）
        try:
            def on_rate_limited(hits: int) -> None:
                # 429：任务内降到 2 路（只收紧不放松），退避由 ark 内部 2s/4s/8s 完成
                if gate.limit > RATE_LIMITED_CONCURRENCY:
                    log.warning("rate limited (hit %s): shrink task concurrency to %s", hits, RATE_LIMITED_CONCURRENCY)
                    asyncio.run_coroutine_threadsafe(gate.shrink_to(RATE_LIMITED_CONCURRENCY), loop)

            result = await loop.run_in_executor(
                None,
                lambda: ark.generate_image_logged(
                    prompt=image["prompt"],
                    images_b64=images_b64,
                    size=size_str,
                    output_format=output_format,
                    image_id=image_id,
                    task_id=task_id,
                    max_attempts=3,
                    on_rate_limited=on_rate_limited,
                ),
            )
        except ark.ArkError as exc:
            code = getattr(exc, "business_code", None) or exc.mapped()[0]
            log.warning("image %s generate failed: %s -> %s", image_id, exc, code)
            await loop.run_in_executor(
                None,
                lambda: _finish_image_failure(task_id, image_id, stage="generate", code=code, raw=str(exc)),
            )
            return

        temp_url = result.text or ""
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        # 2) 进入 uploading，开始转存
        _set_image_status(image_id, enums.IMAGE_UPLOADING, ark_temp_url=temp_url, generated_at=tasks.now(), pending_action="persist", elapsed_ms=elapsed_ms)
        await loop.run_in_executor(None, lambda: _recompute(task_id))

        ok = await loop.run_in_executor(None, lambda: _persist(task_id, image_id, temp_url, output_format))
        if ok:
            log.info("image %s succeeded (%sms)", image_id, elapsed_ms)
        else:
            log.warning("image %s persist_failed", image_id)


def _recompute(task_id: str) -> None:
    with db.tx() as cur:
        tasks.recompute_task_status(cur, task_id)


def _probe_dimensions(head: bytes) -> tuple[int | None, int | None]:
    """解析真实宽高：先走方舟客户端的文件头快解析，失败再用 Pillow 解码头（不载入像素）。

    SPEC-01 §4.2 要求 succeeded 行 width/height 非空，所以这里宁可抛错也不返回空值。
    """
    info = ark.sniff_image(head)
    if info.get("width") and info.get("height"):
        return int(info["width"]), int(info["height"])
    try:
        from PIL import Image as _Image

        with _Image.open(io.BytesIO(head)) as probe:
            return int(probe.size[0]), int(probe.size[1])
    except Exception:  # noqa: BLE001
        return None, None


def _persist(task_id: str, image_id: str, temp_url: str, output_format: str) -> bool:
    """下载 → 流式写 MinIO → 读回首部校验 → 同事务置 succeeded（`C-STO-01`）。失败置 persist_failed。"""
    key = storage.gen_object_key(task_id, image_id, output_format)
    content_type = "image/png" if output_format == "png" else "image/jpeg"

    last_error = ""
    for attempt, delay in enumerate((0,) + PERSIST_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            with tempfile.TemporaryFile() as tmp:
                ark.download_to_file(temp_url, tmp)
                tmp.seek(0)
                head = tmp.read(512 * 1024)  # 只为解析真实宽高（SOF 段可能在 EXIF 之后，64KB 不够）
                tmp.seek(0)
                storage.put_file(key, tmp, content_type)
            # 读回对象确认可读，并取真实字节数（C-STO-01：先落对象再写行）
            body, _ct, size_bytes = storage.get_object(key)
            body.close()
            width, height = _probe_dimensions(head)
            if not width or not height:
                # SPEC-01 §4.2：succeeded 必须有真实宽高，解析不出就当转存失败，不允许写空值
                raise RuntimeError("无法从对象头解析宽高")
            with db.tx() as cur:
                cur.execute(
                    """UPDATE gen_image
                       SET status='succeeded', storage_key=%s, width=%s, height=%s, size_bytes=%s,
                           failure_stage=NULL, error_code=NULL, pending_action=NULL, finished_at=now()
                       WHERE id=%s""",
                    (key, width, height, size_bytes, image_id),
                )
                tasks.recompute_task_status(cur, task_id)
            return True
        except Exception as exc:  # noqa: BLE001 - 任何转存异常都算 persist_failed
            last_error = str(exc)[:400]
            log.warning("persist attempt %s failed for %s: %s", attempt + 1, image_id, exc)

    with db.tx() as cur:
        cur.execute(
            """UPDATE gen_image
               SET status='persist_failed', failure_stage='persist', error_code='E-GEN-008',
                   upstream_raw=%s, ark_temp_url=%s, finished_at=now()
               WHERE id=%s""",
            (last_error, temp_url, image_id),
        )
        tasks.recompute_task_status(cur, task_id)
    return False


# ------------------------------------------------------------- 任务执行


async def process_task(task: dict) -> None:
    task_id = str(task["id"])
    snapshot = task["snapshot"] or {}
    image_ids = snapshot.get("referenceImageIds") or []
    # 只处理仍在流程中的图：已 succeeded/failed/cancelled 的图不得被重跑（单张重试只重跑该张）
    task_image_rows = [
        row
        for row in tasks.task_images(task_id)
        if row["status"] in (enums.IMAGE_QUEUED, enums.IMAGE_GENERATING, enums.IMAGE_UPLOADING)
    ]
    if not task_image_rows:
        with db.tx() as cur:
            tasks.recompute_task_status(cur, task_id)
        return

    # 参考图只读一次、转 base64 一次（5 次调用完全一致，C-ARK-01）
    loop = asyncio.get_running_loop()
    needs_generation = [r for r in task_image_rows if r.get("pending_action") != "persist"]
    images_b64 = []
    try:
        if needs_generation:
            rows = tasks.load_reference_rows(image_ids)
            images_b64 = await loop.run_in_executor(None, lambda: ark_images_b64(rows))
    except Exception as exc:  # noqa: BLE001
        code = _classify_load_error(exc)
        log.error("failed to load reference images for %s: [%s] %s", task_id, code, exc)
        with db.tx() as cur:
            for row in needs_generation:
                cur.execute(
                    """UPDATE gen_image SET status='failed', failure_stage='read_image',
                              error_code=%s, upstream_raw=%s, finished_at=now()
                       WHERE id=%s AND status IN ('queued','generating')""",
                    (code, str(exc)[:400], row["id"]),
                )
            tasks.recompute_task_status(cur, task_id)
        task_image_rows = [r for r in task_image_rows if r.get("pending_action") == "persist"]
        if not task_image_rows:
            return

    # 任务内 ≤ GEN_TASK_CONCURRENCY(5)、全局 ≤ GEN_GLOBAL_CONCURRENCY(12)
    gate = TaskGate(settings.gen_task_concurrency)
    global_sem = global_semaphore()

    coros = [run_image(task, row, images_b64, gate, global_sem) for row in task_image_rows]
    stop = asyncio.Event()
    hb = asyncio.create_task(heartbeat(task_id, stop))
    try:
        await asyncio.wait_for(asyncio.gather(*coros, return_exceptions=True), timeout=TASK_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        log.error("task %s exceeded %ss timeout", task_id, TASK_TIMEOUT_SECONDS)
        with db.tx() as cur:
            cur.execute(
                """UPDATE gen_image
                   SET status=CASE WHEN status='uploading' THEN 'persist_failed' ELSE 'failed' END,
                       failure_stage=CASE WHEN status='uploading' THEN 'persist' ELSE 'generate' END,
                       error_code=CASE WHEN status='uploading' THEN 'E-GEN-008' ELSE 'E-GEN-007' END, finished_at=now()
                   WHERE task_id=%s AND status IN ('queued','generating','uploading')""",
                (task_id,),
            )
            tasks.recompute_task_status(cur, task_id)
    finally:
        stop.set()
        await hb


def ark_images_b64(rows: list[dict]) -> list[str]:
    out = []
    for row in rows:
        body, _ct, _len = storage.get_object(row["object_key"])
        out.append(ark.file_to_jpeg_base64(body.read()))
    return out


# 读参考图阶段的异常分类（BUG-005）：连接/超时/5xx 属基础设施，对象真缺失才是参考图问题
_REFERENCE_MISSING_CODES = ("NoSuchKey", "NoSuchBucket")


def _classify_load_error(exc: BaseException) -> str:
    """返回落库用的 error_code：`E-GEN-001` 参考图缺失；其余一律 `E-SYS-001` 存储不可用。

    宁可误报存储，不误报参考图——只有明确的 NoSuchKey/NoSuchBucket 才算参考图坏了。
    """
    if isinstance(exc, ClientError):
        code = (exc.response or {}).get("Error", {}).get("Code", "")
        return "E-GEN-001" if code in _REFERENCE_MISSING_CODES else "E-SYS-001"
    return "E-SYS-001"


# ------------------------------------------------------------- 主循环


async def main_loop() -> None:
    log.info(
        "worker started: task_concurrency=%s global_concurrency=%s poll=%ss heartbeat_timeout=%ss",
        settings.gen_task_concurrency,
        settings.gen_global_concurrency,
        settings.worker_poll_interval,
        settings.worker_heartbeat_timeout,
    )
    tasks_running: set[asyncio.Task] = set()
    last_recover = 0.0
    while True:
        # 心跳超时回退（每 30s 最多扫一次）
        if time.monotonic() - last_recover > 30:
            last_recover = time.monotonic()
            try:
                recovered = recover_stuck_tasks()
                if recovered:
                    log.warning("recovered %s stuck task(s)", recovered)
            except Exception as exc:  # noqa: BLE001
                log.warning("recover failed: %s", exc)

        try:
            task_row = claim_one()
        except Exception as exc:  # noqa: BLE001
            log.warning("claim failed: %s", exc)
            task_row = None

        if task_row is None:
            await asyncio.sleep(settings.worker_poll_interval)
            continue

        job = asyncio.create_task(process_task(task_row))
        tasks_running.add(job)
        job.add_done_callback(tasks_running.discard)
        # 单进程内同时最多跑 1 个任务（任务内 5 路；全局 12 路由 semaphore 控制）
        while tasks_running:
            await asyncio.sleep(0.2)


def main() -> int:
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main_loop())
    except KeyboardInterrupt:
        log.info("worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
