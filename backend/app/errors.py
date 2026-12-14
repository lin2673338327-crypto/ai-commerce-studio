"""`E-*` → HTTP + `TXT-*` + retryable 映射（`03` §3、`SPEC-01` §10）。

唯一真源：错误码含义只在 `03` 定义，本文件是它的代码镜像。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrSpec:
    http: int
    text_id: str
    retryable: bool


ERRORS: dict[str, ErrSpec] = {
    # 3.2 鉴权
    "E-AUTH-401": ErrSpec(401, "TXT-ERR-401", False),
    "E-AUTH-402": ErrSpec(401, "TXT-ERR-402", False),
    "E-AUTH-403": ErrSpec(403, "TXT-ERR-403", False),
    "E-AUTH-404": ErrSpec(401, "TXT-ERR-404", False),
    "E-AUTH-405": ErrSpec(429, "TXT-ERR-405", True),
    "E-AUTH-406": ErrSpec(400, "TXT-ERR-406", False),
    "E-AUTH-407": ErrSpec(409, "TXT-ERR-407", False),
    "E-AUTH-408": ErrSpec(409, "TXT-ERR-401", True),
    # 3.3 输入
    "E-INFO-001": ErrSpec(400, "TXT-ERR-INFO-001", True),
    "E-INFO-002": ErrSpec(413, "TXT-ERR-INFO-002", True),
    "E-INFO-003": ErrSpec(400, "TXT-ERR-INFO-003", True),
    "E-INFO-004": ErrSpec(400, "TXT-ERR-INFO-004", True),
    "E-INFO-005": ErrSpec(422, "TXT-ERR-INFO-005", True),
    "E-INFO-006": ErrSpec(400, "TXT-ERR-INFO-006", True),
    "E-INFO-007": ErrSpec(400, "TXT-ERR-INFO-007", True),
    # 3.4 提示词
    "E-PROMPT-001": ErrSpec(422, "TXT-ERR-PROMPT-001", False),
    "E-PROMPT-002": ErrSpec(502, "TXT-ERR-PROMPT-002", True),
    "E-PROMPT-003": ErrSpec(422, "TXT-ERR-PROMPT-003", True),
    "E-PROMPT-004": ErrSpec(429, "TXT-ERR-PROMPT-004", True),
    # 3.5 生图
    "E-GEN-001": ErrSpec(400, "TXT-ERR-GEN-001", True),
    "E-GEN-002": ErrSpec(400, "TXT-ERR-GEN-002", True),
    "E-GEN-003": ErrSpec(429, "TXT-ERR-GEN-003", True),
    "E-GEN-004": ErrSpec(402, "TXT-ERR-GEN-004", False),
    "E-GEN-005": ErrSpec(502, "TXT-ERR-GEN-005", True),
    "E-GEN-006": ErrSpec(422, "TXT-ERR-GEN-006", False),
    "E-GEN-007": ErrSpec(504, "TXT-ERR-GEN-007", True),
    "E-GEN-008": ErrSpec(502, "TXT-ERR-GEN-008", True),
    "E-GEN-009": ErrSpec(500, "TXT-ERR-GEN-009", True),
    "E-GEN-010": ErrSpec(409, "TXT-ERR-GEN-010", False),
    # 3.6 系统
    "E-SYS-001": ErrSpec(503, "TXT-ERR-SYS-001", True),
    "E-SYS-002": ErrSpec(503, "TXT-ERR-SYS-002", True),
    "E-SYS-003": ErrSpec(500, "TXT-ERR-SYS-003", True),
    "E-SYS-004": ErrSpec(404, "TXT-ERR-SYS-004", False),
    # SPEC-01 §10 新增
    "E-API-001": ErrSpec(400, "TXT-ERR-SYS-003", False),
    "E-API-002": ErrSpec(400, "TXT-ERR-SYS-003", False),
}


class ApiError(Exception):
    """业务异常。响应体由 `main.py` 的统一 handler 渲染成 `C-FE-04` 信封。"""

    def __init__(self, code: str, variables: dict | None = None, message: str = "") -> None:
        self.code = code
        self.vars = variables or {}
        self.message = message or code
        super().__init__(self.message)

    @property
    def spec(self) -> ErrSpec:
        return ERRORS.get(self.code, ERRORS["E-SYS-003"])


def envelope(code: str, trace_id: str, variables: dict | None = None) -> dict:
    spec = ERRORS.get(code, ERRORS["E-SYS-003"])
    return {
        "code": code,
        "textId": spec.text_id,
        "retryable": spec.retryable,
        "traceId": trace_id,
        "vars": variables or {},
    }
