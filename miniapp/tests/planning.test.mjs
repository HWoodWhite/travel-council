import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value))
function run(status = 'pending', id = 'run-1', overrides = {}) {
  return { id, trip_id: 't1', kind: 'generate', target_version: 1, status, provider: 'test', retry_count: 0,
    validation_issues: [], error: null, decision_id: null, created_at: '2026-11-16T04:00:00Z',
    updated_at: '2026-11-16T04:00:00Z', ...overrides }
}
function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function harness(options = {}) {
  const records = options.records || new Map()
  const timers = new Map()
  const changes = []
  const starts = [], gets = []
  let nextId = 0, nextTimer = 0
  const api = {
    async startRun(trip, command) { starts.push(clone(command)); return options.start ? options.start(trip, command) : run() },
    async getRun(trip, id) { gets.push(id); return options.get ? options.get(trip, id) : run() },
    async listVersions(trip) { return options.versions ? options.versions(trip) : { versions: [] } },
  }
  const session = sut.createPlanningRunSession(options.scope || { tripId: 't1', userId: 'u1' }, {
    api,
    decisions: { list: async (trip) => options.decisions ? options.decisions(trip) : [{ id: 'd1', status: 'confirmed' }] },
    storage: {
      get: (key) => clone(records.get(key)),
      set: (key, value) => { if (options.failStorage) throw new Error('quota'); records.set(key, clone(value)) },
      remove: (key) => records.delete(key),
    },
    createRequestId: () => `request-${options.prefix || 'a'}-${++nextId}`,
    schedule: (callback, delay) => { assert.equal(delay, 3000); timers.set(++nextTimer, callback); return nextTimer },
    cancel: (id) => timers.delete(id),
    onChange: (state) => changes.push(clone(state)),
  })
  return { session, records, timers, changes, starts, gets,
    async tick() { const [id, callback] = timers.entries().next().value; timers.delete(id); callback(); await session.refresh() } }
}

test('V1 persists its exact command before POST and always uses expected_version zero', async () => {
  const h = harness({ start: (_trip, command) => {
    assert.deepEqual([...h.records.values()][0].pendingRequest, command)
    return run()
  } })
  await h.session.resume()
  await h.session.start(true)
  assert.deepEqual(h.starts, [{ request_id: 'request-a-1', expected_version: 0, force: true }])
  assert.equal(h.session.state.run.status, 'pending')
  assert.equal(h.session.state.pendingRequest, null)
  assert.equal(h.timers.size, 1)
  h.session.dispose()
})

test('double submission shares one in-flight command', async () => {
  const pending = deferred()
  const h = harness({ start: () => pending.promise })
  const first = h.session.start()
  const second = h.session.start(true)
  assert.equal(h.starts.length, 1)
  pending.resolve(run())
  assert.deepEqual(await first, await second)
  h.session.dispose()
})

test('polling is serial, completes V1, stops, and never starts a second V1', async () => {
  let count = 0
  const h = harness({ get: () => run(++count === 1 ? 'running' : 'completed') })
  await h.session.resume(); await h.session.start()
  await h.tick()
  assert.equal(h.session.state.run.status, 'running')
  assert.equal(h.timers.size, 1)
  await h.tick()
  assert.equal(h.session.state.run.status, 'completed')
  assert.equal(h.timers.size, 0)
  await h.session.start()
  assert.equal(h.starts.length, 1)
})

test('a slow polling request is not duplicated by manual refresh', async () => {
  const pending = deferred()
  const h = harness({ get: () => pending.promise })
  await h.session.resume(); await h.session.start()
  const first = h.session.refresh(), second = h.session.refresh()
  assert.equal(h.gets.length, 1)
  pending.resolve(run('completed'))
  await Promise.all([first, second])
  assert.equal(h.timers.size, 0)
})

test('refreshing a terminal run cannot masquerade as a newly accepted generation', async () => {
  const seed = harness({ start: () => run('failed') })
  await seed.session.start()
  const pending = deferred()
  const h = harness({ records: seed.records, get: () => pending.promise })
  const restoring = h.session.resume()
  assert.equal(await h.session.start(), null)
  assert.equal(h.starts.length, 0)
  pending.resolve(run('failed'))
  await restoring
})

test('waiting for the organizer stops polling and cannot silently resubmit V1', async () => {
  const h = harness({ get: () => run('waiting_for_organizer') })
  await h.session.resume(); await h.session.start(); await h.tick()
  assert.equal(h.timers.size, 0)
  await h.session.start()
  assert.equal(h.starts.length, 1)
  assert.equal(h.session.state.run.status, 'waiting_for_organizer')
})

test('a confirmed backend failure permits an explicit retry with a NEW id', async () => {
  const h = harness({ get: () => run('failed', 'run-1', { error: '任务超过 180 秒' }) })
  await h.session.resume(); await h.session.start(); await h.tick()
  assert.equal(h.session.state.run.status, 'failed')
  assert.equal(h.timers.size, 0)
  await h.session.start()
  assert.deepEqual(h.starts.map((item) => item.request_id), ['request-a-1', 'request-a-2'])
  h.session.dispose()
})

test('cancelled is terminal and never causes an automatic new task', async () => {
  const h = harness({ get: () => run('cancelled', 'run-1', { error: '旅行已解散' }) })
  await h.session.resume(); await h.session.start(); await h.tick()
  assert.equal(h.timers.size, 0)
  assert.equal(h.starts.length, 1)
})

test('a lost submit response replays the SAME command after reconstruction, even if force changes', async () => {
  const first = harness({ start: () => { throw new sut.ApiError('timeout', { code: 'network_error' }) } })
  const confirmed = { u1: true, u2: false }
  await first.session.start(true, confirmed)
  assert.ok(first.session.state.pendingRequest)
  assert.deepEqual(first.session.state.pendingRequest.expected_member_submissions, confirmed)
  const second = harness({ records: first.records, prefix: 'b', start: () => run('completed') })
  await second.session.start(false, { u1: true, u2: true, u3: false })
  assert.deepEqual(second.starts[0], first.starts[0])
  assert.equal(second.session.state.run.status, 'completed')
})

test('a changed member snapshot requires a new confirmation and command', async () => {
  let count = 0
  const h = harness({ start: () => {
    if (++count === 1) throw new sut.ApiError('小队成员或需求提交状态已变化', { statusCode: 409, code: 'preferences_changed' })
    return run()
  } })
  await h.session.resume()
  await h.session.start(true, { u1: true, u2: false })
  assert.equal(h.session.state.pendingRequest, null)
  assert.match(h.session.state.error, /状态已变化/)
  const confirmed = { u1: true, u2: false, u3: false }
  await h.session.start(true, confirmed)
  assert.deepEqual(h.starts[1].expected_member_submissions, confirmed)
  assert.notEqual(h.starts[1].request_id, h.starts[0].request_id)
  h.session.dispose()
})

test('resume also recovers a previously accepted command that is already waiting for a decision', async () => {
  const first = harness({ start: () => { throw new sut.ApiError('connection lost') } })
  await first.session.start()
  const second = harness({ records: first.records, start: () => run('waiting_for_organizer') })
  await second.session.resume()
  assert.deepEqual(second.starts[0], first.starts[0])
  assert.equal(second.session.state.run.status, 'waiting_for_organizer')
  assert.equal(second.timers.size, 0)
})

test('HTTP 500 preserves uncertain submission; a definite 409 does not leave an unknown command', async () => {
  const unknown = harness({ start: () => { throw new sut.ApiError('server error', { statusCode: 500 }) } })
  await unknown.session.start()
  assert.ok(unknown.session.state.pendingRequest)
  const rejected = harness({ start: () => { throw new sut.ApiError('已有任务', { statusCode: 409, code: 'run_in_progress' }) } })
  await rejected.session.start()
  assert.equal(rejected.session.state.pendingRequest, null)
  assert.equal(rejected.session.state.error, '已有任务')
})

test('an absent local task never invents a shared task id or auto-starts generation', async () => {
  const h = harness()
  await h.session.resume()
  assert.equal(h.starts.length, 0)
  assert.equal(h.gets.length, 0)
  assert.equal(h.session.state.run, null)
})

test('records are isolated by user and trip', async () => {
  const first = harness()
  await first.session.start()
  for (const scope of [{ tripId: 't1', userId: 'u2' }, { tripId: 't2', userId: 'u1' }]) {
    const next = harness({ records: first.records, scope })
    await next.session.resume()
    assert.equal(next.session.state.run, null)
    assert.equal(next.gets.length, 0)
  }
})

test('hiding suppresses late UI updates and timers, but retains the result for same-device recovery', async () => {
  const pending = deferred()
  const h = harness({ get: () => pending.promise })
  await h.session.resume(); await h.session.start()
  const poll = h.session.refresh()
  h.session.pause()
  const count = h.changes.length
  pending.resolve(run('completed'))
  await poll
  assert.equal(h.changes.length, count)
  assert.equal(h.timers.size, 0)
  assert.equal([...h.records.values()][0].run.status, 'completed')
  const restored = harness({ records: h.records, get: () => run('completed') })
  await restored.session.resume()
  assert.equal(restored.session.state.run.status, 'completed')
})

test('unloading during submission preserves a late receipt without touching the disposed view', async () => {
  const pending = deferred()
  const h = harness({ start: () => pending.promise })
  await h.session.resume()
  const start = h.session.start()
  h.session.dispose()
  const count = h.changes.length
  pending.resolve(run())
  await start
  assert.equal(h.changes.length, count)
  assert.equal(h.timers.size, 0)
  assert.equal([...h.records.values()][0].run.id, 'run-1')
})

test('an old page response cannot overwrite a new generation saved by another page', async () => {
  const pending = deferred()
  const old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.start()
  const late = old.session.refresh()
  const next = harness({ records: old.records, prefix: 'b', get: () => run('failed'), start: () => run('pending', 'run-2') })
  await next.session.resume(); await next.session.start()
  pending.resolve(run('running'))
  await late
  assert.equal([...old.records.values()][0].run.id, 'run-2')
  assert.equal([...old.records.values()][0].operationId, 'request-b-1')
  assert.equal(old.timers.size, 0)
  next.session.dispose()
})

test('an obsolete 404 cannot remove the newer task record', async () => {
  const pending = deferred()
  const old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.start()
  const late = old.session.refresh()
  const next = harness({ records: old.records, prefix: 'b', get: () => run('failed'), start: () => run('pending', 'run-2') })
  await next.session.resume(); await next.session.start()
  pending.reject(new sut.ApiError('old run missing', { statusCode: 404 }))
  await late
  assert.equal([...old.records.values()][0].run.id, 'run-2')
  assert.equal(old.timers.size, 0)
  next.session.dispose()
})

test('an older running snapshot cannot regress the same task from a terminal cached state', async () => {
  const pending = deferred()
  const first = harness({ get: () => pending.promise })
  await first.session.resume(); await first.session.start()
  const late = first.session.refresh()
  first.session.pause()
  const next = harness({ records: first.records, get: () => run('completed') })
  await next.session.resume()
  pending.resolve(run('running'))
  await late
  assert.equal([...first.records.values()][0].run.status, 'completed')
})

test('permission, authentication, or missing task errors stop automatic polling', async () => {
  for (const statusCode of [401, 403, 404]) {
    const h = harness({ get: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume(); await h.session.start(); await h.tick()
    assert.equal(h.timers.size, 0)
    if (statusCode !== 401) assert.equal(h.session.state.run, null)
  }
})

test('a transient polling error is not an AI failure; recovery queries the original run', async () => {
  let count = 0
  const h = harness({ get: () => {
    if (++count === 1) throw new sut.ApiError('暂时断网')
    return run('completed')
  } })
  await h.session.resume(); await h.session.start(); await h.tick()
  assert.equal(h.session.state.run.status, 'pending')
  assert.equal(h.timers.size, 1)
  await h.tick()
  assert.equal(h.session.state.run.status, 'completed')
  assert.deepEqual(h.gets, ['run-1', 'run-1'])
})

test('no command is sent when durable storage is unavailable', async () => {
  const h = harness({ failStorage: true })
  await h.session.start()
  assert.equal(h.starts.length, 0)
  assert.match(h.session.state.error, /存储|保存/)
  assert.equal(h.session.state.busy, false)
})

test('corrupted receipts and wrong-trip or interpret results are not accepted as V1', async () => {
  for (const receipt of [run('pending', 'r', { trip_id: 'other' }), run('completed', 'r', { kind: 'interpret' })]) {
    const h = harness({ start: () => receipt })
    await h.session.start()
    assert.equal(h.session.state.run, null)
    assert.ok(h.session.state.pendingRequest)
    assert.equal(h.timers.size, 0)
  }
  const h = harness()
  await h.session.start()
  const key = [...h.records.keys()][0]
  h.records.set(key, { version: 1, run: { id: 'broken' }, pendingRequest: null })
  const next = harness({ records: h.records })
  await next.session.resume()
  assert.equal(next.session.state.run, null)
  assert.equal(next.gets.length, 0)
})

test('continuation explicitly verifies all decisions and zero versions before creating a NEW V1 command', async () => {
  let count = 0
  const h = harness({ start: () => run(++count === 1 ? 'waiting_for_organizer' : 'pending', `run-${count}`) })
  await h.session.resume(); await h.session.start()
  const confirmed = { u1: true, u2: false }
  await h.session.continueAfterDecisions(true, confirmed)
  assert.deepEqual(h.starts.map(({ request_id, expected_version, force }) => ({ request_id, expected_version, force })), [
    { request_id: 'request-a-1', expected_version: 0, force: false },
    { request_id: 'request-a-2', expected_version: 0, force: true },
  ])
  assert.deepEqual(h.starts[1].expected_member_submissions, confirmed)
  assert.equal(h.session.state.run.id, 'run-2')
  h.session.dispose()
})

test('a fresh device can continue confirmed decisions but never starts generation merely by entering the room', async () => {
  const h = harness()
  await h.session.resume()
  assert.equal(h.starts.length, 0)
  await h.session.continueAfterDecisions()
  assert.equal(h.starts.length, 1)
  h.session.dispose()
})

test('continuation refuses empty/unconfirmed decisions and an already published V1', async () => {
  for (const options of [
    { decisions: () => [] },
    { decisions: () => [{ id: 'd1', status: 'confirmed' }, { id: 'd2', status: 'interpreted' }] },
    { versions: () => ({ versions: [{ version: 1 }] }) },
  ]) {
    const h = harness(options)
    await h.session.resume(); await h.session.continueAfterDecisions()
    assert.equal(h.starts.length, 0)
    assert.ok(h.session.state.error)
    assert.equal(h.session.state.busy, false)
  }
})

test('repeated continuation clicks share verification and cannot create two commands', async () => {
  const checking = deferred()
  const h = harness({ decisions: () => checking.promise })
  await h.session.resume()
  const first = h.session.continueAfterDecisions(), second = h.session.continueAfterDecisions(true)
  checking.resolve([{ id: 'd1', status: 'confirmed' }])
  await Promise.all([first, second])
  assert.equal(h.starts.length, 1)
  assert.equal(h.starts[0].force, false)
  h.session.dispose()
})

test('leaving during continuation verification never posts a generation task', async () => {
  const checking = deferred()
  const h = harness({ decisions: () => checking.promise })
  await h.session.resume()
  const pending = h.session.continueAfterDecisions()
  h.session.pause()
  checking.resolve([{ id: 'd1', status: 'confirmed' }])
  await pending
  assert.equal(h.starts.length, 0)
  assert.equal(h.timers.size, 0)
})

test('a lost continuation receipt restores exactly the same command without another generation key', async () => {
  const first = harness({ start: () => { throw new sut.ApiError('断网') } })
  await first.session.resume(); await first.session.continueAfterDecisions(true)
  const second = harness({ records: first.records, prefix: 'b', start: () => run('completed') })
  await second.session.resume()
  assert.deepEqual(second.starts[0], first.starts[0])
  assert.equal(second.session.state.run.status, 'completed')
})

test('returning to a room cannot revive the old continuation click before verification finished', async () => {
  const checking = deferred()
  const h = harness({ decisions: () => checking.promise })
  await h.session.resume()
  const pending = h.session.continueAfterDecisions()
  h.session.pause(); const returning = h.session.resume()
  checking.resolve([{ id: 'd1', status: 'confirmed' }])
  await Promise.all([pending, returning])
  assert.equal(h.starts.length, 0)
})

test('room refresh during continuation verification waits instead of suppressing the explicit generation', async () => {
  const checking = deferred()
  const h = harness({ decisions: () => checking.promise, start: () => run('waiting_for_organizer') })
  await h.session.resume(); await h.session.start()
  const continuing = h.session.continueAfterDecisions()
  const refreshing = h.session.refresh()
  const resuming = h.session.resume()
  assert.equal(h.gets.length, 0)
  checking.resolve([{ id: 'd1', status: 'confirmed' }])
  await Promise.all([continuing, refreshing, resuming])
  assert.equal(h.starts.length, 2)
  h.session.dispose()
})

test('new questions returned by continued V1 stop polling and never trigger a loop', async () => {
  const h = harness({ start: () => run('waiting_for_organizer') })
  await h.session.resume(); await h.session.continueAfterDecisions()
  assert.equal(h.timers.size, 0)
  await h.session.resume()
  assert.equal(h.starts.length, 1)
  h.session.dispose()
})
