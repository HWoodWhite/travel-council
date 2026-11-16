import type { AuthResponse, User } from '../../types/user'
import { ApiError, AUTH_TOKEN_KEY, request } from '../request'

const USER_KEY = 'currentUser'
const DEVICE_KEY = 'authDeviceId'
export const POST_ONBOARDING_ROUTE_KEY = 'postOnboardingRoute'
interface AuthSession { user: User; token: string }
let loginPromise: Promise<AuthSession> | null = null

export function isProfileComplete(user: User | null | undefined) {
  return Boolean(user?.nickname?.trim() && user.nickname !== '微信用户' && user.avatar_url && user.gender)
}

function getDeviceId() {
  const existing = uni.getStorageSync(DEVICE_KEY)
  if (existing) return String(existing)
  const id = `device-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`
  uni.setStorageSync(DEVICE_KEY, id)
  return id
}

function getLoginCode(): Promise<string> {
  return new Promise((resolve, reject) => {
    // #ifdef MP-WEIXIN
    uni.login({
      provider: 'weixin',
      success: (result) => result.code ? resolve(result.code) : reject(new Error('微信没有返回登录凭证')),
      fail: (error) => reject(new Error(error.errMsg || '微信登录失败')),
    })
    // #endif

    // #ifndef MP-WEIXIN
    resolve('local-h5-development')
    // #endif
  })
}

export async function ensureLogin(force = false): Promise<User> {
  const token = uni.getStorageSync(AUTH_TOKEN_KEY)
  const cachedUser = uni.getStorageSync(USER_KEY) as User | ''

  if (!loginPromise) {
    loginPromise = (async () => {
      if (!force && token && cachedUser) {
        let currentUser: User | undefined
        try {
          currentUser = await request<User>('/api/users/me')
        } catch {
          // Token may belong to a reset local database. Continue with a new login.
        }
        const latestToken = uni.getStorageSync(AUTH_TOKEN_KEY)
        if (latestToken && latestToken !== token) {
          throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
        }
        if (currentUser && latestToken === token) {
          uni.setStorageSync(USER_KEY, currentUser)
          return { user: currentUser, token }
        }
      }
      const loginToken = uni.getStorageSync(AUTH_TOKEN_KEY)
      const code = await getLoginCode()
      const result = await request<AuthResponse>('/api/auth/wechat', {
        method: 'POST',
        data: { code, device_id: getDeviceId() },
      })
      if (uni.getStorageSync(AUTH_TOKEN_KEY) !== loginToken) {
        throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
      }
      if (typeof result.access_token !== 'string' || !result.access_token.trim() || !result.user?.id) {
        throw new ApiError('登录未返回有效凭证，请重新读取。', { code: 'invalid_auth_response' })
      }
      uni.setStorageSync(AUTH_TOKEN_KEY, result.access_token)
      uni.setStorageSync(USER_KEY, result.user)
      return { user: result.user, token: result.access_token }
    })()
  }

  const attempt = loginPromise
  try {
    const session = await attempt
    if (!session.token || uni.getStorageSync(AUTH_TOKEN_KEY) !== session.token
      || getCachedUser()?.id !== session.user.id) {
      throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
    }
    return session.user
  } finally {
    if (loginPromise === attempt) loginPromise = null
  }
}

export function cacheCurrentUser(user: User) {
  uni.setStorageSync(USER_KEY, user)
}

export function getCachedUser() {
  return (uni.getStorageSync(USER_KEY) || null) as User | null
}
