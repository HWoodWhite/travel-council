import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { loadApi } from './load-api.mjs'

// Use the existing Vite dependency to load the real TS modules. No app, server,
// new test dependency, generated source file, or database is needed.
const sut = await loadApi()

const storage = new Map()
const calls = []
let response
let networkFailure
globalThis.uni = {
  getStorageSync: (key) => storage.get(key) || '',
  setStorageSync: (key, value) => storage.set(key, value),
  removeStorageSync: (key) => storage.delete(key),
  login: (options) => options.success({ code: 'stub-login-code' }),
  request: (options) => {
    calls.push(options)
    queueMicrotask(() => networkFailure ? options.fail(networkFailure) : options.success(response))
  },
}

beforeEach(() => {
  storage.clear()
  calls.length = 0
  networkFailure = undefined
  response = { statusCode: 200, data: { marker: 'server-result' } }
})

test('legacy errors remain Error instances with a readable message and HTTP status', async () => {
  response = { statusCode: 404, data: { detail: '旅行不存在' } }
  await assert.rejects(sut.request('/missing'), (error) => {
    assert.ok(error instanceof Error)
    assert.ok(error instanceof sut.ApiError)
    assert.equal(error.message, '旅行不存在')
    assert.equal(error.statusCode, 404)
    return true
  })
})

test('business errors preserve code and node-linked validation issues', async () => {
  const issue = { code: 'budget_exceeded', severity: 'error', message: '预算不足', node_id: 'node-1' }
  const detail = { code: 'validation_failed', message: '修改未通过校验', issues: [issue] }
  response = { statusCode: 422, data: { detail } }
  await assert.rejects(sut.request('/plan'), (error) => {
    assert.equal(error.code, 'validation_failed')
    assert.equal(error.message, detail.message)
    assert.deepEqual(error.issues, [issue])
    assert.strictEqual(error.detail, detail)
    return true
  })
})

test('FastAPI 422 arrays retain field locations, numeric indexes and raw metadata', async () => {
  const issue = { loc: ['body', 'plan', 'days', 0], msg: 'Field required', type: 'missing', input: {} }
  response = { statusCode: 422, data: { detail: [issue] } }
  await assert.rejects(sut.request('/invalid'), (error) => {
    assert.equal(error.message, 'body.plan.days.0: Field required')
    assert.deepEqual(error.issues, [issue])
    return true
  })
})

test('empty business messages can fall back to validation messages', () => {
  const issue = { code: 'time_overlap', severity: 'error', message: '节点时间重叠', node_id: null }
  assert.equal(sut.parseApiError(422, { detail: { issues: [issue] } }).message, issue.message)
})

test('malformed or empty error bodies never become [object Object] or throw', () => {
  for (const data of [null, undefined, {}, { detail: {} }, { detail: [null, {}, 'bad'] }, { detail: 0 }]) {
    const error = sut.parseApiError(500, data)
    assert.equal(error.message, '请求失败：500')
    assert.deepEqual(error.issues, [])
  }
  assert.equal(sut.parseApiError(502, 'Bad Gateway').message, 'Bad Gateway')
})

test('401 clears only auth session state while preserving device identity', async () => {
  storage.set('authToken', 'test-token')
  storage.set('currentUser', { id: 'u1' })
  storage.set('authDeviceId', 'device-1')
  response = { statusCode: 401, data: { detail: '请先登录' } }
  await assert.rejects(sut.request('/private'), { message: '请先登录' })
  assert.equal(storage.has('authToken'), false)
  assert.equal(storage.has('currentUser'), false)
  assert.equal(storage.get('authDeviceId'), 'device-1')
})

test('403 preserves login and exposes the backend permission code', async () => {
  storage.set('authToken', 'test-token')
  response = { statusCode: 403, data: { detail: { code: 'organizer_required', message: '仅限发起人' } } }
  await assert.rejects(sut.request('/organizer'), { code: 'organizer_required', statusCode: 403 })
  assert.equal(storage.get('authToken'), 'test-token')
})

test('a stale authenticated or anonymous 401 cannot clear a newer login', async (t) => {
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = (options) => pending.push(options)
  for (const oldToken of ['old-session', '']) {
    storage.set('authToken', oldToken)
    const reading = sut.request('/private').catch(error => error)
    storage.set('authToken', 'new-session')
    storage.set('currentUser', { id: 'new-user' })
    pending.shift().success({ statusCode: 401, data: { detail: '旧请求未登录' } })
    assert.equal((await reading).statusCode, 401)
    assert.equal(storage.get('authToken'), 'new-session')
    assert.equal(storage.get('currentUser').id, 'new-user')
  }
})

test('ensureLogin reauthenticates when a parallel 401 cleared the verified token', async (t) => {
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = (options) => pending.push(options)
  storage.set('authToken', 'expired-session'); storage.set('currentUser', { id: 'u1' })
  const login = sut.ensureLogin()
  const failing = sut.request('/private').catch(error => error)
  pending[1].success({ statusCode: 401, data: { detail: '已失效' } }); await failing
  pending[0].success({ statusCode: 200, data: { id: 'u1' } })
  while (pending.length < 3) await Promise.resolve()
  assert.match(pending[2].url, /\/api\/auth\/wechat$/)
  pending[2].success({ statusCode: 200, data: { access_token: 'renewed-session', user: { id: 'u1' } } })
  assert.equal((await login).id, 'u1')
  assert.equal(storage.get('authToken'), 'renewed-session')
})

for (const callerCount of [1, 2]) {
  test(`ensureLogin rejects a 401 after users/me verification for ${callerCount} shared caller(s)`, async (t) => {
    const original = uni.request, pending = []
    t.after(() => { uni.request = original })
    uni.request = (options) => pending.push(options)
    storage.set('authToken', 'expired-session'); storage.set('currentUser', { id: 'u1' })
    const logins = Array.from({ length: callerCount }, () => sut.ensureLogin())
    const rejections = logins.map(login => assert.rejects(login, { code: 'auth_session_changed' }))
    const failing = sut.request('/private').catch(error => error)
    assert.equal(pending.length, 2, 'concurrent callers share one users/me request')
    pending[0].success({ statusCode: 200, data: { id: 'u1' } })
    // The verification continuation runs first; 401 then clears its session
    // before the public ensureLogin continuations return to their callers.
    queueMicrotask(() => pending[1].success({ statusCode: 401, data: { detail: '已失效' } }))
    await Promise.all([...rejections, failing])
    assert.equal(storage.has('authToken'), false)
    assert.equal(storage.has('currentUser'), false)
    assert.equal(pending.length, 2, 'a changed session is rejected without retrying login')
  })
}

test('a stale users/me result cannot overwrite a different newer session', async (t) => {
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = (options) => pending.push(options)
  storage.set('authToken', 'old-session'); storage.set('currentUser', { id: 'old-user' })
  const login = sut.ensureLogin()
  const rejected = assert.rejects(login, { code: 'auth_session_changed' })
  storage.set('authToken', 'new-session'); storage.set('currentUser', { id: 'new-user' })
  pending[0].success({ statusCode: 200, data: { id: 'old-user' } })
  await rejected
  assert.equal(storage.get('authToken'), 'new-session')
  assert.equal(storage.get('currentUser').id, 'new-user')
  assert.equal(pending.length, 1)
})

test('a late login response cannot replace a newer session', async (t) => {
  const original = uni.request, pending = []
  t.after(() => { uni.request = original })
  uni.request = (options) => pending.push(options)
  const login = sut.ensureLogin()
  const rejected = assert.rejects(login, { code: 'auth_session_changed' })
  while (!pending.length) await Promise.resolve()
  storage.set('authToken', 'new-session'); storage.set('currentUser', { id: 'new-user' })
  pending[0].success({ statusCode: 200, data: { access_token: 'stale-login', user: { id: 'old-user' } } })
  await rejected
  assert.equal(storage.get('authToken'), 'new-session')
  assert.equal(storage.get('currentUser').id, 'new-user')
})

test('a successful login response with no usable token is rejected', async () => {
  for (const access_token of ['', '   ', undefined]) {
    response = { statusCode: 200, data: { access_token, user: { id: 'u1' } } }
    await assert.rejects(sut.ensureLogin(), { code: 'invalid_auth_response' })
    assert.equal(storage.has('authToken'), false)
    assert.equal(storage.has('currentUser'), false)
  }
})

test('network failures and timeouts use ApiError without an HTTP status', async () => {
  networkFailure = { errMsg: 'request:fail timeout' }
  await assert.rejects(sut.request('/slow'), (error) => {
    assert.ok(error instanceof sut.ApiError)
    assert.equal(error.code, 'network_error')
    assert.equal(error.statusCode, undefined)
    assert.match(error.message, /timeout/)
    return true
  })
  assert.equal(sut.parseNetworkError(null).message, '无法连接后端')
})

test('202 returns the task receipt unchanged, with authentication and the existing timeout', async () => {
  storage.set('authToken', 'test-token')
  const receipt = { id: 'run-1', status: 'pending', target_version: 1 }
  response = { statusCode: 202, data: receipt }
  assert.strictEqual(await sut.request('/task', { method: 'POST', data: { request_id: 'request-001' } }), receipt)
  assert.equal(calls[0].header.Authorization, 'Bearer test-token')
  assert.equal(calls[0].timeout, 15000)
  assert.equal(calls.length, 1, 'transport does not retry or poll a business command')
})

test('GET, PUT, empty success bodies and nullable responses retain transport behavior', async () => {
  await sut.request('/read')
  assert.equal(calls[0].method, 'GET')
  assert.deepEqual(calls[0].header, {})
  response = { statusCode: 204, data: undefined }
  assert.equal(await sut.request('/update', { method: 'PUT' }), undefined)
  assert.equal(calls[1].method, 'PUT')
  response = { statusCode: 200, data: null }
  assert.equal(await sut.feedbackApi.getMine('trip-1'), null)
})

test('query encoding preserves zero and false and omits absent optional values', () => {
  assert.equal(sut.withQuery('/pois', { city: '香港 & 广州', offset: 0, enabled: false, x: null, y: undefined }),
    '/pois?city=%E9%A6%99%E6%B8%AF%20%26%20%E5%B9%BF%E5%B7%9E&offset=0&enabled=false')
  assert.equal(sut.withQuery('/pois?limit=10', { offset: 0 }), '/pois?limit=10&offset=0')
  assert.equal(sut.withQuery('/pois?', { offset: 0 }), '/pois?offset=0')
  assert.equal(sut.withQuery('/pois', { version: undefined }), '/pois')
})

test('asset URLs keep existing local and absolute URL handling', () => {
  assert.equal(sut.resolveAssetUrl(null), '')
  assert.equal(sut.resolveAssetUrl('/static/avatar.png'), 'http://api.test/static/avatar.png')
  assert.equal(sut.resolveAssetUrl('wxfile://avatar'), 'wxfile://avatar')
  assert.equal(sut.resolveAssetUrl('https://example.com/image.png'), 'https://example.com/image.png')
})

test('preference wire nulls are preserved while the existing form keeps an undefined pace', async () => {
  const record = { trip_id: 't1', pace: null, budget: null, interests: [], submitted: false }
  response = { statusCode: 200, data: record }
  assert.strictEqual(await sut.preferenceApi.getMineRaw('t1'), record)
  const formRecord = await sut.preferenceApi.getMine('t1')
  assert.equal(formRecord.pace, undefined)
  assert.equal(formRecord.budget, null)
  assert.strictEqual(formRecord.interests, record.interests)
  assert.equal(record.pace, null, 'the original response is not mutated')
})

test('preference form compatibility preserves no record, a selected pace and a zero budget', async () => {
  response = { statusCode: 200, data: null }
  assert.equal(await sut.preferenceApi.getMine('t1'), null)
  response = { statusCode: 200, data: { pace: 'relaxed', budget: 0, submitted: false } }
  assert.deepEqual(await sut.preferenceApi.getMine('t1'), response.data)
})

const run = { request_id: 'planning-001', expected_version: 0, force: false }
const consensus = { request_id: 'consensus-001', expected_revision: 0, content: '统一结论' }
const confirmation = { plan_id: 'p1', expected_manual_revision: 0, direct_lock: true, acknowledged: true,
  acknowledged_warnings: true, warnings_token: 'reviewed-warning-snapshot' }
const manual = { plan_id: 'p1', expected_manual_revision: 0, plan: { id: 'p1' } }
const feedback = { plan_id: 'p1', decision: 'needs_changes', content: '下午放慢节奏', node_id: null }
const interpretation = { question: '选择地点', options: ['A', 'B'], content: '选择A' }
const cases = [
  ['legacy generate', () => sut.planApi.generate('t1'), 'POST', '/api/trips/t1/generate?force=false'],
  ['legacy force generate', () => sut.planApi.generate('t1', true), 'POST', '/api/trips/t1/generate?force=true'],
  ['current plan', () => sut.planApi.getCurrent('t1'), 'GET', '/api/trips/t1/plans'],
  ['start V1', () => sut.planApi.startRun('t1', run), 'POST', '/api/trips/t1/planning-runs', run],
  ['run lookup', () => sut.planApi.getRun('trip #1', 'run ?1'), 'GET', '/api/trips/trip%20%231/planning-runs/run%20%3F1'],
  ['revise', () => sut.planApi.revise('t1', run), 'POST', '/api/trips/t1/revise', run],
  ['versions', () => sut.planApi.listVersions('t1'), 'GET', '/api/trips/t1/plans/versions'],
  ['version plan', () => sut.planApi.getVersion('t1', 2), 'GET', '/api/trips/t1/plans/versions/2'],
  ['confirmation preview', () => sut.planApi.getConfirmationPreview('trip #1'), 'GET', '/api/trips/trip%20%231/confirmation-preview'],
  ['final confirmation', () => sut.planApi.confirm('t1', confirmation), 'POST', '/api/trips/t1/confirm', confirmation],
  ['complete manual plan', () => sut.planApi.updateCurrent('t1', manual), 'PUT', '/api/trips/t1/plans/current', manual],
  ['feedback submission', () => sut.feedbackApi.submit('t1', feedback), 'POST', '/api/trips/t1/feedback', feedback],
  ['own feedback', () => sut.feedbackApi.getMine('t1'), 'GET', '/api/trips/t1/feedback/me'],
  ['versioned own feedback', () => sut.feedbackApi.getMine('t1', 1), 'GET', '/api/trips/t1/feedback/me?version=1'],
  ['feedback overview', () => sut.feedbackApi.getOverview('t1', 2), 'GET', '/api/trips/t1/feedback?version=2'],
  ['decision list', () => sut.decisionApi.list('t1'), 'GET', '/api/trips/t1/decisions'],
  ['start versioned revision discussion', () => sut.decisionApi.startRevisionDiscussion('t/1', { request_id: 'discussion-001', expected_version: 1, force: false }), 'POST', '/api/trips/t%2F1/revision-discussion', { request_id: 'discussion-001', expected_version: 1, force: false }],
  ['submit explicit decision selection', () => sut.decisionApi.submitConsensus('t1', 'd1', { ...consensus, selected_option_index: 0 }), 'POST', '/api/trips/t1/decisions/d1/consensus', { ...consensus, selected_option_index: 0 }],
  ['submit consensus', () => sut.decisionApi.submitConsensus('t1', 'd1', consensus), 'POST', '/api/trips/t1/decisions/d1/consensus', consensus],
  ['confirm interpretation', () => sut.decisionApi.confirm('t1', 'd1', { expected_revision: 1, acknowledged: true }), 'POST', '/api/trips/t1/decisions/d1/confirm', { expected_revision: 1, acknowledged: true }],
  ['catalog pagination', () => sut.catalogApi.listPois({ city: '香港', limit: 10, offset: 0 }), 'GET', '/api/catalog/pois?city=%E9%A6%99%E6%B8%AF&limit=10&offset=0'],
  ['default catalog page', () => sut.catalogApi.listPois(), 'GET', '/api/catalog/pois'],
  ['POI details', () => sut.catalogApi.getPoi('poi #1'), 'GET', '/api/catalog/pois/poi%20%231'],
  ['place resolution', () => sut.catalogApi.resolve({ city: '广州', keyword: '博物馆' }), 'GET', '/api/catalog/resolve?city=%E5%B9%BF%E5%B7%9E&keyword=%E5%8D%9A%E7%89%A9%E9%A6%86'],
  ['opening assessment', () => sut.catalogApi.getVisit('p1', '2026-12-01'), 'GET', '/api/catalog/pois/p1/visit?date=2026-12-01'],
  ['directed routes', () => sut.catalogApi.getRoutes({ from_poi_id: 'a', to_poi_id: 'b', mode: 'walking' }), 'GET', '/api/catalog/routes?from_poi_id=a&to_poi_id=b&mode=walking'],
  ['coverage', () => sut.catalogApi.getCoverage(), 'GET', '/api/catalog/coverage'],
  ['plan explanation', () => sut.reviewApi.getPlan('t1'), 'GET', '/api/trips/t1/review/plan'],
  ['versioned explanation', () => sut.reviewApi.getPlan('t1', 2), 'GET', '/api/trips/t1/review/plan?version=2'],
  ['feedback explanation', () => sut.reviewApi.getFeedback('t1', 1), 'GET', '/api/trips/t1/review/feedback?version=1'],
  ['interpretation helper', () => sut.reviewApi.interpret('t1', interpretation), 'POST', '/api/trips/t1/review/interpret', interpretation],
  ['preferences raw read', () => sut.preferenceApi.getMineRaw('t1'), 'GET', '/api/trips/t1/preferences/me'],
  ['preferences with explicit null', () => sut.preferenceApi.saveMine('t1', { budget: null, pace: null }), 'PUT', '/api/trips/t1/preferences/me', { budget: null, pace: null }],
  ['existing page getPlans', () => sut.api.getPlans('t1'), 'GET', '/api/trips/t1/plans'],
  ['existing page generatePlans', () => sut.api.generatePlans('t1'), 'POST', '/api/trips/t1/generate?force=false'],
]

for (const [name, invoke, method, path, data] of cases) {
  test(`API contract: ${name}`, async () => {
    assert.strictEqual(await invoke(), response.data)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, `http://api.test${path}`)
    assert.equal(calls[0].method, method)
    assert.deepEqual(calls[0].data, data)
  })
}
