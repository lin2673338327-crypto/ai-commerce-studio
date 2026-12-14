"""方舟（Volcengine Ark）客户端（`SPEC-02` §0）。

逻辑源自已验证的 `ark_model_smoke_test/scripts/ark_client.py`：错误体解析兼容三种结构、
超时/网络/TLS 区分、`ArkError` 四字段、`sniff_image` 文件头判格式。改动只有两处（SPEC-02 允许）：
- `urllib` → `httpx.Client`（连接池 + 显式超时）；
- 新增 `llm_call_log` 落库与 `request_body` 脱敏（`FR-SYS-010`、`AC-AUTH-05`）。

本模块不发业务层错误码，只抛 `ArkError` + 返回映射后的 `(error_code, retryable)`，由调用方决定是否重试。
"""

from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from psycopg.types.json import Jsonb

from . import config, db, enums

log = logging.getLogger("app.ark")

USER_AGENT = "ai-image-app/0.1 (+httpx)"

# `03` §3.7 上游方舟错误码 → 本系统错误码（retryable 表示是否自动重试）
ARK_CODE_MAP: dict[str, tuple[str, bool]] = {
    "AuthenticationError": ("E-GEN-009", False),
    "AccessDenied": ("E-GEN-009", False),
    "ModelNotOpen": ("E-GEN-009", False),
    "InvalidEndpointOrModel.NotFound": ("E-GEN-009", False),
    "InvalidParameter": ("E-GEN-002", False),
    "QuotaExceeded": ("E-GEN-004", False),
    "RateLimitExceeded": ("E-GEN-003", True),
    "InternalServiceError": ("E-GEN-005", True),
}

# 只有这两个「网络层」错误码值得重试（C-ARK-08）
RETRYABLE_CODES = ("E-GEN-003", "E-GEN-005")

# 各模板 temperature（`07` §1，写死在模板定义里，不靠记忆）
TEMPERATURE = {
    "P-OPT-v1": 0.3,
    "P-EXTRACT-v1": 0.1,
    "P-BOOK-v1": 0.4,
}
MAX_TOKENS = {
    "P-OPT-v1": 1200,
    "P-EXTRACT-v1": 1200,
    "P-BOOK-v1": 1200,
}


class ArkError(Exception):
    """调用方舟接口失败时抛出，携带 HTTP 状态码与接口返回的错误码（字段与原实现一致）。"""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
        body: str | None = None,
        kind: str = "http",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.request_id = request_id
        self.body = body
        # http | network | timeout
        self.kind = kind

    def as_dict(self) -> dict:
        return {
            "http_status": self.status,
            "code": self.code,
            "message": self.message,
            "request_id": self.request_id,
            "body": (self.body or "")[:2000],
        }

    def __str__(self) -> str:
        bits = []
        if self.status is not None:
            bits.append(f"HTTP {self.status}")
        if self.code:
            bits.append(str(self.code))
        bits.append(self.message)
        return " / ".join(bits)

    def mapped(self) -> tuple[str, bool]:
        """映射到本系统错误码与是否可重试（`03` §3.7 + C-ARK-08）。"""
        if self.kind == "timeout":
            return "E-GEN-007", True
        if self.kind == "network":
            return "E-GEN-009", False
        if self.code and self.code in ARK_CODE_MAP:
            return ARK_CODE_MAP[self.code]
        return "E-GEN-009", False


# ------------------------------------------------------------------ 客户端


class ArkClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "",
        timeout: float = 120.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ArkError("缺少 API Key")
        self.api_key = api_key.strip()
        self.base_url = (base_url or config.settings.ark_base_url).rstrip("/")
        self.timeout = timeout
        self.extra_headers = dict(extra_headers or {})
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            follow_redirects=False,
        )

    def close(self) -> None:
        self._client.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "X-Request-Id": str(uuid.uuid4()),
        }
        headers.update(self.extra_headers)
        return headers

    def _post(self, path: str, payload: dict, *, timeout: float | None = None) -> tuple[dict, dict, int]:
        """POST 并返回 (响应 JSON, 响应头, HTTP 状态码)。失败统一抛 ArkError。"""
        url = self.base_url + path
        try:
            resp = self._client.post(
                url,
                content=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=self._headers(),
                timeout=timeout or self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise ArkError(f"请求超时（{timeout or self.timeout:.0f}s）：{exc}", kind="timeout") from None
        except httpx.HTTPError as exc:
            raise ArkError(f"网络不可达：{exc}", body=str(exc)[:500], kind="network") from None

        raw = resp.text
        if resp.status_code >= 400:
            code, message = _parse_error_body(raw)
            raise ArkError(
                message or f"HTTP {resp.status_code}",
                status=resp.status_code,
                code=code,
                request_id=resp.headers.get("X-Request-Id"),
                body=raw,
            )
        return _loads(raw, "接口"), dict(resp.headers), resp.status_code

    # -------------------------------------------------------------- 文本对话

    def chat(self, payload: dict, *, timeout: float | None = None) -> dict:
        data, _headers, _status = self._post("/chat/completions", payload, timeout=timeout)
        return data

    # -------------------------------------------------------------- 图片生成

    def generate_image(self, payload: dict, *, timeout: float | None = None) -> dict:
        data, _headers, _status = self._post("/images/generations", payload, timeout=timeout)
        return data

    # ------------------------------------------------------------------ 下载

    def download(self, url: str, timeout: float = 60.0) -> bytes:
        """下载产物（预签名 URL，不带鉴权头）。T-004 会换成 stream 直写 MinIO。"""
        try:
            resp = self._client.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        except httpx.TimeoutException:
            raise ArkError(f"下载产物超时（{timeout:.0f}s）", kind="timeout") from None
        except httpx.HTTPError as exc:
            raise ArkError(f"下载产物失败：{exc}", kind="network") from None
        if resp.status_code >= 400:
            raise ArkError(f"下载产物失败：HTTP {resp.status_code}", status=resp.status_code)
        return resp.content


_CLIENT: ArkClient | None = None


def client() -> ArkClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = ArkClient(config.settings.ark_api_key, timeout=config.settings.ark_text_timeout)
    return _CLIENT


# ------------------------------------------------------------ 带日志的调用


@dataclass
class CallResult:
    data: dict
    text: str = ""
    usage: dict = field(default_factory=dict)
    model: str = ""
    elapsed_ms: int = 0
    attempts: int = 1


def _text_messages_payload(template_id: str, system: str, user_content) -> dict:
    """所有文生文请求体的唯一构造点：`thinking.type=disabled` 必须显式传（C-ARK-07）。"""
    return {
        "model": config.settings.ark_text_model,
        "temperature": TEMPERATURE.get(template_id, 0.3),
        "thinking": {"type": "disabled"},
        "max_tokens": MAX_TOKENS.get(template_id, 1200),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
    }


def redact_request_body(payload: dict) -> dict:
    """落库前脱敏：删 Authorization、把 data:image/...;base64 换成占位符（AC-AUTH-05）。"""
    import re

    dumped = json.dumps(payload, ensure_ascii=False)
    dumped = re.sub(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+", "data:image/<redacted>;base64,<redacted>", dumped)
    safe = json.loads(dumped)

    def _strip(node):
        if isinstance(node, dict):
            return {
                k: ("<redacted>" if k.lower() in ("authorization", "api_key", "password") else _strip(v))
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [_strip(v) for v in node]
        return node

    return _strip(safe)


def _log_call(
    *,
    call_type: str,
    template_id: str | None,
    started_at: datetime,
    elapsed_ms: int,
    payload: dict,
    http_status: int | None,
    upstream_code: str | None,
    usage_tokens: int | None,
    retry_index: int,
    prompt_trimmed: bool = False,
    trim_note: str | None = None,
    task_id: str | None = None,
    image_id: str | None = None,
) -> None:
    try:
        with db.tx() as cur:
            cur.execute(
                """INSERT INTO llm_call_log
                     (call_type, template_id, model, task_id, image_id, started_at, elapsed_ms,
                      http_status, upstream_code, usage_tokens, retry_index,
                      prompt_trimmed, trim_note, request_body)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    call_type,
                    template_id,
                    config.settings.ark_text_model if call_type == "chat" else config.settings.ark_image_model,
                    task_id,
                    image_id,
                    started_at,
                    elapsed_ms,
                    http_status,
                    upstream_code,
                    usage_tokens,
                    retry_index,
                    prompt_trimmed,
                    trim_note,
                    Jsonb(redact_request_body(payload)),
                ),
            )
    except Exception as exc:  # noqa: BLE001 - 日志失败不能吞掉业务结果，但要留痕
        log.error("llm_call_log 写入失败: %s", exc)


def _usage_tokens(data: dict) -> int | None:
    usage = data.get("usage") or {}
    if isinstance(usage.get("total_tokens"), int):
        return usage["total_tokens"]
    return None


def chat_logged(
    *,
    template_id: str,
    system: str,
    user_content,
    image_id: str | None = None,
    task_id: str | None = None,
    prompt_trimmed: bool = False,
    trim_note: str | None = None,
    max_attempts: int = 1,
) -> CallResult:
    """文生文调用 + `llm_call_log`。只对 E-GEN-003/005 重试（C-ARK-08），退避 2s/4s。"""
    payload = _text_messages_payload(template_id, system, user_content)
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    attempt = 0
    while True:
        try:
            data = client().chat(payload, timeout=config.settings.ark_text_timeout)
        except ArkError as exc:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            code, retryable = exc.mapped()
            _log_call(
                call_type="chat",
                template_id=template_id,
                started_at=started_at,
                elapsed_ms=elapsed_ms,
                payload=payload,
                http_status=exc.status,
                upstream_code=exc.code or code,
                usage_tokens=None,
                retry_index=attempt,
                prompt_trimmed=prompt_trimmed,
                trim_note=trim_note,
                task_id=task_id,
                image_id=image_id,
            )
            attempt += 1
            if code in RETRYABLE_CODES and attempt < max_attempts:
                time.sleep(2 * attempt)
                continue
            exc.business_code = code  # type: ignore[attr-defined]
            raise
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        text = _choice_text(data)
        _log_call(
            call_type="chat",
            template_id=template_id,
            started_at=started_at,
            elapsed_ms=elapsed_ms,
            payload=payload,
            http_status=200,
            upstream_code=None,
            usage_tokens=_usage_tokens(data),
            retry_index=attempt,
            prompt_trimmed=prompt_trimmed,
            trim_note=trim_note,
            task_id=task_id,
            image_id=image_id,
        )
        return CallResult(
            data=data,
            text=text,
            usage=data.get("usage") or {},
            model=data.get("model") or config.settings.ark_text_model,
            elapsed_ms=elapsed_ms,
            attempts=attempt + 1,
        )


def _choice_text(data: dict) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # 部分实现返回分段内容
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


# ---------------------------------------------------------------- 出图调用


def generate_image_logged(
    *,
    prompt: str,
    images_b64: list[str],
    size: str,
    output_format: str,
    image_id: str | None = None,
    task_id: str | None = None,
    max_attempts: int = 3,
    on_rate_limited=None,
) -> CallResult:
    """`/images/generations` + `llm_call_log`（`SPEC-02` §4.2 请求体逐字要求）。

    - `watermark: false` 必须显式传（C-ARK-03）；`image` 一律 base64（C-ARK-04）。
    - 禁止出现 `sequential_image_generation` / `stream`（FR-GEN-060）。
    - 只对 `E-GEN-003` / `E-GEN-005` 退避重试，`E-GEN-004`/`E-GEN-006`/`E-GEN-002` 不重试（C-ARK-08）。
    - `on_rate_limited(i)`：遇到 429 时回调，供 worker 把并发临时降到 2 路。
    """
    payload = {
        "model": config.settings.ark_image_model,
        "prompt": prompt,
        "image": [f"data:image/jpeg;base64,{b64}" for b64 in images_b64],
        "size": size,
        "output_format": output_format,
        "response_format": "url",
        "watermark": False,
    }
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()
    attempt = 0
    rate_limit_hits = 0
    while True:
        try:
            data = client().generate_image(payload, timeout=config.settings.ark_image_timeout)
        except ArkError as exc:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            code, retryable = exc.mapped()
            _log_call(
                call_type="image",
                template_id=None,
                started_at=started_at,
                elapsed_ms=elapsed_ms,
                payload=payload,
                http_status=exc.status,
                upstream_code=exc.code or code,
                usage_tokens=None,
                retry_index=attempt,
                task_id=task_id,
                image_id=image_id,
            )
            attempt += 1
            if code == "E-GEN-003":
                rate_limit_hits += 1
                if on_rate_limited is not None:
                    on_rate_limited(rate_limit_hits)
            if code in RETRYABLE_CODES and attempt < max_attempts:
                time.sleep(2 ** attempt)  # 2s → 4s → 8s
                continue
            exc.business_code = code  # type: ignore[attr-defined]
            raise
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        _log_call(
            call_type="image",
            template_id=None,
            started_at=started_at,
            elapsed_ms=elapsed_ms,
            payload=payload,
            http_status=200,
            upstream_code=None,
            usage_tokens=_image_usage_tokens(data),
            retry_index=attempt,
            task_id=task_id,
            image_id=image_id,
        )
        items = data.get("data") or []
        url = (items[0] or {}).get("url") if items else None
        if not url:
            raise ArkError("出图接口返回中没有 url", body=json.dumps(data, ensure_ascii=False)[:500])
        return CallResult(
            data=data,
            text=url,
            usage=data.get("usage") or {},
            model=data.get("model") or config.settings.ark_image_model,
            elapsed_ms=elapsed_ms,
            attempts=attempt + 1,
        )


def _image_usage_tokens(data: dict) -> int | None:
    usage = data.get("usage") or {}
    for key in ("total_tokens", "output_tokens"):
        if isinstance(usage.get(key), int):
            return usage[key]
    return None


def download_to_file(url: str, dest, *, chunk_size: int = 64 * 1024, timeout: float = 60.0) -> int:
    """`httpx.stream()` 分块写入，不整体读进内存（FR-GEN-047）。

    `dest` 为可写二进制对象；返回总字节数。失败抛 `ArkError`。
    """
    total = 0
    try:
        with client()._client.stream("GET", url, headers={"User-Agent": USER_AGENT}, timeout=timeout) as resp:
            if resp.status_code >= 400:
                raise ArkError(f"下载产物失败：HTTP {resp.status_code}", status=resp.status_code)
            for chunk in resp.iter_bytes(chunk_size):
                if chunk:
                    dest.write(chunk)
                    total += len(chunk)
    except httpx.TimeoutException:
        raise ArkError(f"下载产物超时（{timeout:.0f}s）", kind="timeout") from None
    except httpx.HTTPError as exc:
        raise ArkError(f"下载产物失败：{exc}", kind="network") from None
    return total


# ---------------------------------------------------------------- 图片输入


def file_to_jpeg_base64(data: bytes, max_bytes: int = 400 * 1024) -> str:
    """送模型前统一转 jpeg 并 base64（`07` §6.4）。不带 `data:` 前缀，调用方拼。"""
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(data))
    if img.mode != "RGB":
        img = img.convert("RGB")
    quality = 90
    while True:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        out = buf.getvalue()
        if len(out) <= max_bytes or quality <= 55:
            break
        quality -= 10
    return base64.b64encode(out).decode("ascii")


# ---------------------------------------------------------------- 工具函数


def _loads(body: str, what: str) -> dict:
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise ArkError(f"{what}返回了非 JSON 内容", body=body) from None
    if not isinstance(data, dict):
        raise ArkError(f"{what}返回结构异常", body=body)
    if data.get("error"):
        err = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
        raise ArkError(err.get("message") or "接口返回错误", code=err.get("code"), body=body)
    return data


def _parse_error_body(raw: str) -> tuple[str | None, str]:
    """从错误响应里取出 code / message，兼容三种返回结构（原实现行为）。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None, raw.strip()[:500] or "接口返回错误"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("type") or err.get("Code")
            msg = err.get("message") or err.get("msg") or err.get("Message")
            if code or msg:
                return (str(code) if code else None), (str(msg) if msg else "接口返回错误")
        code = data.get("code") or data.get("Code")
        msg = data.get("message") or data.get("msg") or data.get("Message")
        if code or msg:
            return (str(code) if code else None), (str(msg) if msg else "接口返回错误")
    return None, raw.strip()[:500] or "接口返回错误"


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def sniff_image(data: bytes) -> dict:
    """按文件头识别图片格式与像素尺寸，不依赖 Pillow（原实现行为，T-004 转存后校验真实宽高用）。"""
    info = {"format": "unknown", "width": 0, "height": 0, "bytes": len(data)}
    if len(data) < 16:
        return info

    if data[:8] == PNG_SIG:
        info["format"] = "png"
        if len(data) >= 24:
            info["width"] = int.from_bytes(data[16:20], "big")
            info["height"] = int.from_bytes(data[20:24], "big")
        return info

    if data[:2] == b"\xff\xd8":  # JPEG：走 SOF 段
        info["format"] = "jpeg"
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            seg_len = int.from_bytes(data[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                info["height"] = int.from_bytes(data[i + 5:i + 7], "big")
                info["width"] = int.from_bytes(data[i + 7:i + 9], "big")
                return info
            i += 2 + max(seg_len, 2)
        return info

    if data[:6] in (b"GIF87a", b"GIF89a"):
        info["format"] = "gif"
        info["width"] = int.from_bytes(data[6:8], "little")
        info["height"] = int.from_bytes(data[8:10], "little")
        return info

    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        info["format"] = "webp"
        return info

    return info


# 供 T-004 复用的出图参数（SPEC-02 §4.2）
SIZE_PIXELS = {
    "1K": {"1:1": (1024, 1024), "3:4": (864, 1152), "4:3": (1152, 864), "16:9": (1424, 800)},
    "1.5K": {"1:1": (1536, 1536), "3:4": (1344, 1792), "4:3": (1792, 1344), "16:9": (2048, 1152)},
    "2K": {"1:1": (2048, 2048), "3:4": (1776, 2368), "4:3": (2368, 1776), "16:9": (2816, 1584)},
}


def size_for(tier: str, aspect: str) -> tuple[int, int]:
    table = SIZE_PIXELS.get(tier) or SIZE_PIXELS[enums.DEFAULT_SIZE_TIER]
    return table.get(aspect) or table[enums.DEFAULT_ASPECT]
