"""建表 + 种子账号（幂等）。入口：cd backend && python -m app.dbinit（SPEC-01 §5）。"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from . import auth, config, db, storage

log = logging.getLogger("app.dbinit")

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"

SEED_USERS = (
    ("admin01", "admin"),
    ("admin02", "admin"),
    ("user01", "user"),
    ("user02", "user"),
)


def create_tables() -> None:
    sql_text = SCHEMA_FILE.read_text(encoding="utf-8")
    db.run_script(sql_text)


def seed_users() -> list[str]:
    """幂等种子：已存在的用户名跳过，**不覆盖已有密码**。"""
    password = config.settings.seed_user_password
    if not password:
        raise SystemExit("缺少必需环境变量: SEED_USER_PASSWORD")
    password_hash = auth.hash_password(password)
    created: list[str] = []
    with db.tx() as cur:
        for username, role in SEED_USERS:
            cur.execute(
                """INSERT INTO app_user (username, password_hash, role)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (username) DO NOTHING
                   RETURNING username""",
                (username, password_hash, role),
            )
            row = cur.fetchone()
            if row:
                created.append(row["username"])
    return created


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 控制台默认 cp936，中文输出会乱码
    logging.basicConfig(level=config.settings.log_level, format="%(levelname)s %(name)s: %(message)s")
    print(f"[dbinit] DATABASE_URL={config.settings.database_url}")
    print("[dbinit] 建表（CREATE TABLE IF NOT EXISTS）…")
    create_tables()
    tables = db.fetch_all(
        """SELECT table_name FROM information_schema.tables
           WHERE table_schema = 'public' ORDER BY table_name"""
    )
    print("[dbinit] public 表: " + ", ".join(t["table_name"] for t in tables))

    print("[dbinit] 种子账号（幂等，不覆盖已有密码）…")
    created = seed_users()
    print("[dbinit] 本次新建: " + (", ".join(created) if created else "(无，均已存在)"))

    rows = db.fetch_all("SELECT username, role, status FROM app_user ORDER BY username")
    for row in rows:
        print(f"[dbinit]   {row['username']}\t{row['role']}\t{row['status']}")

    try:
        bucket = storage.ensure_bucket()
        print(f"[dbinit] MinIO 桶就绪且私有: {bucket}")
    except Exception as exc:  # noqa: BLE001 - MinIO 未起不阻塞建表
        print(f"[dbinit] WARN: MinIO 桶初始化失败（{exc}），建表与种子已完成")

    print("[dbinit] done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
