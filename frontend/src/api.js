/**
 * axios 实例 + 统一错误归一化（SPEC-03 §2.3 / SPEC-01 §3.2）。
 *
 * 后端失败信封：{ code, textId, retryable, traceId, vars }
 * 前端任何调用只消费归一化后的 ApiError，不直接看 HTTP 状态码；
 * 组件里也不出现 HTTP 数字与英文异常名（06 §9.9 规则 1）。
 */
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { FALLBACK_TEXT_ID, hasText, render } from './texts'

const isDev = typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.DEV

export class ApiError extends Error {
  constructor(payload, status) {
    super(payload.textId || FALLBACK_TEXT_ID)
    this.name = 'ApiError'
    this.code = payload.code
    this.textId = payload.textId
    this.retryable = !!payload.retryable
    this.traceId = payload.traceId || ''
    this.vars = payload.vars || {}
    this.status = status || 0
  }

  /** 中文可读文案（永不出现状态码 / 异常名） */
  get readable() {
    return render(this.textId, this.vars)
  }
}

const http = axios.create({
  baseURL: '/api',
  withCredentials: true,
  timeout: 20000,
})

/* ── 401/403 的全局处理由 main.js 注入（避免 store/router 循环依赖） ── */
const authHandlers = {
  onUnauthorized: null, // ({ silent }) => void
  onForbidden: null, // (apiError) => void
}

export function registerAuthHandlers(handlers) {
  Object.assign(authHandlers, handlers)
}

function normalizeEnvelope(data, status) {
  if (data && typeof data === 'object' && typeof data.textId === 'string') {
    return {
      code: data.code,
      textId: data.textId,
      retryable: data.retryable,
      traceId: data.traceId,
      vars: data.vars || {},
    }
  }
  // 后端未起 / 代理 502 / 网关 HTML 错误页 / 404 空体：统一按系统错误处理
  // （SPEC-03 §2.3：5xx 与网络失败 → TXT-ERR-SYS-003）
  return {
    code: 'E-FE-NETWORK',
    textId: FALLBACK_TEXT_ID,
    retryable: status === 0 || status >= 500,
    traceId: '',
    vars: {},
  }
}

/** 后端未知 textId → 兜底 TXT-ERR-SYS-003，开发期 console 记录，绝不抛给调用方 */
function withKnownTextId(payload) {
  if (hasText(payload.textId)) return payload
  console.error('[api] 后端返回未登记的 textId，已兜底为', FALLBACK_TEXT_ID, '：', payload.textId)
  return { ...payload, textId: FALLBACK_TEXT_ID }
}

http.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const res = error && error.response
    const cfg = (error && error.config) || {}
    const url = String(cfg.url || '')
    const isLogin = url.includes('/auth/login')
    const silent = cfg.silentAuth === true

    const apiErr = new ApiError(withKnownTextId(normalizeEnvelope(res && res.data, res && res.status)), res && res.status)
    const status = apiErr.status

    if (!res || status === 0 || status >= 500) {
      // 网络 / 服务端故障：状态条与页面统一展示 TXT-ERR-SYS-003
      if (!silent && !isLogin) ElMessage.error(apiErr.readable)
      return Promise.reject(apiErr)
    }

    if (status === 401) {
      if (isLogin) {
        // 登录失败由 LoginView 在红字区展示，不跳转、不全局 toast
        return Promise.reject(apiErr)
      }
      // 路由守卫初始化 / 后端未就绪：静默清会话，由守卫跳转
      authHandlers.onUnauthorized && authHandlers.onUnauthorized({ silent })
      if (!silent) ElMessage.error(apiErr.readable)
      return Promise.reject(apiErr)
    }

    if (status === 403) {
      ElMessage.error(apiErr.readable)
      authHandlers.onForbidden && authHandlers.onForbidden(apiErr)
      // 归一化后的 ApiError 已在调用方手中；再抛一次原始错误会让调用方拿到未归一化的对象，
      // 所以这里无条件抛归一化后的实例（AC5：403 显示 TXT-ERR-403）。
      return Promise.reject(apiErr)
    }

    if (status === 429) {
      ElMessage.error(apiErr.readable)
      return Promise.reject(apiErr)
    }

    // 400 / 404 / 409 / 422：调用方决定展示位置（红字区 / 弹窗 / 空态），此处不重复 toast
    return Promise.reject(apiErr)
  },
)

/* ── 便捷方法：只返回业务对象 ─────────────────────────────── */

export const api = {
  get: (url, config) => http.get(url, config),
  post: (url, body, config) => http.post(url, body, config),
  patch: (url, body, config) => http.patch(url, body, config),
  delete: (url, config) => http.delete(url, config),
}

/** 生成幂等键（执行裁决 R6：POST /tasks、rerun、/admin/users 必须带） */
export function newIdempotencyKey() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export { isDev }
export default http
