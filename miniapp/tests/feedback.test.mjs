import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value))
const feedback = (extra = {}) => ({ plan_id: 'p1', version: 1, user_id: 'u1', decision: 'accept', content: null, node_id: null,
  updated_at: '2026-11-16T00:00:00Z', ...extra })
const overview = (mine = feedback(), extra = {}) => ({ version: 1, feedback: [mine], pending_member_ids: ['u2'], ...extra })
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
const command = (extra = {}) => ({ plan_id: 'p1', decision: 'accept', ...extra })

function harness(options = {}) {
  const calls = [], changes = [], submissions = []
  const server = { mine: options.mine || null }
  const session = sut.createFeedbackSession({ tripId: 't1', userId: 'u1', planId: 'p1', version: 1, organizer: false, ...options.scope }, {
    allowedNodeIds: ['n1', 'n2'],
    onChange: (state) => changes.push(clone(state)),
    api: {
      async getMine(tripId, version) {
        calls.push({ type: 'mine', tripId, version })
        return clone(options.getMine ? await options.getMine(server) : server.mine)
      },
      async getOverview(tripId, version) {
        calls.push({ type: 'overview', tripId, version })
        return clone(options.getOverview ? await options.getOverview(server) : overview(server.mine))
      },
      async submit(tripId, payload) {
        calls.push({ type: 'submit', tripId }); submissions.push(clone(payload))
        if (options.submit) return clone(await options.submit(payload, server))
        server.mine = feedback({ ...payload })
        return clone(server.mine)
      },
    },
  })
  return { session, calls, changes, submissions, server }
}

test('a missing own feedback is a loaded empty result and never opens an organizer overview', async () => {
  const h = harness({ scope: { organizer: true } })
  await h.session.resume()
  assert.equal(h.session.state.loaded, true)
  assert.equal(h.session.state.mine, null)
  assert.equal(h.session.state.overview, null)
  assert.equal(h.session.state.error, '')
  assert.deepEqual(h.calls, [{ type: 'mine', tripId: 't1', version: 1 }])
  assert.equal(h.submissions.length, 0)
})

test('a normal member reads only their own feedback, even after submitting it', async () => {
  const h = harness({ mine: feedback() })
  await h.session.resume(); await h.session.submit(command({ decision: 'needs_changes', content: '上午轻松一些' })); await h.session.refresh()
  assert.equal(h.calls.some((call) => call.type === 'overview'), false)
  assert.equal(h.session.state.mine.content, '上午轻松一些')
  assert.equal(h.session.state.overview, null)
})

test('the organizer reads their own current-version feedback before accessing other members', async () => {
  const h = harness({ scope: { organizer: true }, mine: feedback() })
  await h.session.resume()
  assert.deepEqual(h.calls.map((call) => call.type), ['mine', 'overview'])
  assert.equal(h.session.state.overview.version, 1)
})

test('an own-feedback read failure is distinct from an unsubmitted record', async () => {
  const h = harness({ scope: { organizer: true }, getMine: () => { throw new sut.ApiError('读取失败', { statusCode: 500 }) } })
  await h.session.resume()
  assert.equal(h.session.state.loaded, false)
  assert.equal(h.session.state.error, '读取失败')
  assert.equal(h.calls.length, 1)
  assert.equal(await h.session.submit(command()), null)
  assert.equal(h.submissions.length, 0)
})

test('accept trims an optional reason and sends explicit nulls for omitted content and node', async () => {
  const h = harness()
  await h.session.resume(); await h.session.submit(command({ content: '   ' }))
  assert.deepEqual(h.submissions, [{ plan_id: 'p1', decision: 'accept', content: null, node_id: null }])
  assert.equal(h.session.state.mine.decision, 'accept')
})

test('a change request is trimmed and can be linked to a real node in this plan', async () => {
  const h = harness()
  await h.session.resume()
  const result = await h.session.submit(command({ decision: 'needs_changes', content: '  下午减少步行  ', node_id: 'n2' }))
  assert.equal(result.content, '下午减少步行')
  assert.deepEqual(h.submissions[0], { plan_id: 'p1', decision: 'needs_changes', content: '下午减少步行', node_id: 'n2' })
})

test('invalid versions, nodes and change-request content never reach the backend', async () => {
  const h = harness()
  await h.session.resume()
  for (const value of [
    command({ plan_id: 'old-plan' }), command({ decision: 'invalid' }),
    command({ decision: 'needs_changes', content: '   ' }), command({ content: '字'.repeat(2001) }),
    command({ node_id: 'foreign-node' }), command({ content: 42 }), command({ node_id: 17 }),
  ]) assert.equal(await h.session.submit(value), null)
  assert.equal(h.submissions.length, 0)
})

test('submission requires a successfully loaded, visible real plan scope', async () => {
  const h = harness()
  await h.session.submit(command())
  assert.equal(h.submissions.length, 0)
  await h.session.resume(); h.session.pause(); await h.session.submit(command())
  assert.equal(h.submissions.length, 0)
  const invalid = harness({ scope: { version: 4 } })
  await invalid.session.resume(); await invalid.session.submit(command())
  assert.equal(invalid.submissions.length, 0)
})

test('a pending submission prevents double clicks and a refresh waits for it', async () => {
  const pending = deferred()
  const h = harness({ submit: async (payload, server) => { const result = await pending.promise; server.mine = feedback(payload); return result } })
  await h.session.resume()
  const submitting = h.session.submit(command())
  assert.equal(await h.session.submit(command({ decision: 'needs_changes', content: '修改' })), null)
  const refreshing = h.session.refresh()
  assert.equal(h.calls.filter((call) => call.type === 'mine').length, 1)
  pending.resolve(feedback())
  await Promise.all([submitting, refreshing])
  assert.equal(h.submissions.length, 1)
  assert.equal(h.calls.filter((call) => call.type === 'mine').length, 2)
  assert.equal(h.session.state.busy, false)
})

test('concurrent reads share one request and do not turn a stale click into submission', async () => {
  const pending = deferred()
  const h = harness({ getMine: () => pending.promise })
  const reading = h.session.resume(), refreshing = h.session.refresh()
  assert.equal(h.calls.length, 1)
  assert.equal(await h.session.submit(command()), null)
  pending.resolve(null)
  await Promise.all([reading, refreshing])
  assert.equal(h.submissions.length, 0)
})

test('records from a different user, plan or version are rejected before opening the overview', async () => {
  for (const other of [feedback({ user_id: 'u2' }), feedback({ plan_id: 'p0' }), feedback({ version: 2 })]) {
    const h = harness({ scope: { organizer: true }, getMine: () => other })
    await h.session.resume()
    assert.equal(h.session.state.loaded, false)
    assert.equal(h.session.state.mine, null)
    assert.equal(h.calls.some((call) => call.type === 'overview'), false)
  }
})

test('overview rejects a mixed version, missing organizer record or inconsistent counts', async () => {
  for (const payload of [
    overview(feedback(), { version: 2 }), overview(feedback({ version: 2 })),
    overview(feedback({ user_id: 'u2' }), { pending_member_ids: [] }),
    overview(feedback(), { feedback: [feedback(), feedback()] }),
    overview(feedback(), { pending_member_ids: ['u1'] }),
  ]) {
    const h = harness({ scope: { organizer: true }, mine: feedback(), getOverview: () => payload })
    await h.session.resume()
    assert.equal(h.session.state.mine.user_id, 'u1')
    assert.equal(h.session.state.overview, null)
    assert.ok(h.session.state.overviewError)
  }
})

test('a saved own opinion remains successful if the subsequent organizer overview is temporarily unavailable', async () => {
  const h = harness({ scope: { organizer: true }, getOverview: () => { throw new sut.ApiError('总览暂不可用', { statusCode: 500 }) } })
  await h.session.resume()
  const saved = await h.session.submit(command())
  assert.equal(saved.decision, 'accept')
  assert.equal(h.session.state.mine.decision, 'accept')
  assert.equal(h.session.state.error, '')
  assert.equal(h.session.state.overviewError, '总览暂不可用')
})

test('permission errors while reading own feedback prevent the organizer from accessing the overview', async () => {
  for (const statusCode of [401, 403]) {
    const h = harness({ scope: { organizer: true }, getMine: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume()
    assert.equal(h.session.state.mine, null)
    assert.equal(h.session.state.overview, null)
    assert.equal(h.session.state.loaded, false)
    assert.equal(h.calls.length, 1)
  }
})

test('overview authentication or permission failures erase all displayed feedback', async () => {
  for (const statusCode of [401, 403]) {
    const h = harness({ scope: { organizer: true }, mine: feedback(), getOverview: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume()
    assert.equal(h.session.state.mine, null)
    assert.equal(h.session.state.overview, null)
    assert.equal(h.session.state.loaded, false)
    await h.session.submit(command())
    assert.equal(h.submissions.length, 0)
  }
})

test('a lost POST response is reconciled by reading the same member and version without another POST', async () => {
  const h = harness({ submit: (payload, server) => { server.mine = feedback(payload); throw new sut.ApiError('连接已断开') } })
  await h.session.resume()
  const result = await h.session.submit(command({ decision: 'needs_changes', content: '下午轻松一点', node_id: 'n1' }))
  assert.equal(result.content, '下午轻松一点')
  assert.equal(h.submissions.length, 1)
  assert.equal(h.calls.filter((call) => call.type === 'mine').length, 2)
  assert.equal(h.session.state.error, '')
})

test('a server 500 is also reconciled read-only when the opinion was already saved', async () => {
  const h = harness({ submit: (payload, server) => { server.mine = feedback(payload); throw new sut.ApiError('服务错误', { statusCode: 500 }) } })
  await h.session.resume()
  assert.ok(await h.session.submit(command()))
  assert.equal(h.submissions.length, 1)
})

test('a different saved opinion after an uncertain POST is shown without silently overwriting it', async () => {
  let count = 0
  const h = harness({ mine: feedback(), submit: (payload, server) => {
    if (++count === 1) throw new sut.ApiError('超时')
    server.mine = feedback(payload); return server.mine
  } })
  await h.session.resume()
  const payload = command({ decision: 'needs_changes', content: '希望下午休息' })
  assert.equal(await h.session.submit(payload), null)
  assert.equal(h.session.state.mine.decision, 'accept')
  assert.match(h.session.state.error, /无法确认/)
  await h.session.refresh(); await h.session.resume()
  assert.equal(h.submissions.length, 1)
  assert.match(h.session.state.error, /无法确认/)
  assert.equal((await h.session.submit(payload)).decision, 'needs_changes')
  assert.equal(h.submissions.length, 2)
})

test('a later read can confirm a delayed save and clear an uncertain result without another POST', async () => {
  const h = harness({ submit: () => { throw new sut.ApiError('断开连接') } })
  await h.session.resume()
  await h.session.submit(command({ decision: 'needs_changes', content: '下午休整' }))
  assert.match(h.session.state.error, /无法确认/)
  h.server.mine = feedback({ decision: 'needs_changes', content: '下午休整' })
  await h.session.refresh()
  assert.equal(h.session.state.error, '')
  assert.equal(h.session.state.mine.content, '下午休整')
  assert.equal(h.submissions.length, 1)
})

test('a definite stale-version response never triggers a read-back or replays the old plan submission', async () => {
  for (const statusCode of [404, 409]) {
    const h = harness({ submit: () => { throw new sut.ApiError('旧版本', { statusCode, code: 'stale_version' }) } })
    await h.session.resume(); await h.session.submit(command())
    assert.equal(h.calls.filter((call) => call.type === 'mine').length, 1)
    assert.match(h.session.state.error, /重新读取行程/)
    await h.session.resume(); await h.session.submit(command())
    assert.equal(h.submissions.length, 1)
  }
})

test('validation errors preserve the backend explanation and never pretend that a feedback was saved', async () => {
  const h = harness({ submit: () => { throw new sut.ApiError('反馈关联的节点不存在', { statusCode: 422 }) } })
  await h.session.resume(); await h.session.submit(command({ node_id: 'n1' }))
  assert.equal(h.session.state.mine, null)
  assert.equal(h.session.state.error, '反馈关联的节点不存在')
  assert.equal(h.calls.filter((call) => call.type === 'mine').length, 1)
})

test('a fresh current-plan verification unlocks the same version after a temporary stage conflict', async () => {
  let count = 0
  const h = harness({ submit: (payload, server) => {
    if (++count === 1) throw new sut.ApiError('正在生成修订版本', { statusCode: 409, code: 'invalid_state' })
    server.mine = feedback(payload); return server.mine
  } })
  await h.session.resume(); await h.session.submit(command())
  await h.session.resume(); await h.session.submit(command())
  assert.equal(h.submissions.length, 1)
  await h.session.resume({ planId: 'p1', version: 1 })
  assert.ok(await h.session.submit(command()))
  assert.equal(h.submissions.length, 2)
})

test('verifying a different current plan does not unlock a historical feedback session', async () => {
  const h = harness({ submit: () => { throw new sut.ApiError('旧版本', { statusCode: 409, code: 'stale_version' }) } })
  await h.session.resume(); await h.session.submit(command())
  await h.session.resume({ planId: 'p2', version: 2 })
  await h.session.submit(command())
  assert.equal(h.submissions.length, 1)
  assert.match(h.session.state.error, /重新读取行程/)
})

test('a forged submit receipt cannot display another member opinion as the current user', async () => {
  const h = harness({ submit: () => feedback({ user_id: 'u2' }) })
  await h.session.resume()
  assert.equal(await h.session.submit(command()), null)
  assert.equal(h.session.state.mine, null)
  assert.match(h.session.state.error, /无法确认/)
})

test('hiding and re-entering starts a fresh read and an older reply cannot overwrite it', async () => {
  const first = deferred(), second = deferred()
  let count = 0
  const h = harness({ getMine: () => (++count === 1 ? first.promise : second.promise) })
  const beforeHide = h.session.resume()
  h.session.pause()
  const afterShow = h.session.resume()
  assert.equal(h.calls.length, 2)
  second.resolve(feedback({ decision: 'needs_changes', content: '最新反馈' }))
  await afterShow
  const countAfterShow = h.changes.length
  first.resolve(feedback())
  await beforeHide
  assert.equal(h.changes.length, countAfterShow)
  assert.equal(h.session.state.mine.content, '最新反馈')
  assert.equal(h.session.state.refreshing, false)
})

test('disposing a plan scope drops old reads so another version starts with its own record', async () => {
  const pending = deferred()
  const old = harness({ getMine: () => pending.promise })
  const reading = old.session.resume()
  old.session.dispose()
  const next = harness({ scope: { planId: 'p2', version: 2 }, mine: feedback({ plan_id: 'p2', version: 2 }) })
  await next.session.resume()
  const oldChanges = old.changes.length
  pending.resolve(feedback())
  await reading
  assert.equal(old.changes.length, oldChanges)
  assert.equal(next.session.state.mine.plan_id, 'p2')
  assert.equal(next.calls[0].version, 2)
})

test('an accepted POST after hiding is read back on return without updating the hidden view or reposting', async () => {
  const pending = deferred()
  const h = harness({ submit: async (payload, server) => { await pending.promise; server.mine = feedback(payload); return server.mine } })
  await h.session.resume()
  const submitting = h.session.submit(command())
  h.session.pause()
  const hiddenCount = h.changes.length
  const returning = h.session.resume()
  pending.resolve()
  assert.equal(await submitting, null)
  await returning
  assert.ok(h.changes.length > hiddenCount)
  assert.equal(h.session.state.mine.decision, 'accept')
  assert.equal(h.session.state.busy, false)
  assert.equal(h.submissions.length, 1)
})

test('access rejection during submission clears old own and overview data without a recovery request', async () => {
  const h = harness({ scope: { organizer: true }, mine: feedback(), submit: () => { throw new sut.ApiError('已不在旅行中', { statusCode: 403 }) } })
  await h.session.resume(); await h.session.submit(command())
  assert.equal(h.session.state.mine, null)
  assert.equal(h.session.state.overview, null)
  assert.equal(h.session.state.loaded, false)
  assert.equal(h.calls.filter((call) => call.type === 'mine').length, 1)
})
