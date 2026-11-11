export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
export const AUTH_TOKEN_KEY = 'authToken'

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  data?: string | object | ArrayBuffer
}

export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return new Promise((resolve, reject) => {
    uni.request({
      url: `${API_BASE_URL}${path}`,
      method: options.method || 'GET',
      data: options.data,
      header: {
        ...(uni.getStorageSync(AUTH_TOKEN_KEY)
          ? { Authorization: `Bearer ${uni.getStorageSync(AUTH_TOKEN_KEY)}` }
          : {}),
      },
      timeout: 15000,
      success: (response) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          resolve(response.data as T)
          return
        }
        if (response.statusCode === 401) {
          uni.removeStorageSync(AUTH_TOKEN_KEY)
          uni.removeStorageSync('currentUser')
        }
        const data = response.data as { detail?: string } | undefined
        reject(new Error(data?.detail || `请求失败：${response.statusCode}`))
      },
      fail: (error) => reject(new Error(error.errMsg || '无法连接后端')),
    })
  })
}

export function resolveAssetUrl(path: string | null | undefined) {
  if (!path) return ''
  if (/^https?:\/\//.test(path) || path.startsWith('data:') || path.startsWith('wxfile:')) return path
  return `${API_BASE_URL}${path}`
}
