"""FastAPI 入口：路由注册、中间件、统一错误信封（SPEC-01 §3.2、§8.1）。"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import admin_api, config, db, routes, storage
from .errors import ApiError, envelope

logging.basicConfig(
    level=config.settings.log_level,
    format="%(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 配置校验已在 import 时（config.validate）完成；这里再做一次 DB/对象存储预热，
    # 失败只记 WARN，由 /health 暴露，不阻塞启动。
    try:
        ok = db.ping()
        log.info("db ready=%s", ok)
    except Exception as exc:  # noqa: BLE001
        log.warning("db warmup failed: %s", exc)
    try:
        bucket = storage.ensure_bucket()
        log.info("storage ready bucket=%s", bucket)
    except Exception as exc:  # noqa: BLE001
        log.warning("storage init failed: %s", exc)
    yield
    db.close()


app = FastAPI(title="AI 生图应用后端", version=config.settings.version, lifespan=lifespan)


def _trace_id(request: Request) -> str:
    tid = getattr(request.state, "trace_id", None)
    if not tid:
        tid = uuid.uuid4().hex[:16]
        request.state.trace_id = tid
    return tid


@app.middleware("http")
async def trace_middleware(request: Request, call_next):
    request.state.trace_id = uuid.uuid4().hex[:16]
    response = await call_next(request)
    response.headers["X-Trace-Id"] = request.state.trace_id
    # 204/304 不允许带响应体；Starlette 在同一个 Resolve 类里可能兜底渲染 "null"，这里直接压掉
    if response.status_code in (204, 304):
        response.body = b""
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    spec = exc.spec
    body = envelope(exc.code, _trace_id(request), exc.vars)
    return JSONResponse(body, status_code=spec.http, headers={"X-Trace-Id": _trace_id(request)})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    first = (exc.errors() or [{}])[0]
    field = ".".join(str(p) for p in first.get("loc", []) if p not in ("body", "query"))
    body = envelope("E-API-002", _trace_id(request), {"field": field or "request"})
    return JSONResponse(body, status_code=400, headers={"X-Trace-Id": _trace_id(request)})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("unhandled error: %s", exc)
    body = envelope("E-SYS-003", _trace_id(request), {})
    return JSONResponse(body, status_code=500, headers={"X-Trace-Id": _trace_id(request)})


app.include_router(routes.router)
app.include_router(admin_api.admin_router)
app.include_router(admin_api.system_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=config.settings.app_port, reload=False)
