/**
 * 全站唯一文案表（SPEC-03 §9）。
 * 真源：docs/prd/06-页面与交互规格.md §9.1 ~ §9.8 逐条照抄。
 * 组件禁止硬编码中文提示：一律从这里取。
 *
 * 约定：
 *  - `T[textId]` 是字符串（含 {{变量}}）或对象（多态文案，如 TXT-GLOBAL-001）。
 *  - `render(textId, vars)` 渲染字符串文案；未声明变量在开发期抛错。
 *  - 后端只回 textId + vars（C-FE-06），前端负责拼中文。
 */

export const T = {
  // ── §9.1 全局与通用 ────────────────────────────────────────────
  'TXT-GLOBAL-001': {
    image: '有 {{n}} 张图正在生成，约 15 秒',
    set: '正在生成「{{category}}」一套图，已完成 {{done}}/{{total}}',
    multiple: '有 {{n}} 个任务进行中',
    failed: '有 {{n}} 个任务未全部成功',
  },
  'TXT-GLOBAL-002': {
    ok: '连接正常',
    retry: '网络不稳定，正在重试',
    down: '连接已断开，点击重试',
  },
  'TXT-COMMON-LOADING': '加载中…',
  'TXT-COMMON-EMPTY': '暂无数据',
  'TXT-COMMON-CONFIRM': '确定',
  'TXT-COMMON-CANCEL': '取消',
  'TXT-COMMON-RETRY': '重试',
  'TXT-COMMON-SAVE': '保存',

  // ── §9.2 登录 ─────────────────────────────────────────────────
  'TXT-LOGIN-001': '请输入用户名',
  'TXT-LOGIN-002': '请输入密码',
  'TXT-LOGIN-003': '登录',
  'TXT-LOGIN-004': '正在登录…',

  // ── §9.3 上传与抽取 ───────────────────────────────────────────
  'TXT-UPLOAD-001': '把商品图拖到这里',
  'TXT-UPLOAD-002': '也可以直接 Ctrl+V 粘贴，或点击选择文件',
  'TXT-UPLOAD-003': '松手即可上传',
  'TXT-UPLOAD-004': '+ 继续添加图片',
  'TXT-UPLOAD-010': '这是页面截图，只会用来参考卖点，不会被当作商品图',
  'TXT-UPLOAD-011':
    '这张是页面截图，系统会只用上面的卖点。想生成主图，请再上传一张纯商品图（去掉手机界面和价格）',
  'TXT-EXTRACT-001': '正在识别商品信息…',
  'TXT-EXTRACT-002': '已自动填好商品信息，可以修改',
  'TXT-EXTRACT-003': '没能自动识别，请手动填写或换个图片试试',
  'TXT-EXTRACT-004': '这张图上没看到卖点，可以自己加几条',
  'TXT-EXTRACT-005': '只识别到部分信息，补全后效果会更准',

  // ── §9.4 提示词优化 ───────────────────────────────────────────
  'TXT-PROMPT-001': '优化提示词',
  'TXT-PROMPT-002': '正在优化提示词…',
  'TXT-PROMPT-003': '已优化，可为这一版再改改',
  'TXT-PROMPT-004': '恢复原文',
  'TXT-PROMPT-005': '再优化一次',

  // ── §9.5 套图与生成（含 SPEC-03 §9 补充的 TXT-GEN-017/025）────
  'TXT-GEN-001': '我按卖点顺序理了 5 张图，标题和画面都可以改',
  'TXT-GEN-002': '只剩 {{n}} 张了，也可以就这样生成',
  'TXT-GEN-003': '重新生成会覆盖你现在的修改，确定吗？',
  'TXT-GEN-005': '同一套图里的商品细节可能有轻微差异，请核对后使用',
  'TXT-GEN-010': '正在生成，约 15 秒',
  'TXT-GEN-011': '排队中',
  'TXT-GEN-012': '正在画…',
  'TXT-GEN-013': '正在保存',
  'TXT-GEN-014': '这张没画出来',
  'TXT-GEN-015': '已经开始生成，不能取消了',
  'TXT-GEN-016': '这张图已经画好，但没保存成功',
  'TXT-GEN-017': '已取消',
  'TXT-GEN-018': '标题不能为空，写一个这张图要说明的卖点',
  'TXT-GEN-019': '重试保存不会再花钱',
  'TXT-GEN-020': '{{n}} 张都好了',
  'TXT-GEN-021': '部分成功了，失败的可以单独重试',
  'TXT-GEN-022': '这次一张都没出来，看看是不是提示词需要调整',
  'TXT-GEN-023': '部分图片未能保存，请查看各图的重试方式',
  'TXT-GEN-024': '这张没画出来，可以点"重试这张"再来一次',
  'TXT-GEN-025': '生成中，可离开页面，回来还能看到',

  // ── §9.6 记录与统计 ───────────────────────────────────────────
  'TXT-RECORD-001': '还没有生成记录，去工作台试试',
  'TXT-STAT-001': '这段时间还没有数据',
  'TXT-STAT-002': '生成几张图之后，这里会有你的使用情况',
  'TXT-STAT-003': '时间范围最多 90 天，请缩短',

  // ── §9.7 后台 ─────────────────────────────────────────────────
  'TXT-ADMIN-001': '管理员视角 · 你正在查看其他用户的生成结果，此操作会被记录',
  'TXT-ADMIN-002': '账号已创建',
  'TXT-ADMIN-003': '你正在停用另一位管理员，停用后该账号将立即无法登录。确定继续？',
  'TXT-ADMIN-004': '不能停用自己的账号',

  // ── §9.8 错误文案 ─────────────────────────────────────────────
  'TXT-ERR-401': '登录已过期，请重新登录',
  'TXT-ERR-402': '账号已停用，请联系管理员',
  'TXT-ERR-403': '你没有权限访问这个内容',
  'TXT-ERR-404': '用户名或密码不对',
  'TXT-ERR-405': '尝试次数太多，请 15 分钟后再试',
  'TXT-ERR-406': '旧密码不正确',
  'TXT-ERR-407': '这个用户名已经被用了',
  'TXT-ERR-INFO-001': '这个格式不支持，请用 jpg、png、webp 等常见格式',
  'TXT-ERR-INFO-002': '图片太大了，单张请控制在 10MB 以内',
  'TXT-ERR-INFO-003': '一次最多用 10 张参考图',
  'TXT-ERR-INFO-004': '这张图片好像损坏了，换一张试试',
  'TXT-ERR-INFO-005': '没认出这张图里的商品，请手动填写信息',
  'TXT-ERR-INFO-006': '这段内容里没找到能用的商品信息',
  'TXT-ERR-INFO-007': '内容太长了，请控制在 2000 字以内',
  'TXT-ERR-PROMPT-001': '先写点想描述的内容，再来优化',
  'TXT-ERR-PROMPT-002': '优化失败了，请稍后重试',
  'TXT-ERR-PROMPT-003': '优化结果不太对，请再试一次',
  'TXT-ERR-PROMPT-004': '优化太频繁了，稍等一下',
  'TXT-ERR-GEN-001': '先上传一张商品图再生成',
  'TXT-ERR-GEN-002': '提示词太长了，请精简一些',
  'TXT-ERR-GEN-003': '模型正在忙，正在自动重试',
  'TXT-ERR-GEN-004': '模型额度不足，请联系管理员',
  'TXT-ERR-GEN-005': '模型服务暂时不可用，稍后重试',
  'TXT-ERR-GEN-006': '这个描述被内容安全策略拦下了，换个说法试试',
  'TXT-ERR-GEN-007': '生成超时了，可以重试这张',
  'TXT-ERR-GEN-008': '图片保存失败，可以重试保存',
  'TXT-ERR-GEN-009': '生图服务返回了未知错误，请联系管理员',
  'TXT-ERR-GEN-010': '当前状态不能做这个操作',
  'TXT-ERR-SYS-001': '文件存储不可用，请联系管理员',
  'TXT-ERR-SYS-002': '数据库不可用，请联系管理员',
  'TXT-ERR-SYS-003': '服务出了点问题，请稍后重试',
  'TXT-ERR-SYS-004': '内容不存在或已被移除',
}

/** 兜底文案 ID（后端给未知 textId / 网络异常时） */
export const FALLBACK_TEXT_ID = 'TXT-ERR-SYS-003'

const isDev = typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.DEV

/** 用变量填充一段模板（模板必须来自本文件） */
export function fill(tpl, vars = {}, textId = '') {
  let hasMissing = false
  const text = String(tpl).replace(/\{\{\s*(\w+)\s*\}\}/g, (_, name) => {
    if (vars[name] === undefined || vars[name] === null) {
      hasMissing = true
      return ''
    }
    return String(vars[name])
  })
  // 开发期：未声明变量直接抛错；生产期：留空并记日志，绝不显示 {{xxx}}
  if (hasMissing && isDev) throw new Error(`[texts] 缺少变量（${textId}）：${tpl}`)
  return text
}

/**
 * 渲染 TXT 文案。
 * @param {string} textId
 * @param {Record<string, string|number>} [vars]
 * @returns {string}
 */
export function render(textId, vars = {}) {
  let tpl = T[textId]
  if (typeof tpl !== 'string') {
    if (isDev) {
      console.error('[texts] 未知或多态 textId：', textId)
      throw new Error(`[texts] 未知文本 ID：${textId}`)
    }
    tpl = T[FALLBACK_TEXT_ID]
  }
  return fill(tpl, vars, textId)
}

/** 简写：t('TXT-...', {n: 3}) */
export const t = render

/** 已知文本 ID 判定（用于 api.js 兜底逻辑） */
export function hasText(textId) {
  return typeof T[textId] === 'string'
}

// ────────────────────────────────────────────────────────────────
// 界面标签（同样不允许散落在组件里；来源：SPEC-01 §6.2 / SPEC-03 §3~§8）
// ────────────────────────────────────────────────────────────────

export const APP = {
  title: '商品主图工作台',
  subtitle: '用商品图，做一整套主图',
}

/** 菜单 ID → 中文（SPEC-01 §6.2，顺序即 04 §3 菜单树顺序） */
export const MENU = {
  order: [
    'menu.workbench',
    'menu.records',
    'menu.my-stats',
    'menu.users',
    'menu.all-records',
    'menu.stats',
    'menu.settings',
  ],
  labels: {
    'menu.workbench': '工作台',
    'menu.records': '我的记录',
    'menu.my-stats': '我的统计',
    'menu.users': '用户管理',
    'menu.all-records': '全部生图记录',
    'menu.stats': '数据统计',
    'menu.settings': '设置',
  },
  groupAdminLabel: '后台管理',
  adminMenus: ['menu.users', 'menu.all-records', 'menu.stats'],
}

/** 枚举中文（03 §2.1/2.2/2.3，前端只做展示映射，不做权限判断） */
export const ROLE_LABEL = { admin: '管理员', user: '普通用户' }
export const USER_STATUS_LABEL = { active: '启用', disabled: '停用' }
export const TASK_STATUS_LABEL = {
  queued: '排队中',
  running: '生成中',
  partial: '部分成功',
  succeeded: '全部成功',
  failed: '全部失败',
  cancelled: '已取消',
}
export const MODE_LABEL = { set: '套图', single: '单图' }
export const IMAGE_STATUS_LABEL = {
  queued: '排队中',
  generating: '正在画…',
  uploading: '正在保存',
  succeeded: '已完成',
  failed: '这张没画出来',
  persist_failed: '没保存成功',
  cancelled: '已取消',
}

/** SET_STEP_CODE 图名与中文名（03 §2.6，固定 5 步） */
export const STEP_INFO = {
  innovation: { name: '功能创新', imageName: '创新点总览图' },
  material: { name: '材质工艺', imageName: '三层材质结构图' },
  durability: { name: '抗压实测', imageName: '承压实测演示图' },
  detail: { name: '细节特写', imageName: '关键部件微距图' },
  overview: { name: '全功能总览', imageName: '卖点总览图' },
}
export const STEP_ORDER = ['innovation', 'material', 'durability', 'detail', 'overview']

/** SIZE_TIER / ASPECT_RATIO / OUTPUT_FORMAT（03 §2.7~§2.9） */
export const SIZE_TIERS = ['1K', '1.5K', '2K']
export const ASPECTS = ['1:1', '3:4', '4:3', '16:9']
export const OUTPUT_FORMATS = ['jpeg', 'png']

/** 图片状态是否终态（前端据此停止心跳/回填） */
export const TERMINAL_TASK_STATUS = ['partial', 'succeeded', 'failed', 'cancelled']

/** 提示词优化接口的 `usage` 枚举值（SPEC-02 §3.2：商品主图 / 场景图 / 细节图） */
export const PROMPT_USAGE_MAIN = '商品主图'

/**
 * 界面标签（非后端下发的固定 UI 文字）。
 * 同样不允许散落在组件里：组件一律走 `ui('key')`。
 */
export const UI = {
  // 顶栏 / 通用
  logout: '退出登录',
  settings: '设置',
  userMenu: '账号',
  showPassword: '显示',
  hidePassword: '隐藏',
  loading: '加载中…',
  retry: '重试',
  refresh: '刷新',
  confirm: '确定',
  cancel: '取消',
  search: '搜索',
  reset: '重置',
  filterStatus: '状态',
  all: '全部',
  never: '从未登录',
  dash: '—',
  noPermissionHint: '无权访问该页面',
  networkBlocked: '内容没有加载出来，可以点「重试」',
  total: '共 {{total}} 条',
  // 设置页
  profileSection: '个人资料',
  passwordSection: '修改密码',
  systemSection: '系统信息',
  username: '用户名',
  role: '角色',
  status: '状态',
  createdAt: '创建时间',
  lastLoginAt: '上次登录',
  oldPassword: '旧密码',
  newPassword: '新密码',
  confirmPassword: '确认新密码',
  changePassword: '修改密码',
  passwordMismatch: '两次输入的新密码不一致',
  passwordRule: '新密码需 8–64 位，且同时包含字母和数字',
  passwordChanged: '密码已修改，其他设备上的登录已失效',
  oldPasswordPlaceholder: '请输入旧密码',
  newPasswordPlaceholder: '8–64 位，含字母与数字',
  confirmPasswordPlaceholder: '请再输入一次新密码',
  logoutSection: '退出登录',
  logoutHint: '退出后需要重新输入用户名和密码',
  textModel: '文本模型',
  imageModel: '图片模型',
  defaultSizeTier: '默认尺寸',
  defaultAspect: '默认比例',
  taskConcurrency: '任务并发上限',
  globalConcurrency: '全局并发上限',
  bucket: '存储桶',
  version: '版本',
  db: '数据库状态',
  storage: '存储状态',
  arkKey: '方舟密钥',
  normOk: '正常',
  normBad: '异常',
  configured: '已配置',
  notConfigured: '未配置',
  systemInfoHint: '此区为只读信息，配置请修改后端环境变量',
  // 用户管理
  usersTitle: '用户管理',
  searchUsername: '搜索用户名',
  roleFilter: '角色',
  statusFilter: '状态',
  createUser: '新建用户',
  taskCount: '累计任务数',
  succeededImageCount: '累计成功图数',
  lastActive: '最后活跃',
  actions: '操作',
  viewDetail: '查看详情',
  userDetail: '用户详情',
  basicInfo: '基本信息',
  usageOverview: '使用概览',
  recentTasks: '最近任务',
  successRate: '成功率',
  avgSeconds: '平均耗时',
  avgSecondsValue: '{{v}} 秒',
  initialPassword: '初始密码',
  createUserDialog: '新建用户',
  createSuccess: '账号已创建',
  usernameRequired: '请输入用户名',
  usernameRule: '用户名需 4–32 位，仅限字母、数字、下划线',
  passwordRequired: '请输入初始密码',
  passwordRule2: '密码需 8–64 位，且同时包含字母和数字',
  roleRequired: '请选择角色',
  recentMore: '最近 20 条任务摘要',
  noRecentTasks: '暂时没有任务',
  createFailed: '没能创建账号，请检查后再试',
  // 记录
  timeRange: '时间范围',
  last7: '近 7 天',
  last30: '近 30 天',
  custom: '自定义',
  goWorkbench: '去工作台',
  time: '时间',
  type: '类型',
  set: '套图',
  single: '单图',
  typeSet: '套图 · {{n}} 张',
  typeSingle: '单图',
  imageCount: '张数',
  successFail: '成功 / 失败',
  thumbnail: '缩略图',
  noThumb: '无成功图',
  view: '查看',
  owner: '所属用户',
  searchOwner: '搜索用户',
  recordsTitle: '我的记录',
  adminRecordsTitle: '全部生图记录',
  recordsEmptyHint: '还没有记录',
  // 记录详情（T-005 接手）
  detailTitle: '生成详情',
  detailProduct: '商品信息',
  detailPrompt: '提示词',
  detailImages: '图片',
  detailBasic: '任务信息',
  detailWip: '收起时不会丢数据，详情内容在后续版本补齐',
  // 统计
  granularity: '粒度',
  day: '日',
  week: '周',
  month: '月',
  range: '范围',
  taskCountCard: '任务数',
  imageCountCard: '出图张数',
  successRateCard: '成功率',
  avgSecondsCard: '平均耗时',
  activeUsersCard: '活跃用户数',
  trend: '趋势',
  successFailDistribution: '成功 / 失败分布',
  failureDistribution: '失败原因分布',
  failureCount: '次数',
  errorCode: '错误码',
  failureReason: '原因',
  trendSeriesTasks: '任务数',
  trendSeriesImages: '出图张数',
  successCount: '成功',
  failCount: '失败',
  myStatsTitle: '我的统计',
  adminStatsTitle: '数据统计',
  // 页面占位（工作台与记录详情由 T-005 交付）
  workbenchTitle: '工作台',
  workbenchWip: '工作台正在开发中',
  workbenchWipHint: '上传、识别、卖点确认与生成流程将在后续版本开放',
  statsChartEmptyHint: '趋势与分布暂时没有可以展示的数据',

  // ── 工作台（T-005）────────────────────────────────────────
  step1: '放商品图',
  step2: '确认卖点',
  step3: '生成',
  stepPrev: '上一步',
  stepNext: '下一步：确认卖点',
  stepGotoExtract: '去第 2 步',
  uploadAddMore: '+ 继续添加图片',
  uploadHintDrop: '把商品图拖到这里',
  uploadHintSub: '也可以直接 Ctrl+V 粘贴，或点击选择文件',
  uploadHover: '松手即可上传',
  uploadScreenshotBadge: '截图',
  uploadRemove: '删除',
  uploadDragHandle: '拖动排序',
  uploadImageFailed: '图片加载失败，请重新上传',
  uploadOverLimit: '已达上限 10 张，先删一张再添加',
  uploadUploading: '上传中…',
  uploadSize: '{{w}}×{{h}}',
  productTitle: '商品信息',
  productAuto: '自动',
  productManual: '手动',
  productText: '文本',
  productCategory: '品类',
  productSubject: '主体描述',
  productColors: '颜色',
  productMaterial: '材质',
  productParts: '关键配件',
  productSellingPoints: '卖点',
  productTargetUser: '目标人群',
  productPlaceholderCategory: '如：拉杆行李箱',
  productPlaceholderSubject: '描述外观、结构、配色等，越具体越好',
  productPlaceholderColors: '输入后回车添加',
  productPlaceholderMaterial: '如：PC 硬壳',
  productPlaceholderParts: '输入后回车添加',
  productPlaceholderSellingPoints: '输入后回车添加，最多 10 条',
  productPlaceholderTargetUser: '如：经常出差的商务人士',
  importText: '从文本导入',
  reExtract: '重新识别',
  fieldRequired: '请填写{{field}}',
  fieldTooLong: '{{field}}最多 {{max}} 字',
  fieldTooMany: '{{field}}最多 {{max}} 项',
  fieldItemTooLong: '{{field}}每项最多 {{max}} 字',
  // 文本导入弹窗
  importTitle: '从文本导入商品信息',
  importPlaceholder: '粘贴商品标题、卖点、规格等文字（最多 2000 字）',
  importRecognize: '识别',
  importRecognizing: '正在识别…',
  importNoFields: '没有识别到可用的字段',
  importAdoptHint: '勾选要采用的字段，未勾选的保持表单原值',
  importLinkOnly: '无法自动读取该链接内容，请直接上传商品图或粘贴文字描述',
  importChars: '{{n}} / 2000',
  // 卖点卡片
  cardsIntro: '我按卖点顺序理了 5 张图，标题和画面都可以改',
  regenPlan: '重新生成策划',
  regenPlanTitle: '重新生成策划',
  cardTitle: '卖点标题',
  cardIntent: '画面意图',
  cardDelete: '删除',
  cardTitlePlaceholder: '这张图要说明的卖点（不超过 20 字）',
  cardIntentPlaceholder: '一句话描述画面（不超过 60 字）',
  modeSet: '生成一套主图（5 张）',
  modeSingle: '只生成 1 张',
  paramSize: '尺寸',
  paramAspect: '比例',
  paramFormat: '格式',
  promptLabel: '提示词',
  promptPlaceholder: '描述你想要的主图，例如：黑色拉杆箱放在纯白背景，正面 45 度角',
  promptChars: '{{n}} / 2000',
  promptResultChars: '{{n}} / 300',
  promptOptimize: '优化提示词',
  promptOptimizing: '正在优化提示词…',
  promptRestore: '恢复原文',
  promptAgain: '再优化一次',
  startGenerate: '开始生成 {{n}} 张',
  generating: '正在生成，约 15 秒',
  cancelTask: '取消',
  cancelRunning: '已经开始生成，不能取消了',
  retryThis: '重试这张',
  retryPersist: '重试保存',
  regeneratePaid: '重新生成（可能计费）',
  savedExpired: '临时地址不可用，需重新生成',
  confirmRegenerate: '重新生成将再次调用模型，可能产生费用。确定继续吗？',
  retryPersistHint: '重试保存不会再花钱',
  retryAllFailed: '重试全部失败',
  viewLarge: '查看大图',
  rerun: '再来一套',
  backToStep2: '回到第 2 步再调调',
  leaveConfirm: '生成中，可离开页面，回来还能看到',
  lightboxCounter: '{{index}} / {{total}}',
  lightboxPrev: '上一张',
  lightboxNext: '下一张',
  lightboxClose: '关闭',
  elapsed: '耗时 {{s}} 秒',
  // 记录详情
  detailReuse: '以此为基础再生成',
  detailReuseDone: '已把商品信息回填到工作台',
  detailPromptBefore: '原始',
  detailPromptAfter: '优化后',
  detailNoPrompt: '这条记录没有提示词快照',
  detailNoImages: '这条记录没有图片',
  detailTagTrimmed: '已压缩',
}

/** 简单取标签（未知键直接返回键名，便于暴露遗漏） */
export function ui(key, vars) {
  const v = UI[key]
  if (typeof v !== 'string') {
    if (isDev) console.error('[texts] 未知界面标签：', key)
    return key
  }
  return v.replace(/\{\{\s*(\w+)\s*\}\}/g, (_, name) =>
    vars && vars[name] !== undefined ? String(vars[name]) : '',
  )
}

/** 任务状态中文 */
export function taskStatusLabel(status) {
  return TASK_STATUS_LABEL[status] || status || ''
}

/** 菜单中文 */
export function menuLabel(menuId) {
  return MENU.labels[menuId] || menuId
}

/** 角色中文 */
export function roleLabel(role) {
  return ROLE_LABEL[role] || role || ''
}

/** 用户状态中文 */
export function userStatusLabel(status) {
  return USER_STATUS_LABEL[status] || status || ''
}

/** 记录类型中文：套图 · 5 张 / 单图（06 §3.2） */
export function recordTypeLabel(mode, total) {
  if (mode === 'set') {
    const n = Number(total)
    return Number.isFinite(n) && n > 0 ? ui('typeSet', { n }) : ui('set')
  }
  return ui('typeSingle')
}

const pad = (n) => String(n).padStart(2, '0')

/**
 * 传输层 ISO-8601 → 展示 `YYYY-MM-DD HH:mm`（SPEC-01 §3.4）。
 * 空值 / 非法值 → `—`，不显示英文异常。
 */
export function formatDateTime(value) {
  if (!value) return ui('dash')
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ui('dash')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 日期（不含时间）`YYYY-MM-DD` */
export function formatDate(value) {
  if (!value) return ui('dash')
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ui('dash')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** 百分比：null / 非法 → `—`（FR-STAT-007），否则保留 1 位小数 */
export function formatPercent(value) {
  if (value === null || value === undefined || value === '') return ui('dash')
  const n = Number(value)
  if (!Number.isFinite(n)) return ui('dash')
  return `${n.toFixed(1)}%`
}

/** 秒：null / 非法 → `—`，否则 1 位小数 + 单位 */
export function formatSeconds(value) {
  if (value === null || value === undefined || value === '') return ui('dash')
  const n = Number(value)
  if (!Number.isFinite(n)) return ui('dash')
  return ui('avgSecondsValue', { v: n.toFixed(1) })
}

/** 计数：null / 非法 → 0 */
export function formatCount(value) {
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}

/** 最近 N 天的日期范围（含今天），返回 { from, to } 的 `YYYY-MM-DD` */
export function lastDaysRange(days) {
  const to = new Date()
  const from = new Date(to.getTime() - (days - 1) * 24 * 60 * 60 * 1000)
  return { from: formatDate(from), to: formatDate(to) }
}
