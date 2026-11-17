import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const storage = new Map(), calls = [], events = []
let mode = 'development', failLogout = false, backendAccounts = []
globalThis.uni = {
  getStorageSync: key => storage.get(key) || '',
  setStorageSync: (key, value) => storage.set(key, value),
  removeStorageSync: key => storage.delete(key),
  getStorageInfoSync: () => ({ keys: [...storage.keys()] }),
  $emit: (...args) => events.push(args),
  login: options => options.success({ code: 'test-code' }),
  request: options => {
    calls.push(options)
    queueMicrotask(() => {
      if (options.url.endsWith('/development/accounts')) options.success({ statusCode: 200, data: { accounts: backendAccounts } })
      else if (options.url.endsWith('/config')) options.success({ statusCode: 200, data: { mode } })
      else if (options.url.endsWith('/logout')) {
        if (failLogout) options.fail({ errMsg: 'request:fail offline' })
        else options.success({ statusCode: 204 })
      } else if (options.url.endsWith('/wechat')) {
        const id = options.data.device_id
        options.success({ statusCode: 200, data: { access_token: `token:${id}`, auth_mode: mode, user: { id, nickname: `昵称:${id}` } } })
      } else options.success({ statusCode: 200, data: { id: 'original', nickname: '原账号' } })
    })
  },
}
beforeEach(() => {
  storage.clear(); calls.length = 0; events.length = 0; mode = 'development'; failLogout = false; backendAccounts = []
  storage.set('authToken', 'original-token')
  storage.set('currentUser', { id: 'original', nickname: '原账号' })
  storage.set('authDeviceId', 'device-original')
  storage.set('authMode', 'development')
})

test('logout revokes captured bearer, stops sync and clears session/private receipts but preserves device', async () => {
  for (const key of ['currentTripId', 'postOnboardingRoute', 'preferenceTemplate', 'preferenceTemplateNote', 'planning-v1:receipt', 'decisions-v1:receipt', 'revision-v1:receipt']) storage.set(key, 'private')
  const result = await sut.logout()
  assert.equal(result.revoked, true)
  assert.equal(calls[0].header.Authorization, 'Bearer original-token')
  assert.equal(sut.isExplicitlyLoggedOut(), true)
  assert.equal(storage.get('authDeviceId'), 'device-original')
  assert.deepEqual(sut.getTestAccounts(), [{ deviceId: 'device-original', label: '原账号', userId: 'original' }])
  for (const key of ['authToken', 'currentUser', 'currentTripId', 'postOnboardingRoute', 'preferenceTemplate', 'preferenceTemplateNote', 'planning-v1:receipt', 'decisions-v1:receipt', 'revision-v1:receipt']) assert.equal(storage.has(key), false, key)
  assert.deepEqual(events, [['auth-state-changed', false]])
  await assert.rejects(sut.ensureLogin(), { code: 'explicitly_logged_out' })
  assert.equal(calls.length, 1, 'background ensureLogin cannot silently sign in again')
})

test('offline logout still blocks local login and reports server revocation unconfirmed', async () => {
  failLogout = true
  assert.deepEqual(await sut.logout(), { revoked: false })
  assert.equal(storage.has('authToken'), false)
  await assert.rejects(sut.ensureLogin(), { code: 'explicitly_logged_out' })
})

test('explicit login can create a second development identity and switch back to the original', async () => {
  await sut.logout()
  const second = await sut.loginExplicitly(undefined, true)
  assert.notEqual(second.id, 'device-original')
  assert.equal(sut.getTestAccounts().length, 2)
  await sut.logout()
  const original = await sut.loginExplicitly('device-original')
  assert.equal(original.id, 'device-original')
  assert.equal(sut.getSelectedTestAccount(), 'device-original')
  assert.equal(sut.isExplicitlyLoggedOut(), false)
})

test('formal WeChat mode rejects any request to select a local test identity', async () => {
  await sut.logout(); mode = 'wechat'
  await assert.rejects(sut.loginExplicitly('device-original'), /在微信中切换账号/)
  assert.equal(sut.isExplicitlyLoggedOut(), true)
  assert.equal(calls.filter(call => call.url.endsWith('/wechat')).length, 0)
})

test('old backend-only test account can be selected without knowing its original device id', async () => {
  await sut.logout()
  const identity_key = 'local-user:' + 'a'.repeat(24)
  backendAccounts = [{ identity_key, nickname: '旧上海账号', user_id: 'old-shanghai-user' }]
  const accounts = await sut.loadTestAccounts()
  assert.equal(accounts.length, 2)
  assert.ok(accounts.some(account => account.deviceId === identity_key && account.label.includes('旧上海账号')))
  const user = await sut.loginExplicitly(identity_key)
  assert.equal(calls.findLast(call => call.url.endsWith('/wechat')).data.device_id, identity_key)
  assert.equal(user.id, identity_key)
})

test('backend account list merges known users without duplication and rejects non-development keys', async () => {
  await sut.logout()
  backendAccounts = [
    { identity_key: 'local-user:' + 'a'.repeat(24), nickname: '原账号', user_id: 'original' },
    { identity_key: 'real-wechat-identity', nickname: '正式账号', user_id: 'formal-user' },
  ]
  assert.deepEqual(await sut.loadTestAccounts(), [{ deviceId: 'device-original', label: '原账号', userId: 'original' }])
  await sut.getAuthMode()
  mode = 'wechat'; await sut.getAuthMode()
  const before = calls.length
  assert.deepEqual(await sut.loadTestAccounts(), [])
  assert.equal(calls.length, before, 'formal mode does not request the development account list')
})

test('formal login never sends a cached development selector and preserves it for later testing', async () => {
  await sut.logout()
  const selector = 'local-user:' + 'a'.repeat(24)
  storage.set('authDeviceId', selector)
  storage.set('authTestAccounts', [{ deviceId: selector, label: '旧测试账号' }])
  mode = 'wechat'
  await sut.loginExplicitly()
  const data = calls.findLast(call => call.url.endsWith('/wechat')).data
  assert.equal(data.code, 'test-code')
  assert.match(data.device_id, /^wechat-device-/)
  assert.equal(storage.get('authDeviceId'), selector)
  assert.deepEqual(sut.getTestAccounts(), [{ deviceId: selector, label: '旧测试账号' }])
})

test('expired development cache can reauthenticate through formal WeChat without repeated selector rejection', async (t) => {
  const selector = 'local-user:' + 'b'.repeat(24)
  storage.set('authDeviceId', selector)
  const original = uni.request
  t.after(() => { uni.request = original })
  uni.request = options => {
    calls.push(options)
    queueMicrotask(() => {
      if (options.url.endsWith('/me')) options.success({ statusCode: 401, data: { detail: '旧会话失效' } })
      else if (options.url.endsWith('/config')) options.success({ statusCode: 200, data: { mode: 'wechat' } })
      else options.success({ statusCode: 200, data: { access_token: 'formal-token', auth_mode: 'wechat', user: { id: 'formal-user' } } })
    })
  }
  assert.equal((await sut.ensureLogin()).id, 'formal-user')
  assert.equal(calls.length, 3, 'one verification, one mode check, one formal login')
  const request = calls.find(call => call.url.endsWith('/wechat'))
  assert.match(request.data.device_id, /^wechat-device-/)
  assert.equal(request.data.code, 'test-code')
  assert.equal(storage.get('authDeviceId'), selector)
})

test('local preference templates are scoped to the account and restored only on its next login', async () => {
  // Use the fake server's stable id for the original identity.
  storage.set('currentUser', { id: 'device-original', nickname: '原账号' })
  storage.set('preferenceTemplateNote', '原账号自己的偏好')
  storage.set('preferenceTemplate', { budgetText: '3000' })
  await sut.logout()
  await sut.loginExplicitly(undefined, true)
  assert.equal(storage.has('preferenceTemplateNote'), false)
  storage.set('preferenceTemplateNote', '第二个账号的偏好')
  await sut.logout()
  await sut.loginExplicitly('device-original')
  assert.equal(storage.get('preferenceTemplateNote'), '原账号自己的偏好')
  assert.deepEqual(storage.get('preferenceTemplate'), { budgetText: '3000' })
})

test('a late login response after logout cannot restore the old session', async (t) => {
  storage.delete('authToken'); storage.delete('currentUser')
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = options => pending.push(options)
  const login = sut.ensureLogin()
  const rejected = assert.rejects(login, { code: 'auth_session_changed' })
  while (!pending.length) await Promise.resolve()
  await sut.logout()
  pending[0].success({ statusCode: 200, data: { access_token: 'old-returning-token', user: { id: 'old-user' } } })
  await rejected
  assert.equal(storage.has('authToken'), false)
  assert.equal(storage.has('currentUser'), false)
})

test('a late private read after logout is rejected instead of showing another account data', async (t) => {
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = options => pending.push(options)
  const read = sut.request('/api/trips')
  const rejected = assert.rejects(read, { code: 'auth_session_changed' })
  const out = sut.logout()
  pending[1].success({ statusCode: 204 })
  await out
  pending[0].success({ statusCode: 200, data: ['private-old-trip'] })
  await rejected
})
