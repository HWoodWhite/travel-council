import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value))
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
const feedback = (version, user = 'u1', decision = 'accept') => ({ plan_id: `p${version}`, version, user_id: user, decision, content: null, node_id: null, updated_at: '2099-01-01T00:00:00Z' })
const receipt = (status = 'pending', target = 2, id = 'r1', extra = {}) => ({ id, trip_id: 't1', kind: 'revise', target_version: target, status,
  provider: 'test', retry_count: 0, validation_issues: [], error: null, decision_id: null,
  created_at: '2099-01-01T00:00:00Z', updated_at: '2099-01-01T00:00:00Z', ...extra })
function harness(options = {}) {
  const base = options.base || 1, records = options.records || new Map(), timers = new Map(), changes = [], calls = [], starts = []
  let counter = 0, timerId = 0
  const trip = { id: 't1', status: 'awaiting_decision', organizer_id: 'u1', members: [{ id: 'u1' }, { id: 'u2' }] }
  const api = {
    async getTrip(id) { calls.push('trip'); return options.trip ? options.trip(id) : trip },
    async listVersions(id) { calls.push('versions'); return options.versions ? options.versions(id) : { versions: Array.from({ length: base }, (_, i) => ({ version: i + 1, plan_id: `p${i + 1}` })) } },
    async getMine(id, version) { calls.push('mine'); return options.mine ? options.mine(id, version) : feedback(version) },
    async getOverview(id, version) { calls.push('overview'); return options.overview ? options.overview(id, version) : { version, feedback: [feedback(version), feedback(version, 'u2', 'needs_changes')], pending_member_ids: [] } },
    async getDecisions(id) { calls.push('decisions'); return options.decisions ? options.decisions(id) : [{ id: 'discussion', kind: 'revision', target_version: base + 1, status: 'confirmed' }] },
    async revise(id, command) { calls.push('POST'); starts.push(clone(command)); return options.post ? options.post(id, command) : receipt('pending', base + 1) },
    async getRun(id, runId) { calls.push('run'); return options.get ? options.get(id, runId) : receipt('completed', base + 1) },
  }
  const session = sut.createRevisionRunSession(options.scope || { tripId: 't1', userId: 'u1' }, {
    api, storage: { get: k => clone(records.get(k)), set: (k, v) => { if (options.storageFails) throw Error('quota'); records.set(k, clone(v)) }, remove: k => records.delete(k) },
    createRequestId: () => `revision-${options.prefix || 'a'}-${++counter}`,
    schedule: (fn, delay) => { assert.equal(delay, 3000); timers.set(++timerId, fn); return timerId }, cancel: id => timers.delete(id),
    onChange: state => changes.push(clone(state)),
  })
  return { session, records, timers, changes, calls, starts,
    async tick() { const [id, fn] = timers.entries().next().value; timers.delete(id); fn(); await session.refresh() } }
}

test('V2 and V3 use their actual published base and durably persist before POST', async () => {
  for (const base of [1, 2]) {
    const h = harness({ base, post: (_trip, command) => { assert.deepEqual([...h.records.values()][0].pendingRequest, command); return receipt('pending', base + 1) } })
    await h.session.resume(); await h.session.start(base, false)
    assert.deepEqual(h.starts[0], { request_id: 'revision-a-1', expected_version: base, force: false })
    assert.equal(h.session.state.run.target_version, base + 1)
    assert.equal(h.timers.size, 1)
    h.session.dispose()
  }
})

test('an organizer must first submit own CURRENT feedback before any overview request', async () => {
  for (const mine of [null, feedback(1, 'u2'), feedback(2), { ...feedback(1), plan_id: 'old-plan' }]) {
    const h = harness({ mine: () => mine })
    await h.session.resume(); await h.session.start(1)
    assert.equal(h.calls.includes('overview'), false)
    assert.equal(h.starts.length, 0)
  }
})

test('members and inactive stages cannot revise', async () => {
  for (const trip of [{ status: 'awaiting_decision', organizer_id: 'u2', members: [{ id: 'u1' }] }, ...['reviewing', 'revising', 'confirmed', 'dissolved', 'manual_resolution'].map(status => ({ status, organizer_id: 'u1', members: [{ id: 'u1' }] }))]) {
    const h = harness({ trip: () => trip })
    await h.session.resume(); await h.session.start(1)
    assert.equal(h.starts.length, 0)
  }
})

test('stale base versions and a V4 request never send POST', async () => {
  const h = harness({ base: 2 })
  await h.session.resume(); await h.session.start(1); await h.session.start(3)
  assert.equal(h.starts.length, 0)
  assert.match(h.session.state.error, /V3/)
})

test('all accepting feedback and mismatched overview versions cannot cause a revision', async () => {
  for (const overview of [{ version: 1, feedback: [feedback(1)], pending_member_ids: [] }, { version: 2, feedback: [feedback(2, 'u2', 'needs_changes')], pending_member_ids: [] }]) {
    const h = harness({ overview: () => overview })
    await h.session.resume(); await h.session.start(1)
    assert.equal(h.starts.length, 0)
  }
})

test('missing feedback requires explicit force, which does not bypass own feedback', async () => {
  const h = harness({ overview: () => ({ version: 1, feedback: [feedback(1, 'u1', 'needs_changes')], pending_member_ids: ['u2'] }) })
  await h.session.resume(); await h.session.start(1)
  assert.equal(h.starts.length, 0)
  await h.session.start(1, true)
  assert.equal(h.starts[0].force, true)
  h.session.dispose()
  const denied = harness({ mine: () => null })
  await denied.session.resume(); await denied.session.start(1, true)
  assert.equal(denied.starts.length, 0)
})

test('double clicks and room refresh during verification share one explicit request', async () => {
  const pending = deferred(), h = harness({ overview: () => pending.promise })
  await h.session.resume()
  const first = h.session.start(1), second = h.session.start(1, true), refreshing = h.session.refresh()
  pending.resolve({ version: 1, feedback: [feedback(1), feedback(1, 'u2', 'needs_changes')], pending_member_ids: [] })
  await Promise.all([first, second, refreshing])
  assert.equal(h.starts.length, 1)
  assert.equal(h.starts[0].force, false)
  h.session.dispose()
})

test('serial polling completes once and never automatically generates the next version', async () => {
  let polls = 0
  const h = harness({ get: () => receipt(++polls === 1 ? 'running' : 'completed') })
  await h.session.resume(); await h.session.start(1); await h.tick(); await h.tick()
  assert.equal(h.session.state.run.status, 'completed')
  assert.equal(h.timers.size, 0)
  await h.session.start(1)
  assert.equal(h.starts.length, 1)
})

test('entering a fresh device never invents or starts a revision task', async () => {
  const h = harness(); await h.session.resume()
  assert.equal(h.starts.length, 0); assert.equal(h.calls.includes('run'), false)
})

test('lost receipt restores the exact original base, force, and request id despite edited retry arguments', async () => {
  const first = harness({ post: () => { throw new sut.ApiError('timeout') } })
  await first.session.resume(); await first.session.start(1, true)
  const next = harness({ records: first.records, base: 2, post: () => receipt('completed', 2) })
  await next.session.resume()
  assert.deepEqual(next.starts[0], first.starts[0])
  assert.equal(next.session.state.run.target_version, 2)
})

test('unknown commands cannot be replaced by another version or force value on an explicit retry', async () => {
  let calls = 0
  const h = harness({ post: () => { if (++calls === 1) throw new sut.ApiError('lost'); return receipt('completed') } })
  await h.session.resume(); await h.session.start(1, true); await h.session.start(2, false)
  assert.deepEqual(h.starts[1], h.starts[0])
})

test('HTTP 500 stays uncertain while a definite version conflict permits a later fresh read', async () => {
  for (const statusCode of [500, 409]) {
    const h = harness({ post: () => { throw new sut.ApiError('conflict', { statusCode }) } })
    await h.session.resume(); await h.session.start(1)
    assert.equal(!!h.session.state.pendingRequest, statusCode === 500)
    assert.equal(h.timers.size, 0)
  }
})

test('confirmed failure permits an explicit new key and retains the same base version', async () => {
  const h = harness({ get: () => receipt('failed', 2, 'r1', { error: '修订失败' }) })
  await h.session.resume(); await h.session.start(1); await h.tick(); await h.session.start(1)
  assert.deepEqual(h.starts.map(c => c.request_id), ['revision-a-1', 'revision-a-2'])
  assert.deepEqual(h.starts.map(c => c.expected_version), [1, 1])
  h.session.dispose()
})

test('hiding and returning during verification cannot revive a stale revision click', async () => {
  const checking = deferred(), h = harness({ overview: () => checking.promise })
  await h.session.resume()
  const starting = h.session.start(1)
  h.session.pause(); const returning = h.session.resume()
  checking.resolve({ version: 1, feedback: [feedback(1, 'u1', 'needs_changes')], pending_member_ids: [] })
  await Promise.all([starting, returning])
  assert.equal(h.starts.length, 0)
})

test('a late POST after hiding only saves the scoped receipt and schedules no polling', async () => {
  const pending = deferred(), h = harness({ post: () => pending.promise })
  await h.session.resume(); const posting = h.session.start(1)
  while (!h.starts.length) await Promise.resolve()
  h.session.pause(); const count = h.changes.length
  pending.resolve(receipt()); await posting
  assert.equal(h.changes.length, count); assert.equal(h.timers.size, 0)
  assert.equal([...h.records.values()][0].run.id, 'r1')
})

test('records never cross user or trip scopes', async () => {
  const h = harness(); await h.session.resume(); await h.session.start(1); h.session.pause()
  for (const scope of [{ tripId: 't2', userId: 'u1' }, { tripId: 't1', userId: 'u2' }]) {
    const next = harness({ records: h.records, scope }); await next.session.resume()
    assert.equal(next.session.state.run, null); assert.equal(next.calls.includes('run'), false)
  }
})

test('permission or authentication failure stops polling and never changes into a generated plan', async () => {
  for (const statusCode of [401, 403, 404]) {
    const h = harness({ get: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume(); await h.session.start(1); await h.tick()
    assert.equal(h.timers.size, 0)
    if (statusCode !== 401) assert.equal(h.session.state.run, null)
  }
})

test('transient polling failure retries the same task instead of creating a new revision', async () => {
  let count = 0
  const h = harness({ get: () => { if (++count === 1) throw new sut.ApiError('网络中断'); return receipt('completed') } })
  await h.session.resume(); await h.session.start(1); await h.tick(); await h.tick()
  assert.equal(h.starts.length, 1); assert.equal(h.session.state.run.status, 'completed')
})

test('wrong kind, trip, or target is not accepted as a revision receipt', async () => {
  for (const run of [receipt('completed', 3), receipt('pending', 2, 'r1', { trip_id: 'other' }), receipt('pending', 2, 'r1', { kind: 'generate' })]) {
    const h = harness({ post: () => run }); await h.session.resume(); await h.session.start(1)
    assert.equal(h.session.state.run, null); assert.ok(h.session.state.pendingRequest); assert.equal(h.timers.size, 0)
  }
})

test('a full storage device prevents POST instead of losing the idempotency key', async () => {
  const h = harness({ storageFails: true }); await h.session.resume(); await h.session.start(1)
  assert.equal(h.starts.length, 0); assert.match(h.session.state.error, /存储|保存/)
})

test('old task failures cannot remove a newer page revision receipt', async () => {
  const pending = deferred(), old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.start(1)
  const polling = old.session.refresh()
  const next = harness({ records: old.records, prefix: 'b', get: () => receipt('failed'), post: () => receipt('pending', 2, 'r2') })
  await next.session.resume(); await next.session.start(1)
  pending.reject(new sut.ApiError('old missing', { statusCode: 404 })); await polling
  assert.equal([...old.records.values()][0].run.id, 'r2'); assert.equal(old.timers.size, 0)
  next.session.dispose()
})

test('a late verification 404 cannot delete another page\'s new revision receipt', async () => {
  const checking = deferred(), old = harness({ trip: () => checking.promise })
  await old.session.resume(); const verifying = old.session.start(1)
  const next = harness({ records: old.records, prefix: 'b', post: () => receipt('pending', 2, 'r2') })
  await next.session.resume(); await next.session.start(1)
  checking.reject(new sut.ApiError('old trip missing', { statusCode: 404 })); await verifying
  assert.equal([...old.records.values()][0].run.id, 'r2')
  next.session.dispose()
})

test('a completed V2 permits V3 only after a separate click and fresh V2 feedback', async () => {
  let published = 1
  const h = harness({ versions: () => ({ versions: Array.from({ length: published }, (_, i) => ({ version: i + 1, plan_id: `p${i + 1}` })) }),
    decisions: () => [{ id: 'discussion', kind: 'revision', target_version: published + 1, status: 'confirmed' }],
    post: (_trip, command) => { published = command.expected_version + 1; return receipt('completed', published, `r${published}`) } })
  await h.session.resume(); await h.session.start(1)
  assert.equal(h.starts.length, 1); assert.equal(h.session.state.run.target_version, 2)
  await h.session.resume()
  assert.equal(h.starts.length, 1)
  await h.session.start(2)
  assert.deepEqual(h.starts.map(c => c.expected_version), [1, 2])
  assert.equal(h.session.state.run.target_version, 3)
})

test('an older running snapshot cannot regress a completed revision on another page', async () => {
  const pending = deferred(), old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.start(1); const polling = old.session.refresh(); old.session.pause()
  const next = harness({ records: old.records, get: () => receipt('completed') }); await next.session.resume()
  pending.resolve(receipt('running')); await polling
  assert.equal([...old.records.values()][0].run.status, 'completed')
})

test('an explicit retry waits for an overlapping terminal refresh and then verifies the current version', async () => {
  const pending = deferred(), h = harness({ post: () => receipt('failed'), get: () => pending.promise })
  await h.session.resume(); await h.session.start(1)
  const polling = h.session.refresh(), retrying = h.session.start(1, true)
  assert.equal(h.starts.length, 1)
  pending.resolve(receipt('failed'))
  await Promise.all([polling, retrying])
  assert.equal(h.starts.length, 2)
  assert.equal(h.starts[1].force, true)
})

test('revision cannot bypass an absent, unconfirmed or old-version group discussion', async () => {
  for (const decisions of [[], [{ kind: 'revision', target_version: 2, status: 'pending' }],
    [{ kind: 'revision', target_version: 1, status: 'confirmed' }],
    [{ kind: 'general', target_version: 2, status: 'confirmed' }],
    [{ kind: 'revision', target_version: 2, status: 'confirmed' }, { kind: 'hard_conflict', target_version: 2, status: 'interpreted' }]]) {
    const h = harness({ decisions: () => decisions })
    await h.session.resume(); await h.session.start(1, true)
    assert.equal(h.starts.length, 0)
    assert.match(h.session.state.error, /协商|解读/)
  }
})

test('a discussion invalidated while the user is away cannot be used on an explicit continue', async () => {
  let status = 'confirmed'
  const h = harness({ decisions: () => [{ kind: 'revision', target_version: 2, status }] })
  await h.session.resume(); h.session.pause(); status = 'pending'; await h.session.resume(); await h.session.start(1)
  assert.equal(h.starts.length, 0)
})

test('a revision can pause for another organizer decision without becoming a malformed receipt', async () => {
  const h = harness({ post: () => receipt('waiting_for_organizer') })
  await h.session.resume(); await h.session.start(1)
  assert.equal(h.session.state.run.status, 'waiting_for_organizer')
  assert.equal(h.session.state.pendingRequest, null)
  assert.equal(h.timers.size, 0)
})

test('a revision awaiting a decision unlocks discussion and resumes only on an explicit confirmed continuation', async () => {
  let decisionStatus = 'confirmed', posts = 0
  const h = harness({
    decisions: () => [{ id: 'revision-discussion', kind: 'revision', target_version: 2, status: decisionStatus }],
    post: () => receipt('pending', 2, `r${++posts}`),
    get: () => { decisionStatus = 'pending'; return receipt('waiting_for_organizer', 2, 'r1') },
  })
  await h.session.resume(); await h.session.start(1); await h.tick()
  assert.equal(h.session.state.run.status, 'waiting_for_organizer')
  assert.equal(h.session.state.pendingRequest, null)
  assert.equal(h.session.state.busy, false)
  assert.equal(h.session.state.refreshing, false)
  assert.equal(h.timers.size, 0)
  assert.equal(h.starts.length, 1)
  await h.session.resume()
  assert.equal(h.starts.length, 1, 'returning to the room must not automatically start another revision')
  await h.session.start(1)
  assert.equal(h.starts.length, 1, 'a pending decision must block even an explicit retry')
  decisionStatus = 'confirmed'
  assert.equal(h.starts.length, 1, 'confirmation alone does not start a revision')
  await h.session.start(1)
  assert.equal(h.starts.length, 2)
  assert.equal(h.session.state.run.id, 'r2')
  h.session.dispose()
})
