"""psycopg3 连接池 + 裸 SQL 助手（`11` §8.3：不上 ORM）。"""

from __future__ import annotations

import threading
from collections import deque
from contextlib import contextmanager
from typing import Any, Iterable, Sequence

import psycopg
from psycopg.rows import dict_row

from . import config

# 可重入：acquire() 在持锁时创建连接，创建失败要回滚 _total，期间不能再抢锁
_LOCK = threading.RLock()


class _Pool:
    """极简连接池：够单个 uvicorn 进程 + 轻量并发用，不引入额外依赖。"""

    def __init__(self, dsn: str, min_size: int, max_size: int) -> None:
        self.dsn = dsn
        self.min_size = max(0, min_size)
        self.max_size = max(1, max_size)
        self._free: deque[psycopg.Connection] = deque()
        self._total = 0
        # 池满时退化出来的临时连接：归还时必须真正关闭，否则 socket 泄漏
        self._overflow: set[int] = set()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self.dsn,
            row_factory=dict_row,
            autocommit=False,
            connect_timeout=5,
        )

    def warmup(self) -> None:
        with _LOCK:
            while self._total < self.min_size:
                try:
                    self._free.append(self._connect())
                except Exception:  # noqa: BLE001 - 预热失败不阻塞启动，请求时再连
                    break
                self._total += 1

    def acquire(self) -> psycopg.Connection:
        with _LOCK:
            if self._free:
                return self._free.pop()
            if self._total < self.max_size:
                self._total += 1
                try:
                    return self._connect()
                except Exception:
                    self._total -= 1
                    raise
        conn = psycopg.connect(self.dsn, row_factory=dict_row, autocommit=False, connect_timeout=5)
        with _LOCK:
            self._overflow.add(id(conn))
        return conn

    def _forget(self, conn: psycopg.Connection) -> None:
        with _LOCK:
            self._overflow.discard(id(conn))
            self._total = max(0, self._total - 1)

    def release(self, conn: psycopg.Connection) -> None:
        if conn.closed:
            self._forget(conn)
            return
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - 归还时的清理失败不影响调用方
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            self._forget(conn)
            return
        with _LOCK:
            if id(conn) not in self._overflow and len(self._free) < self.max_size:
                self._free.append(conn)
                return
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
        self._forget(conn)


_pool: _Pool | None = None


def pool() -> _Pool:
    global _pool
    if _pool is None:
        _pool = _Pool(config.settings.database_url, config.settings.db_pool_min, config.settings.db_pool_max)
        _pool.warmup()
    return _pool


@contextmanager
def tx():
    """事务上下文：正常提交，异常回滚。yield 一个 `dict_row` 游标。"""
    conn = pool().acquire()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        pool().release(conn)


def fetch_all(sql: str, params: Sequence[Any] | dict | None = None) -> list[dict]:
    with tx() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def fetch_one(sql: str, params: Sequence[Any] | dict | None = None) -> dict | None:
    with tx() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def fetch_value(sql: str, params: Sequence[Any] | dict | None = None) -> Any:
    row = fetch_one(sql, params)
    if not row:
        return None
    return next(iter(row.values()))


def execute(sql: str, params: Sequence[Any] | dict | None = None) -> int:
    with tx() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def execute_many(sql: str, seq: Iterable[Sequence[Any]]) -> None:
    with tx() as cur:
        cur.executemany(sql, list(seq))


def ping() -> bool:
    try:
        with tx() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True
    except Exception:  # noqa: BLE001
        return False


def close() -> None:
    """进程退出/重载时关掉池里的空闲连接，避免 PG 侧连接堆积。"""
    global _pool
    if _pool is None:
        return
    with _LOCK:
        idle = list(_pool._free)
        _pool._free.clear()
        _pool._total = 0
        _pool._overflow.clear()
    for conn in idle:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def run_script(sql_text: str) -> None:
    """执行多语句脚本（DDL）。用 ClientCursor 走 simple query 协议。"""
    conn = psycopg.connect(config.settings.database_url, autocommit=True, connect_timeout=5)
    try:
        from psycopg import ClientCursor

        with ClientCursor(conn) as cur:
            cur.execute(sql_text)
    finally:
        conn.close()
