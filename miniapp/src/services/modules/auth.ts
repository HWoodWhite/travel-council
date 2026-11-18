import type { AuthResponse, User } from '../../types/user'
import { ApiError, API_BASE_URL, AUTH_TOKEN_KEY, request } from '../request'

const USER_KEY = 'currentUser'
const DEVICE_KEY = 'authDeviceId'
const LOGGED_OUT_KEY = 'authExplicitlyLoggedOut'
const MODE_KEY = 'authMode'
const TEST_ACCOUNTS_KEY = 'authTestAccounts'
const LOCAL_USER_DATA_KEY = 'authUserLocalData'
const LOCAL_USER_DATA_PREFIX = `${API_BASE_URL}:`
const TEMPLATE_KEYS = ['preferenceTemplate', 'preferenceTemplateNote']
export const AUTH_STATE_EVENT = 'auth-state-changed'
export const POST_ONBOARDING_ROUTE_KEY = 'postOnboardingRoute'
interface AuthSession { user: User; token: string }
let loginPromise: Promise<AuthSession> | null = null
let sessionEpoch = 0

export function isExplicitlyLoggedOut() {
  return uni.getStorageSync(LOGGED_OUT_KEY) === true
}

export async function getAuthMode(): Promise<'development' | 'wechat'> {
  const config = await request<{ mode: 'development' | 'wechat' }>('/api/auth/config')
  if (!['development', 'wechat'].includes(config.mode)) throw new Error('无法确认登录方式，请重试')
  uni.setStorageSync(MODE_KEY, config.mode)
  rememberTestAccount(getCachedUser() || undefined)
  return config.mode
}

export function isProfileComplete(user: User | null | undefined) {
  return Boolean(user?.nickname?.trim() && user.nickname !== '微信用户' && user.gender
    && (user.avatar_url || uni.getStorageSync(MODE_KEY) === 'development'))
}

function getDeviceId() {
  const existing = uni.getStorageSync(DEVICE_KEY)
  if (existing) return String(existing)
  const id = `device-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`
  uni.setStorageSync(DEVICE_KEY, id)
  return id
}

async function loginDeviceId(): Promise<string> {
  const selected = getDeviceId()
  if (!selected.startsWith('local-user:') || await getAuthMode() === 'development') return selected
  // Keep the local testing selector for a future switch back, but never send
  // it to a formal WeChat login. Formal identity comes only from wx.login's code.
  const key = 'authWechatDeviceId'
  const existing = uni.getStorageSync(key)
  if (existing) return String(existing)
  const neutral = `wechat-device-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`
  uni.setStorageSync(key, neutral)
  return neutral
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
  if (isExplicitlyLoggedOut()) {
    throw new ApiError('你已退出登录，请点击登录后继续。', { code: 'explicitly_logged_out' })
  }
  const token = uni.getStorageSync(AUTH_TOKEN_KEY)
  const cachedUser = uni.getStorageSync(USER_KEY) as User | ''
  const epoch = sessionEpoch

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
        if (epoch !== sessionEpoch || isExplicitlyLoggedOut() || latestToken && latestToken !== token) {
          throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
        }
        if (currentUser && latestToken === token) {
          uni.setStorageSync(USER_KEY, currentUser)
          return { user: currentUser, token }
        }
      }
      const loginToken = uni.getStorageSync(AUTH_TOKEN_KEY)
      if (epoch !== sessionEpoch || isExplicitlyLoggedOut()) {
        throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
      }
      const code = await getLoginCode()
      const deviceId = await loginDeviceId()
      if (epoch !== sessionEpoch || isExplicitlyLoggedOut() || uni.getStorageSync(AUTH_TOKEN_KEY) !== loginToken) {
        throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
      }
      const result = await request<AuthResponse>('/api/auth/wechat', {
        method: 'POST',
        data: { code, device_id: deviceId },
      })
      if (epoch !== sessionEpoch || isExplicitlyLoggedOut() || uni.getStorageSync(AUTH_TOKEN_KEY) !== loginToken) {
        throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
      }
      if (typeof result.access_token !== 'string' || !result.access_token.trim() || !result.user?.id) {
        throw new ApiError('登录未返回有效凭证，请重新读取。', { code: 'invalid_auth_response' })
      }
      uni.setStorageSync(AUTH_TOKEN_KEY, result.access_token)
      uni.setStorageSync(USER_KEY, result.user)
      restoreLocalUserData(result.user.id)
      if (result.auth_mode) uni.setStorageSync(MODE_KEY, result.auth_mode)
      rememberTestAccount(result.user)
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
  if (isExplicitlyLoggedOut()) return
  uni.setStorageSync(USER_KEY, user)
  rememberTestAccount(user)
}

export function getCachedUser() {
  return (uni.getStorageSync(USER_KEY) || null) as User | null
}

interface TestAccount { deviceId: string; label: string; userId?: string }

function localUserData() {
  const stored = uni.getStorageSync(LOCAL_USER_DATA_KEY)
  return stored && typeof stored === 'object' && !Array.isArray(stored) ? stored as Record<string, Record<string, unknown>> : {}
}

function saveLocalUserData() {
  const user = getCachedUser()
  if (!user?.id) return
  const data = localUserData()
  data[LOCAL_USER_DATA_PREFIX + user.id] = Object.fromEntries(TEMPLATE_KEYS.map((key) => [key, uni.getStorageSync(key)]))
  uni.setStorageSync(LOCAL_USER_DATA_KEY, data)
}

function restoreLocalUserData(userId: string) {
  const data = localUserData()[LOCAL_USER_DATA_PREFIX + userId]
  TEMPLATE_KEYS.forEach((key) => {
    if (data && data[key]) uni.setStorageSync(key, data[key])
    else uni.removeStorageSync(key)
  })
}

function rememberTestAccount(user?: User) {
  if (uni.getStorageSync(MODE_KEY) !== 'development') return
  const deviceId = getDeviceId()
  const accounts = getTestAccounts()
  const existing = accounts.find((account) => account.deviceId === deviceId)
  const label = user?.nickname && user.nickname !== '微信用户' ? user.nickname : existing?.label || `测试身份 ${accounts.length + 1}`
  if (existing) existing.label = label
  else accounts.push({ deviceId, label })
  if (user?.id) accounts.find((account) => account.deviceId === deviceId)!.userId = user.id
  uni.setStorageSync(TEST_ACCOUNTS_KEY, accounts)
}

export function getTestAccounts(): TestAccount[] {
  const stored = uni.getStorageSync(TEST_ACCOUNTS_KEY)
  return Array.isArray(stored) ? stored.filter((item) => item && typeof item.deviceId === 'string' && typeof item.label === 'string') : []
}

export function getSelectedTestAccount() {
  return String(uni.getStorageSync(DEVICE_KEY) || '')
}

/** Existing local development users remain selectable after a rebuild/cache reset. */
export async function loadTestAccounts(): Promise<TestAccount[]> {
  if (uni.getStorageSync(MODE_KEY) !== 'development') return []
  const local = getTestAccounts()
  let response: { accounts: Array<{ identity_key: string; nickname: string; user_id: string }> }
  try {
    response = await request('/api/auth/development/accounts')
  } catch (error) {
    // Older servers and implicit development fallback retain their local list;
    // the server alone decides whether existing-account selectors are enabled.
    if (error instanceof ApiError && [403, 404].includes(error.statusCode || 0)) return local
    throw error
  }
  if (!Array.isArray(response.accounts)) throw new Error('测试账号列表格式错误，请重新读取')
  for (const account of response.accounts) {
    if (!account || !/^local-user:[a-f0-9]{24}$/.test(account.identity_key)
      || typeof account.nickname !== 'string' || !account.user_id) continue
    if (local.some((saved) => saved.userId === account.user_id || saved.deviceId === account.identity_key)) continue
    local.push({ deviceId: account.identity_key, label: `${account.nickname || '微信用户'} · ${account.user_id.slice(-6)}`, userId: account.user_id })
  }
  uni.setStorageSync(TEST_ACCOUNTS_KEY, local)
  return local
}

/** Only explicit login may end a user's signed-out state. */
export async function loginExplicitly(testDeviceId?: string, createTestAccount = false): Promise<User> {
  if (testDeviceId || createTestAccount) {
    if (await getAuthMode() !== 'development') throw new Error('当前使用微信登录，请在微信中切换账号后重新登录。')
    if (!isExplicitlyLoggedOut()) throw new Error('请先退出当前登录')
    if (testDeviceId && !getTestAccounts().some((account) => account.deviceId === testDeviceId)) {
      throw new Error('请选择本机保存的测试身份')
    }
    uni.setStorageSync(DEVICE_KEY, createTestAccount
      ? `device-${Date.now()}-${Math.random().toString(36).slice(2, 12)}` : testDeviceId)
  }
  uni.removeStorageSync(LOGGED_OUT_KEY)
  try {
    const user = await ensureLogin()
    uni.$emit?.(AUTH_STATE_EVENT, true)
    return user
  } catch (error) {
    uni.setStorageSync(LOGGED_OUT_KEY, true)
    throw error
  }
}

export async function logout(): Promise<{ revoked: boolean }> {
  rememberTestAccount(getCachedUser() || undefined)
  saveLocalUserData()
  const token = uni.getStorageSync(AUTH_TOKEN_KEY)
  // Capture this session's bearer before clearing it; responses from earlier
  // login/read requests must never restore the signed-out account.
  const revocation = token ? request('/api/auth/logout', { method: 'POST', allowSessionChange: true }) : Promise.resolve()
  sessionEpoch += 1
  loginPromise = null
  uni.setStorageSync(LOGGED_OUT_KEY, true)
  const keys = ['authToken', USER_KEY, POST_ONBOARDING_ROUTE_KEY, 'currentTripId', 'preferenceTemplate', 'preferenceTemplateNote']
  const allKeys = typeof uni.getStorageInfoSync === 'function' ? uni.getStorageInfoSync().keys : []
  for (const key of allKeys) {
    if (/^(planning-v1:|decisions-v1:|revision-v1:)/.test(key)) keys.push(key)
  }
  for (const key of keys) uni.removeStorageSync(key)
  uni.$emit?.(AUTH_STATE_EVENT, false)
  try {
    await revocation
    return { revoked: true }
  } catch (error) {
    // A token already rejected by the server is also no longer a usable session.
    return { revoked: error instanceof ApiError && error.statusCode === 401 }
  }
}
