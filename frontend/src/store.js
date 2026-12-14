/**
 * Pinia stores。
 *  - useSessionStore：登录态 / 权限菜单（唯一权限真源，来自后端 /auth/me 与 /auth/login）
 *  - useWorkbenchStore：三步向导状态 + 套图轮询生命周期（T-005）
 */
import { defineStore } from 'pinia'
import { api } from './api'
import { MENU, STEP_INFO, STEP_ORDER, TERMINAL_TASK_STATUS } from './texts'

export const useSessionStore = defineStore('session', {
  state: () => ({
    user: null,
    menus: [],
    initialized: false,
    loading: false,
  }),
  getters: {
    isLoggedIn: (s) => !!s.user,
    permittedMenus: (s) => MENU.order.filter((id) => s.menus.includes(id)),
  },
  actions: {
    applySession(data) {
      this.user = (data && data.user) || null
      this.menus = (data && data.permissions && data.permissions.menus) || []
      this.initialized = true
    },
    clear() {
      this.user = null
      this.menus = []
      this.initialized = true
    },
    markUnavailable() {
      this.user = null
      this.menus = []
      this.initialized = true
    },
    hasMenu(menuId) {
      return this.menus.includes(menuId)
    },
    async ensureLoaded() {
      if (this.initialized) return this.isLoggedIn
      if (this.loading) return this.isLoggedIn
      this.loading = true
      try {
        const data = await api.get('/auth/me', { silentAuth: true })
        this.applySession(data)
      } catch (error) {
        if (error && error.status === 0) this.markUnavailable()
        else this.clear()
      } finally {
        this.loading = false
      }
      return this.isLoggedIn
    },
    async login(username, password) {
      const data = await api.post('/auth/login', { username, password })
      this.applySession(data)
      return data
    },
    async logout() {
      try {
        await api.post('/auth/logout', null, { silentAuth: true })
      } catch {
        // 退出失败也要清本地会话，保证刷新回登录页
      } finally {
        this.clear()
      }
    },
  },
})

const PROFILE_FIELDS = [
  'category',
  'subject',
  'colors',
  'material',
  'parts',
  'sellingPoints',
  'targetUser',
]

function emptyProfile() {
  return {
    category: '',
    subject: '',
    colors: [],
    material: '',
    parts: [],
    sellingPoints: [],
    targetUser: '',
    source: 'manual',
    fieldSources: {},
  }
}

function emptyCard(stepCode) {
  return {
    stepCode,
    stepName: STEP_INFO[stepCode] ? STEP_INFO[stepCode].imageName : stepCode,
    title: '',
    intent: '',
    note: '',
  }
}

export const useWorkbenchStore = defineStore('workbench', {
  state: () => ({
    // ── 向导 ────────────────────────────────────────────────
    current: 1, // 1 | 2 | 3
    profileId: null,
    profile: emptyProfile(),
    uploads: [], // 参考图（非截图）
    planInputs: [], // 截图，只做策划输入
    extractState: 'idle', // idle | loading | done | low | failed
    extractMessageIds: [], // 后端 messages[]（TXT-EXTRACT-004/005、TXT-UPLOAD-010）
    screenshotNotice: false, // 上传区上方黄条 TXT-UPLOAD-011
    cards: [],
    planFallback: false,
    planLoading: false,
    mode: 'set', // set | single
    singlePrompt: '',
    promptPrev: '', // 优化前原文（四动作）
    optimizedPromptId: null,
    optimizing: false,
    sizeTier: '2K',
    aspect: '3:4',
    outputFormat: 'jpeg',
    // ── 任务与轮询 ──────────────────────────────────────────
    taskId: null,
    taskStatus: null,
    progress: null,
    previousTask: null, // 「再来一套」保留的原结果
    polling: false,
    pollFails: 0,
    heartbeat: 'ok', // ok | retry | down
    submitting: false,
    idemKey: '',
    retryingImageId: null,
    // ── 灯箱 ────────────────────────────────────────────────
    lightboxIndex: -1,
  }),

  getters: {
    isTerminal: (s) => TERMINAL_TASK_STATUS.includes(s.taskStatus),
    cardCount: (s) => (s.mode === 'single' ? 1 : s.cards.length),
    images: (s) => (s.progress && Array.isArray(s.progress.images) ? s.progress.images : []),
    succeededImages() {
      return this.images.filter((i) => i.status === 'succeeded')
    },
    hasFailed: (s) => s.images.some((i) => i.status === 'failed'),
    hasPersistFailed: (s) => s.images.some((i) => i.status === 'persist_failed'),
    allDone: (s) =>
      TERMINAL_TASK_STATUS.includes(s.taskStatus) &&
      s.images.length > 0 &&
      s.images.every((i) => ['succeeded', 'failed', 'persist_failed', 'cancelled'].includes(i.status)),
    /** 收尾文案按结果判定（06 §2.3） */
    finishTextId(s) {
      if (!s.images.length) return ''
      const ok = s.images.filter((i) => i.status === 'succeeded').length
      const persist = s.images.filter((i) => i.status === 'persist_failed').length
      const total = s.images.length
      if (persist > 0 && ok + persist === total) return 'TXT-GEN-023'
      if (ok === total) return 'TXT-GEN-020'
      if (ok === 0 && persist === 0) return 'TXT-GEN-022'
      return 'TXT-GEN-021'
    },
  },

  actions: {
    // ── 草稿 ────────────────────────────────────────────────
    applyProfile(payload) {
      const p = (payload && payload.profile) || {}
      const next = emptyProfile()
      PROFILE_FIELDS.forEach((k) => {
        if (Array.isArray(next[k])) next[k] = Array.isArray(p[k]) ? [...p[k]] : []
        else next[k] = typeof p[k] === 'string' ? p[k] : ''
      })
      next.source = p.source || 'manual'
      // 后端没回 fieldSources 时保留当前值，避免把已有的「自动/文本」标记冲掉
      next.fieldSources =
        p.fieldSources && typeof p.fieldSources === 'object'
          ? { ...this.profile.fieldSources, ...p.fieldSources }
          : { ...this.profile.fieldSources }
      this.profile = next
      this.profileId = p.id || this.profileId
    },

    /**
     * 抽取结果写入草稿，并把**实际带值**的字段标记为「自动」（FR-INFO-016）。
     * 已有手动改过的字段不覆盖标记（用户改过的就是「手动」）。
     */
    applyExtractFields(fields) {
      const src = fields || {}
      const sources = { ...this.profile.fieldSources }
      PROFILE_FIELDS.forEach((k) => {
        const v = src[k]
        const has = Array.isArray(v) ? v.length > 0 : String(v || '').trim() !== ''
        if (!has) return
        this.profile[k] = Array.isArray(v) ? [...v] : v
        if (sources[k] !== 'manual') sources[k] = 'auto'
      })
      this.profile.fieldSources = sources
      this.profile.source = 'image_extract'
    },

    async loadProfile() {
      const data = await api.get('/profile')
      this.applyProfile(data)
      return data
    },

    /** 只写入被勾选的字段（AC-INFO-21：未勾选的键不出现在请求体里） */
    async patchProfile(partial) {
      const body = { ...(partial || {}) }
      if (this.profileId) body.profileId = this.profileId
      const data = await api.patch('/profile', body)
      // 部分字段也同步到本地草稿，避免界面与后端不一致
      PROFILE_FIELDS.forEach((k) => {
        if (Object.prototype.hasOwnProperty.call(partial || {}, k)) {
          this.profile[k] = partial[k]
          this.profile.fieldSources = { ...this.profile.fieldSources, [k]: 'manual' }
        }
      })
      if (data && data.profileId) this.profileId = data.profileId
      return data
    },

    // ── 上传图 ──────────────────────────────────────────────
    setUploads(references, planInputs) {
      this.uploads = Array.isArray(references) ? references.map((u, i) => ({ ...u, position: u.position ?? i + 1 })) : []
      this.planInputs = Array.isArray(planInputs) ? planInputs : []
      if (this.planInputs.length) this.screenshotNotice = true
    },

    addAccepted(items) {
      const list = Array.isArray(items) ? items : []
      list.forEach((item) => {
        if (item.isScreenshot) this.planInputs.push(item)
        else this.uploads.push(item)
      })
      this.reindexUploads()
    },

    reindexUploads() {
      this.uploads = this.uploads.map((u, i) => ({ ...u, position: i + 1 }))
    },

    removeUpload(id) {
      this.uploads = this.uploads.filter((u) => u.id !== id)
      this.planInputs = this.planInputs.filter((u) => u.id !== id)
      this.reindexUploads()
    },

    // ── 卖点卡片 ────────────────────────────────────────────
    /**
     * 写入策划卡片。SPEC §4.3 / AC-GEN-02：5 个 stepCode 必须
     * **各出现且仅出现一次**，且只能来自 SET_STEP_CODE 固定 5 步。
     * 后端返回重复或未知代码时丢弃后者，并用固定图名覆盖（图名不由模型生成）。
     */
    setCards(steps, fallback) {
      const seen = new Set()
      const list = []
      ;(Array.isArray(steps) ? steps : []).forEach((s) => {
        const code = s && s.stepCode
        if (!STEP_ORDER.includes(code) || seen.has(code)) return
        seen.add(code)
        list.push({
          stepCode: code,
          stepName: STEP_INFO[code].imageName,
          title: s.title || '',
          intent: s.intent || '',
          note: s.note || '',
        })
      })
      // 合法集合不足 5 且后端没声明兜底 → 仍按固定的剩余步骤补空卡，保证集合完整
      if (!fallback && list.length && list.length < STEP_ORDER.length) {
        STEP_ORDER.forEach((code) => {
          if (!seen.has(code)) {
            seen.add(code)
            list.push({ stepCode: code, stepName: STEP_INFO[code].imageName, title: '', intent: '', note: '' })
          }
        })
        // 恢复成固定叙事顺序
        list.sort((a, b) => STEP_ORDER.indexOf(a.stepCode) - STEP_ORDER.indexOf(b.stepCode))
      }
      this.cards = list.map((c, i) => ({ ...c, position: i + 1 }))
      this.planFallback = !!fallback
    },

    /** 内置兜底策划（07 §4.5 的 5 步图名；仅在完全无法请求后端时避免白屏） */
    fallbackCards() {
      this.cards = STEP_ORDER.map((code) => emptyCard(code))
      this.planFallback = true
    },

    removeCard(stepCode) {
      this.cards = this.cards
        .filter((c) => c.stepCode !== stepCode)
        .map((c, i) => ({ ...c, position: i + 1 }))
    },

    moveCard(from, to) {
      if (from === to || from < 0 || to < 0 || from >= this.cards.length || to >= this.cards.length) return
      const list = [...this.cards]
      const [item] = list.splice(from, 1)
      list.splice(to, 0, item)
      this.cards = list.map((c, i) => ({ ...c, position: i + 1 }))
    },

    // ── 任务 / 轮询 ─────────────────────────────────────────
    resetTask() {
      this.stopPolling()
      this.taskId = null
      this.taskStatus = null
      this.progress = null
      this.pollFails = 0
      this.heartbeat = 'ok'
      this.idemKey = ''
      this.lightboxIndex = -1
    },

    startTask(taskId, status, previous) {
      this.taskId = taskId
      this.taskStatus = status || 'queued'
      this.progress = null
      if (previous) this.previousTask = previous
    },

    /**
     * 单一定时器轮询（SPEC-03 §4.4.1）：1.5s，终态停止；
     * 连续 3 次失败转红但继续重试。`onUpdate` 由页面注入（避免 store 依赖 ElfMessage）。
     */
    startPolling(onUpdate) {
      this.stopTimer()
      this.pollFails = 0
      this.heartbeat = 'ok'
      this.polling = true
      const tick = async () => {
        if (!this.taskId) return
        try {
          const p = await api.get(`/tasks/${this.taskId}/progress`, {
            silentAuth: true,
            timeout: 10000,
          })
          this.progress = p
          this.taskStatus = p.status || this.taskStatus
          this.pollFails = 0
          this.heartbeat = 'ok'
          if (onUpdate) onUpdate(p)
          if (TERMINAL_TASK_STATUS.includes(p.status)) {
            // 终态：确认没有进行中的重试后停止
            const busy = (p.images || []).some((i) =>
              ['queued', 'generating', 'uploading'].includes(i.status),
            )
            if (!busy) this.stopPolling()
          }
        } catch (error) {
          this.pollFails += 1
          this.heartbeat = this.pollFails >= 3 ? 'down' : 'retry'
          // 任务不存在 / 无权限：停止轮询，避免无限打接口
          if (error && (error.status === 403 || error.status === 404)) this.stopPolling()
        }
      }
      tick()
      this.poller = setInterval(tick, 1500)
    },

    stopTimer() {
      if (this.poller) {
        clearInterval(this.poller)
        this.poller = null
      }
      this.polling = false
    },

    stopPolling() {
      this.stopTimer()
      this.pollFails = 0
      this.heartbeat = 'ok'
    },
  },
})
