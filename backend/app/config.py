"""环境变量读取 + 启动校验（`11` §7、`FR-SYS-002`）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
load_dotenv(BASE_DIR / ".env")

REQUIRED = ("ARK_API_KEY", "DATABASE_URL", "APP_SESSION_SECRET")


def _str(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _int(name: str, default: int) -> int:
    raw = _str(name)
    return int(raw) if raw else default


def _bool(name: str, default: bool = False) -> bool:
    raw = _str(name).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


class Config:
    # 方舟
    ark_api_key: str = _str("ARK_API_KEY")
    ark_base_url: str = _str("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
    ark_text_model: str = _str("ARK_TEXT_MODEL", "doubao-seed-2-1-lite-260915")
    ark_image_model: str = _str("ARK_IMAGE_MODEL", "doubao-seedream-5-0-flash-260915")
    ark_text_timeout: int = _int("ARK_TEXT_TIMEOUT", 30)
    ark_image_timeout: int = _int("ARK_IMAGE_TIMEOUT", 90)

    # PostgreSQL
    database_url: str = _str("DATABASE_URL")
    db_pool_min: int = _int("DB_POOL_MIN", 2)
    db_pool_max: int = _int("DB_POOL_MAX", 10)

    # MinIO
    minio_endpoint: str = _str("MINIO_ENDPOINT", "http://127.0.0.1:9000")
    minio_access_key: str = _str("MINIO_ACCESS_KEY")
    minio_secret_key: str = _str("MINIO_SECRET_KEY")
    minio_bucket: str = _str("MINIO_BUCKET", "data")
    minio_region: str = _str("MINIO_REGION", "us-east-1")
    minio_secure: bool = _bool("MINIO_SECURE", False)

    # 应用
    app_port: int = _int("APP_PORT", 8000)
    app_session_secret: str = _str("APP_SESSION_SECRET")
    app_session_ttl_days: int = _int("APP_SESSION_TTL_DAYS", 7)
    app_session_max_per_user: int = _int("APP_SESSION_MAX_PER_USER", 5)

    # 种子
    seed_user_password: str = _str("SEED_USER_PASSWORD")

    # 生成参数（T-003/T-004 用，此处只做读取）
    gen_task_concurrency: int = _int("GEN_TASK_CONCURRENCY", 5)
    gen_global_concurrency: int = _int("GEN_GLOBAL_CONCURRENCY", 12)
    gen_text_concurrency: int = _int("GEN_TEXT_CONCURRENCY", 4)
    gen_task_timeout: int = _int("GEN_TASK_TIMEOUT", 300)
    gen_prompt_max_chars: int = _int("GEN_PROMPT_MAX_CHARS", 300)
    gen_persist_retry_window_hours: int = _int("GEN_PERSIST_RETRY_WINDOW_HOURS", 23)
    max_concurrent_tasks_per_user: int = _int("MAX_CONCURRENT_TASKS_PER_USER", 2)

    # 上传
    upload_max_mb: int = _int("UPLOAD_MAX_MB", 10)
    upload_max_count: int = _int("UPLOAD_MAX_COUNT", 10)
    upload_long_edge: int = _int("UPLOAD_LONG_EDGE", 1536)

    # worker（T-004）
    worker_poll_interval: int = _int("WORKER_POLL_INTERVAL", 1)
    worker_heartbeat_timeout: int = _int("WORKER_HEARTBEAT_TIMEOUT", 300)

    log_level: str = _str("LOG_LEVEL", "INFO").upper()

    version: str = "0.1.0"


settings = Config()


def missing_required() -> list[str]:
    return [name for name in REQUIRED if not (os.getenv(name) or "").strip()]


def validate() -> None:
    """启动校验：缺必需变量时打印变量名并以退出码 2 结束（`FR-SYS-002`/`AC-SYS-02`）。"""
    missing = missing_required()
    if missing:
        print("缺少必需环境变量: " + ", ".join(missing), file=sys.stderr)
        raise SystemExit(2)


validate()
