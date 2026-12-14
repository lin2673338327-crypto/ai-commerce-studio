"""`03` 枚举字典的代码侧镜像。禁止在其他模块写字面量状态字符串。"""

from __future__ import annotations

# 2.1 USER_ROLE
ROLE_ADMIN = "admin"
ROLE_USER = "user"
USER_ROLES = (ROLE_ADMIN, ROLE_USER)

# 2.2 USER_STATUS
USER_ACTIVE = "active"
USER_DISABLED = "disabled"
USER_STATUSES = (USER_ACTIVE, USER_DISABLED)

# 2.3 TASK_STATUS
TASK_QUEUED = "queued"
TASK_RUNNING = "running"
TASK_PARTIAL = "partial"
TASK_SUCCEEDED = "succeeded"
TASK_FAILED = "failed"
TASK_CANCELLED = "cancelled"
TASK_STATUSES = (
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_PARTIAL,
    TASK_SUCCEEDED,
    TASK_FAILED,
    TASK_CANCELLED,
)
TASK_TERMINAL = (TASK_PARTIAL, TASK_SUCCEEDED, TASK_FAILED, TASK_CANCELLED)

# 2.4 IMAGE_STATUS
IMAGE_QUEUED = "queued"
IMAGE_GENERATING = "generating"
IMAGE_UPLOADING = "uploading"
IMAGE_SUCCEEDED = "succeeded"
IMAGE_FAILED = "failed"
IMAGE_PERSIST_FAILED = "persist_failed"
IMAGE_CANCELLED = "cancelled"
IMAGE_STATUSES = (
    IMAGE_QUEUED,
    IMAGE_GENERATING,
    IMAGE_UPLOADING,
    IMAGE_SUCCEEDED,
    IMAGE_FAILED,
    IMAGE_PERSIST_FAILED,
    IMAGE_CANCELLED,
)
IMAGE_FAILED_STATES = (IMAGE_FAILED, IMAGE_PERSIST_FAILED)

# 2.6 SET_STEP_CODE
SET_STEPS = ("innovation", "material", "durability", "detail", "overview")

# 2.7 SIZE_TIER / 2.8 ASPECT_RATIO / 2.9 OUTPUT_FORMAT
SIZE_TIERS = ("1K", "1.5K", "2K")
DEFAULT_SIZE_TIER = "2K"
ASPECT_RATIOS = ("1:1", "3:4", "4:3", "16:9")
DEFAULT_ASPECT = "3:4"
OUTPUT_FORMATS = ("jpeg", "png")

# 2.10 FAILURE_STAGE
FAILURE_STAGES = ("validate", "read_image", "optimize_prompt", "generate", "persist")

# 2.11 / 2.12 统计
STAT_GRANULARITIES = ("day", "week", "month")
STAT_SCOPES = ("self", "global")

# 2.13 AUDIT_ACTION
AUDIT_LOGIN = "login"
AUDIT_LOGOUT = "logout"
AUDIT_LOGIN_FAILED = "login_failed"
AUDIT_TASK_SUBMIT = "task_submit"
AUDIT_TASK_RETRY_IMAGE = "task_retry_image"
AUDIT_ADMIN_VIEW_USER_IMAGES = "admin_view_user_images"
AUDIT_ADMIN_RESET_PASSWORD = "admin_reset_password"
AUDIT_ADMIN_TOGGLE_USER = "admin_toggle_user"
AUDIT_ADMIN_CREATE_USER = "admin_create_user"
AUDIT_PASSWORD_CHANGE = "password_change"
AUDIT_SETTING_VIEW = "setting_view"

# 4.2 商品信息来源
PROFILE_SOURCES = ("image_extract", "text_extract", "manual")

# upload_image.purpose
PURPOSE_WORKBENCH = "workbench"
PURPOSE_PLAN_INPUT = "plan_input"
PURPOSES = (PURPOSE_WORKBENCH, PURPOSE_PLAN_INPUT)

# user_session.revoke_reason
REVOKE_REASONS = ("logout", "password_changed", "user_disabled", "expired", "rotated", "max_sessions")

# 6.2 菜单（`FR-AUTH-018` 后端下发）
MENU_WORKBENCH = "menu.workbench"
MENU_RECORDS = "menu.records"
MENU_MY_STATS = "menu.my-stats"
MENU_USERS = "menu.users"
MENU_ALL_RECORDS = "menu.all-records"
MENU_STATS = "menu.stats"
MENU_SETTINGS = "menu.settings"

MENUS_BY_ROLE = {
    ROLE_ADMIN: [
        MENU_WORKBENCH,
        MENU_RECORDS,
        MENU_MY_STATS,
        MENU_USERS,
        MENU_ALL_RECORDS,
        MENU_STATS,
        MENU_SETTINGS,
    ],
    ROLE_USER: [MENU_WORKBENCH, MENU_RECORDS, MENU_MY_STATS, MENU_SETTINGS],
}

# 上传格式白名单（`FR-INFO-002`）
IMAGE_FORMATS = ("jpeg", "png", "webp", "bmp", "tiff", "gif", "heif")
FORMAT_EXT = {
    "jpeg": "jpg",
    "png": "png",
    "webp": "webp",
    "bmp": "bmp",
    "tiff": "tiff",
    "gif": "gif",
    "heif": "heif",
}
FORMAT_MIME = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "gif": "image/gif",
    "heif": "image/heif",
}
EXT_MIME = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "tif": "image/tiff",
    "gif": "image/gif",
    "heif": "image/heif",
    "heic": "image/heif",
}
