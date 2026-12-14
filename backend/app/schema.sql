-- SPEC-01 §4 建表 DDL（幂等）。列名即契约，后续所有 SQL 与断言按此处写。
-- 入口：cd backend && python -m app.dbinit
-- 所有时间 TIMESTAMPTZ，默认 now()；表名单数，避免与 PG 关键字冲突。

-- 1) 用户
CREATE TABLE IF NOT EXISTS app_user (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  username      TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,                       -- bcrypt $2b$，禁止明文
  role          TEXT NOT NULL CHECK (role IN ('admin','user')),
  status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_login_at TIMESTAMPTZ
);

-- 2) 会话
CREATE TABLE IF NOT EXISTS user_session (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         UUID NOT NULL REFERENCES app_user(id),
  token_hash      TEXT NOT NULL UNIQUE,              -- sha256(token)，库里不存明文 token
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at      TIMESTAMPTZ NOT NULL,
  revoked         BOOLEAN NOT NULL DEFAULT false,
  revoke_reason   TEXT CHECK (revoke_reason IN
                    ('logout','password_changed','user_disabled','expired','rotated','max_sessions'))
);
CREATE INDEX IF NOT EXISTS ix_session_user_active ON user_session(user_id) WHERE revoked = false;

-- 3) 登录失败 / 优化限流计数（替代 Redis）
CREATE TABLE IF NOT EXISTS rate_counter (
  scope      TEXT NOT NULL,        -- 'login:<username>' | 'prompt:<user_id>'
  window_key TEXT NOT NULL,        -- 'fails' (累计失败次数) | 'YYYYMMDDHHMM' (分钟桶)
  counter    INTEGER NOT NULL DEFAULT 0,
  reset_at   TIMESTAMPTZ,
  PRIMARY KEY (scope, window_key)
);

-- 4) 幂等键
CREATE TABLE IF NOT EXISTS idempotency_key (
  user_id    UUID NOT NULL REFERENCES app_user(id),
  key        TEXT NOT NULL,
  endpoint   TEXT NOT NULL,
  response   JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, key)
);

-- 5) 商品信息（用户级草稿，ADR-0003）
CREATE TABLE IF NOT EXISTS product_profile (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id          UUID NOT NULL REFERENCES app_user(id),
  category          TEXT NOT NULL DEFAULT '',
  subject           TEXT NOT NULL DEFAULT '',
  colors            TEXT[] NOT NULL DEFAULT '{}',
  material          TEXT NOT NULL DEFAULT '',
  parts             TEXT[] NOT NULL DEFAULT '{}',
  selling_points    TEXT[] NOT NULL DEFAULT '{}',
  target_user       TEXT NOT NULL DEFAULT '',
  source            TEXT NOT NULL DEFAULT 'manual'
                      CHECK (source IN ('image_extract','text_extract','manual')),
  extract_raw       TEXT,                            -- 模型原始返回
  extract_confidence TEXT CHECK (extract_confidence IN ('high','low')),
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_profile_owner ON product_profile(owner_id);
-- 字段级来源（`SPEC-02` §3.1 fieldSources）：{"category":"auto"|"manual"}，
-- 不加无法满足"人工改过的字段不被后续抽取静默覆盖"，故按向后兼容方式新增列。
ALTER TABLE product_profile ADD COLUMN IF NOT EXISTS field_sources JSONB NOT NULL DEFAULT '{}';

-- gen_image 的待办动作：'regenerate' 或无；'persist' 表示只需重做转存、不得再调方舟（AC-GEN-38）
-- 6) 上传图（参考图 + 策划输入，用 is_screenshot 区分去向）
CREATE TABLE IF NOT EXISTS upload_image (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id       UUID NOT NULL REFERENCES app_user(id),
  profile_id     UUID REFERENCES product_profile(id) ON DELETE SET NULL,
  object_key     TEXT NOT NULL,
  original_name  TEXT NOT NULL DEFAULT '',
  format         TEXT NOT NULL,                      -- 按文件头判定: jpeg/png/webp/bmp/tiff/gif/heif
  width          INTEGER NOT NULL,
  height         INTEGER NOT NULL,
  size_bytes     BIGINT  NOT NULL,
  is_compressed  BOOLEAN NOT NULL DEFAULT false,
  is_screenshot  BOOLEAN NOT NULL DEFAULT false,     -- 断定为策划输入则为 true，不进参考图池
  ui_evidence    TEXT[] NOT NULL DEFAULT '{}',
  purpose        TEXT NOT NULL DEFAULT 'workbench' CHECK (purpose IN ('workbench','plan_input')),
  position       INTEGER NOT NULL DEFAULT 0,
  extracted      BOOLEAN NOT NULL DEFAULT false,     -- 同一张图只跑一次 P-EXTRACT-v1
  extraction     JSONB,                              -- P-EXTRACT 结果缓存（见 SPEC-02 §2.4）
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_upload_owner ON upload_image(owner_id, profile_id, position);

-- 7) 提示词优化记录
CREATE TABLE IF NOT EXISTS prompt_optimization (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id      UUID NOT NULL REFERENCES app_user(id),
  task_id       UUID,                                -- 可空：优化后未提交
  input_text    TEXT NOT NULL,
  output_text   TEXT,
  status        TEXT NOT NULL CHECK (status IN ('succeeded','failed')),
  error_code    TEXT,
  upstream_raw  TEXT,
  usage_tokens  INTEGER,
  elapsed_ms    INTEGER,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 8) 生图任务（参数快照不可变；cancelled_at 见 ADR-0002）
CREATE TABLE IF NOT EXISTS gen_task (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id        UUID NOT NULL REFERENCES app_user(id),
  mode            TEXT NOT NULL CHECK (mode IN ('single','set')),
  snapshot        JSONB NOT NULL,                    -- 任务快照，见 SPEC-01 §4.1
  size_tier       TEXT NOT NULL CHECK (size_tier IN ('1K','1.5K','2K')),
  aspect          TEXT NOT NULL CHECK (aspect IN ('1:1','3:4','4:3','16:9')),
  output_format   TEXT NOT NULL CHECK (output_format IN ('jpeg','png')),
  status          TEXT NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued','running','partial','succeeded','failed','cancelled')),
  total_images    INTEGER NOT NULL,
  success_count   INTEGER NOT NULL DEFAULT 0,
  fail_count      INTEGER NOT NULL DEFAULT 0,
  retry_count     INTEGER NOT NULL DEFAULT 0,
  cancelled_at    TIMESTAMPTZ,
  submitted_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at      TIMESTAMPTZ,
  finished_at     TIMESTAMPTZ,
  elapsed_ms      INTEGER,
  heartbeat_at    TIMESTAMPTZ,
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  idem_key        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_task_queue  ON gen_task(status, submitted_at);
CREATE INDEX IF NOT EXISTS ix_task_owner  ON gen_task(owner_id, submitted_at DESC);
CREATE INDEX IF NOT EXISTS ix_task_hb     ON gen_task(status, heartbeat_at) WHERE status = 'running';
CREATE INDEX IF NOT EXISTS ix_task_idem   ON gen_task(owner_id, idem_key);

-- 9) 生成图片
CREATE TABLE IF NOT EXISTS gen_image (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id        UUID NOT NULL REFERENCES gen_task(id) ON DELETE CASCADE,
  step_code      TEXT CHECK (step_code IN ('innovation','material','durability','detail','overview')),
  position       INTEGER NOT NULL,                   -- 卡片位次 1..N
  title          TEXT NOT NULL DEFAULT '',           -- 用户可见卖点标题
  prompt         TEXT NOT NULL,                      -- 实际发送的提示词（裁剪后）
  status         TEXT NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued','generating','uploading','succeeded','failed','persist_failed','cancelled')),
  storage_key    TEXT,
  width          INTEGER,
  height         INTEGER,
  size_bytes     BIGINT,
  ark_temp_url   TEXT,
  failure_stage  TEXT CHECK (failure_stage IN ('validate','read_image','optimize_prompt','generate','persist')),
  error_code     TEXT,
  upstream_raw   TEXT,
  retry_count    INTEGER NOT NULL DEFAULT 0,
  elapsed_ms     INTEGER,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at    TIMESTAMPTZ
);
ALTER TABLE gen_image ADD COLUMN IF NOT EXISTS pending_action TEXT
  CHECK (pending_action IN ('regenerate','persist'));
ALTER TABLE gen_image ADD COLUMN IF NOT EXISTS generated_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS ix_image_task ON gen_image(task_id, position);

-- 10) 方舟/模型调用日志（落 PG，不落文件）
CREATE TABLE IF NOT EXISTS llm_call_log (
  id            BIGSERIAL PRIMARY KEY,
  call_type     TEXT NOT NULL CHECK (call_type IN ('chat','image')),
  template_id   TEXT,                                -- P-OPT-v1 / P-EXTRACT-v1 / P-BOOK-v1 / P-SET-v1
  model         TEXT NOT NULL,
  task_id       UUID,
  image_id      UUID,
  started_at    TIMESTAMPTZ NOT NULL,
  elapsed_ms    INTEGER NOT NULL,
  http_status   INTEGER,
  upstream_code TEXT,
  usage_tokens  INTEGER,
  retry_index   INTEGER NOT NULL DEFAULT 0,
  prompt_trimmed BOOLEAN NOT NULL DEFAULT false,
  trim_note     TEXT,
  request_body  JSONB                                -- 已脱敏：不得含 Authorization / base64 / 密码
);

-- 11) 审计（只追加）
CREATE TABLE IF NOT EXISTS audit_log (
  id          BIGSERIAL PRIMARY KEY,
  user_id     UUID REFERENCES app_user(id),
  action      TEXT NOT NULL,                         -- AUDIT_ACTION 全集
  target_type TEXT,
  target_id   TEXT,
  ip          TEXT,
  detail      JSONB,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
