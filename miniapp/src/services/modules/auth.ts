import type { AuthResponse, User } from '../../types/user'
import { AUTH_TOKEN_KEY, request } from '../request'

const USER_KEY = 'currentUser'
const DEVICE_KEY = 'authDeviceId'
export const POST_ONBOARDING_ROUTE_KEY = 'postOnboardingRoute'
let loginPromise: Promise<User> | null = null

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
  if (loginPromise) return loginPromise

  loginPromise = (async () => {
    if (!force && token && cachedUser) {
      try {
        const currentUser = await request<User>('/api/users/me')
        uni.setStorageSync(USER_KEY, currentUser)
        return currentUser
      } catch {
        // Token may belong to a reset local database. Continue with a new login.
      }
    }
    const code = await getLoginCode()
    const result = await request<AuthResponse>('/api/auth/wechat', {
      method: 'POST',
      data: { code, device_id: getDeviceId() },
    })
    uni.setStorageSync(AUTH_TOKEN_KEY, result.access_token)
    uni.setStorageSync(USER_KEY, result.user)
    return result.user
  })()

  try {
    return await loginPromise
  } finally {
    loginPromise = null
  }
}

export function cacheCurrentUser(user: User) {
  uni.setStorageSync(USER_KEY, user)
}

export function getCachedUser() {
  return (uni.getStorageSync(USER_KEY) || null) as User | null
}
