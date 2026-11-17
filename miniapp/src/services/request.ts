import { parseApiError, parseNetworkError } from './api-error'

export { ApiError } from './api-error'

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
export const AUTH_TOKEN_KEY = 'authToken'

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  data?: string | object | ArrayBuffer
  allowSessionChange?: boolean
}

export type QueryValue = string | number | boolean | null | undefined

/** Does not rely on URLSearchParams, which is unavailable in some mini-program runtimes. */
export function withQuery(path: string, params: Record<string, QueryValue>): string {
  const query = Object.entries(params)
    .filter(([, value]) => value !== undefined && value !== null)
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
    .join('&')
  if (!query) return path
  const separator = path.includes('?') ? (/[?&]$/.test(path) ? '' : '&') : '?'
  return `${path}${separator}${query}`
}

export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const token = uni.getStorageSync(AUTH_TOKEN_KEY)
  return new Promise((resolve, reject) => {
    uni.request({
      url: `${API_BASE_URL}${path}`,
      method: options.method || 'GET',
      data: options.data,
      header: {
        ...(token
          ? { Authorization: `Bearer ${token}` }
          : {}),
      },
      timeout: 15000,
      success: (response) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          if (token && !options.allowSessionChange && uni.getStorageSync(AUTH_TOKEN_KEY) !== token) {
            reject(parseApiError(401, { detail: { code: 'auth_session_changed', message: '登录状态已变化，请重新读取。' } }))
            return
          }
          resolve(response.data as T)
          return
        }
        // A late response belongs to the session that sent this request.
        if (response.statusCode === 401 && token && uni.getStorageSync(AUTH_TOKEN_KEY) === token) {
          uni.removeStorageSync(AUTH_TOKEN_KEY)
          uni.removeStorageSync('currentUser')
        }
        reject(parseApiError(response.statusCode, response.data))
      },
      fail: (error) => reject(parseNetworkError(error)),
    })
  })
}

export function resolveAssetUrl(path: string | null | undefined) {
  if (!path) return ''
  if (/^https?:\/\//.test(path) || path.startsWith('data:') || path.startsWith('wxfile:')) return path
  return `${API_BASE_URL}${path}`
}
