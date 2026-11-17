import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value))
const decision = (status = 'pending', revision = 0, id = 'd1', extra = {}) => ({
  id, status, revision, question: '上午安排哪一个地点？', options: ['博物馆', '公园'], content: revision ? '去博物馆' : null,
  interpretation: ['interpreted', 'confirmed'].includes(status) ? '小队决定上午参观博物馆。' : null, ...extra,
})
const run = (status = 'pending', id = 'r1', decisionId = 'd1', extra = {}) => ({
  id, trip_id: 't1', kind: 'interpret', decision_id: decisionId, target_version: 1, status, provider: 'test', retry_count: 0,
  validation_issues: [], error: null, created_at: '2026-11-16T00:00:00Z', updated_at: '2026-11-16T00:00:00Z', ...extra,
})
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
function harness(options = {}) {
  const records = options.records || new Map(), timers = new Map(), changes = [], submissions = [], confirmations = [], gets = [], calls = []
  const server = { decisions: options.decisions || [decision()] }
  let requestId = 0, timerId = 0
  const session = sut.createDecisionSession(options.scope || { tripId: 't1', userId: 'u1' }, {
    storage: {
      get: (key) => clone(records.get(key)),
      set: (key, value) => { if (options.failStorage) throw Error('quota'); records.set(key, clone(value)) },
      remove: (key) => records.delete(key),
    },
    api: {
      async list(tripId) { calls.push('list'); return clone(options.list ? await options.list(tripId, server) : server.decisions) },
      async submitConsensus(tripId, decisionId, payload) {
        calls.push('submit'); submissions.push({ decisionId, payload: clone(payload) })
        if (options.submit) return options.submit(tripId, decisionId, payload, server)
        server.decisions = server.decisions.map((item) => item.id === decisionId
          ? { ...item, content: payload.content, revision: item.revision + 1, interpretation: null, status: 'interpreting',
            ...(payload.selected_option_index !== undefined ? { selected_option_index: payload.selected_option_index } : {}) } : item)
        return run('pending', `r${submissions.length}`, decisionId)
      },
      async getRun(tripId, runId) {
        calls.push('get'); gets.push(runId)
        if (options.get) return options.get(tripId, runId, server)
        const item = server.decisions.find((entry) => entry.status === 'interpreting')
        if (item) server.decisions = server.decisions.map((entry) => entry.id === item.id ? { ...entry, status: 'interpreted', interpretation: '小队决定上午参观博物馆。' } : entry)
        return run('completed', runId, item?.id || 'd1')
      },
      async confirm(tripId, decisionId, payload) {
        calls.push('confirm'); confirmations.push({ decisionId, payload: clone(payload) })
        if (options.confirm) return options.confirm(tripId, decisionId, payload, server)
        server.decisions = server.decisions.map((item) => item.id === decisionId ? { ...item, status: 'confirmed' } : item)
        return clone(server.decisions.find((item) => item.id === decisionId))
      },
    },
    createRequestId: () => `consensus-${options.prefix || 'a'}-${++requestId}`,
    schedule: (callback, delay) => { assert.equal(delay, 3000); timers.set(++timerId, callback); return timerId },
    cancel: (id) => timers.delete(id), onChange: (state) => changes.push(clone(state)),
  })
  return { session, records, timers, changes, submissions, confirmations, gets, calls, server,
    async tick() { const [id, callback] = timers.entries().next().value; timers.delete(id); callback(); await session.refresh() } }
}

test('consensus is durably saved before POST, trimmed, and bound to the displayed revision', async () => {
  const h = harness({ submit: (_trip, id, payload) => {
    assert.deepEqual([...h.records.values()][0].pendingSubmission, { decisionId: id, payload })
    return run()
  } })
  await h.session.resume()
  await h.session.submit('d1', '  去博物馆  ', 0)
  assert.deepEqual(h.submissions, [{ decisionId: 'd1', payload: { request_id: 'consensus-a-1', expected_revision: 0, content: '去博物馆' } }])
  assert.equal(h.session.state.run.kind, 'interpret')
  assert.equal(h.session.state.pendingSubmission, null)
  assert.equal(h.confirmations.length, 0)
  h.session.dispose()
})

test('empty, too long, undisplayed and confirmed decisions cannot submit', async () => {
  const h = harness()
  await h.session.submit('d1', '去博物馆', 0)
  await h.session.resume()
  for (const content of ['', '   ', '字'.repeat(2001)]) await h.session.submit('d1', content, 0)
  await h.session.submit('missing', '去博物馆', 0)
  await h.session.submit('d1', '去博物馆', 1)
  h.server.decisions = [decision('confirmed', 1)]
  await h.session.refresh(); await h.session.submit('d1', '改去公园', 1)
  assert.equal(h.submissions.length, 0)
})

test('a slow submit blocks double clicks and other questions until the same trip is idle', async () => {
  const pending = deferred()
  const h = harness({ decisions: [decision(), decision('pending', 0, 'd2')], submit: () => pending.promise })
  await h.session.resume()
  const first = h.session.submit('d1', '去博物馆', 0)
  assert.equal(await h.session.submit('d2', '去公园', 0), null)
  assert.equal(await h.session.submit('d1', '去公园', 0), null)
  pending.resolve(run())
  await first
  assert.equal(h.submissions.length, 1)
  assert.equal(await h.session.confirm('d1', 0), null)
  h.session.dispose()
})

test('polling reads the run before fresh decisions, stops on interpretation and never auto-confirms', async () => {
  const h = harness()
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
  h.calls.length = 0
  await h.tick()
  assert.deepEqual(h.calls, ['get', 'list'])
  assert.equal(h.session.state.decisions[0].status, 'interpreted')
  assert.equal(h.timers.size, 0)
  assert.equal(h.confirmations.length, 0)
  await h.session.confirm('d1', 1)
  assert.deepEqual(h.confirmations, [{ decisionId: 'd1', payload: { expected_revision: 1, acknowledged: true } }])
  assert.equal(h.session.state.decisions[0].status, 'confirmed')
})

test('a missing local run can still follow server-side interpreting status without inventing a receipt', async () => {
  const h = harness({ decisions: [decision('interpreting', 1)] })
  await h.session.resume()
  assert.equal(h.session.state.run, null)
  assert.equal(h.timers.size, 1)
  h.server.decisions = [decision('interpreted', 1)]
  await h.tick()
  assert.equal(h.gets.length, 0)
  assert.equal(h.timers.size, 0)
  assert.equal(h.submissions.length, 0)
})

test('an uncertain POST is replayed after reconstruction with the exact old key, content and revision', async () => {
  const first = harness({ submit: () => { throw new sut.ApiError('timeout') } })
  await first.session.resume(); await first.session.submit('d1', '去博物馆', 0)
  assert.ok(first.session.state.pendingSubmission)
  const next = harness({ records: first.records, prefix: 'new', decisions: [decision('interpreted', 1)], submit: () => run('completed') })
  await next.session.resume()
  assert.deepEqual(next.submissions, first.submissions)
  assert.equal(next.session.state.pendingSubmission, null)
  assert.equal(next.session.state.decisions[0].status, 'interpreted')
  assert.equal(next.timers.size, 0)
})

test('unknown submissions block a different decision and ignore edited text when replaying the same decision', async () => {
  let attempts = 0
  const h = harness({ submit: () => { if (++attempts === 1) throw new sut.ApiError('connection lost'); return run() } })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
  await h.session.submit('d2', '去公园', 0)
  assert.equal(h.submissions.length, 1)
  await h.session.submit('d1', '完全不同的编辑内容', 42)
  assert.deepEqual(h.submissions[0], h.submissions[1])
  h.session.dispose()
})

test('HTTP 500 keeps the uncertain command; a definite conflict refreshes the latest revision', async () => {
  const unknown = harness({ submit: () => { throw new sut.ApiError('服务器暂时不可用', { statusCode: 500 }) } })
  await unknown.session.resume(); await unknown.session.submit('d1', '去博物馆', 0)
  assert.ok(unknown.session.state.pendingSubmission)
  const h = harness({ submit: (_trip, _id, _payload, server) => {
    server.decisions = [decision('interpreted', 2, 'd1', { interpretation: '另一设备提交的新解读。' })]
    throw new sut.ApiError('协商记录已变化', { statusCode: 409, code: 'stale_decision' })
  } })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
  assert.equal(h.session.state.pendingSubmission, null)
  assert.equal(h.session.state.decisions[0].revision, 2)
  assert.equal(h.session.state.error, '协商记录已变化')
  await h.session.confirm('d1', 1)
  assert.equal(h.confirmations.length, 0)
})

test('an explicit failed interpretation permits a new key only with the latest retained revision', async () => {
  const h = harness({ get: (_trip, id, server) => {
    server.decisions = [decision('pending', 1)]
    return run('failed', id, 'd1', { error: '解读失败' })
  } })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0); await h.tick()
  assert.equal(h.timers.size, 0)
  assert.equal(h.session.state.decisions[0].revision, 1)
  await h.session.submit('d1', '去公园', 0)
  assert.equal(h.submissions.length, 1)
  await h.session.submit('d1', '去公园', 1)
  assert.deepEqual(h.submissions.map((item) => item.payload.request_id), ['consensus-a-1', 'consensus-a-2'])
  assert.equal(h.submissions[1].payload.expected_revision, 1)
  h.session.dispose()
})

test('confirmation requires the displayed interpretation and its exact revision', async () => {
  const h = harness()
  await h.session.resume(); await h.session.confirm('d1', 0)
  h.server.decisions = [decision('interpreted', 2)]
  await h.session.refresh(); await h.session.confirm('d1', 1)
  assert.equal(h.confirmations.length, 0)
  await h.session.confirm('d1', 2)
  assert.equal(h.confirmations.length, 1)
  assert.equal(h.session.state.decisions[0].status, 'confirmed')
})

test('confirmation conflict replaces the interpretation without acknowledging its unseen revision', async () => {
  const h = harness({ decisions: [decision('interpreted', 1)], confirm: (_trip, _id, _payload, server) => {
    server.decisions = [decision('interpreted', 2, 'd1', { interpretation: '最新解读：改为下午。' })]
    throw new sut.ApiError('请先查看最新解读', { statusCode: 409 })
  } })
  await h.session.resume(); await h.session.confirm('d1', 1)
  assert.equal(h.session.state.decisions[0].revision, 2)
  assert.equal(h.session.state.decisions[0].status, 'interpreted')
  assert.deepEqual(h.confirmations.map((item) => item.payload.expected_revision), [1])
})

test('a lost confirmation response is recovered by reading, without an automatic second confirmation', async () => {
  const h = harness({ decisions: [decision('interpreted', 1)], confirm: (_trip, _id, _payload, server) => {
    server.decisions = [decision('confirmed', 1)]
    throw new sut.ApiError('response lost')
  } })
  await h.session.resume(); await h.session.confirm('d1', 1); await h.session.refresh()
  assert.equal(h.session.state.decisions[0].status, 'confirmed')
  assert.equal(h.confirmations.length, 1)
})

test('multiple questions are interpreted and acknowledged separately', async () => {
  const h = harness({ decisions: [decision(), decision('pending', 0, 'd2')] })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
  await h.session.submit('d2', '去公园', 0)
  assert.equal(h.submissions.length, 1)
  await h.tick(); await h.session.confirm('d1', 1)
  await h.session.submit('d2', '去公园', 0); await h.tick(); await h.session.confirm('d2', 1)
  assert.equal(h.session.state.decisions.every((item) => item.status === 'confirmed'), true)
  assert.deepEqual(h.confirmations.map((item) => item.decisionId), ['d1', 'd2'])
  assert.equal(h.submissions.length, 2)
})

test('refresh is single-flight and cannot race a new submission or acknowledgement', async () => {
  const pending = deferred()
  let reads = 0
  const h = harness({ decisions: [decision('interpreted', 1)], list: (_trip, server) => ++reads === 1 ? server.decisions : pending.promise })
  await h.session.resume()
  const a = h.session.refresh(), b = h.session.refresh()
  await h.session.submit('d1', '去公园', 1); await h.session.confirm('d1', 1)
  assert.equal(h.submissions.length, 0); assert.equal(h.confirmations.length, 0)
  pending.resolve([decision('interpreted', 2)])
  await Promise.all([a, b])
  assert.equal(reads, 2)
})

test('a terminal receipt retries a failed decision read instead of leaving the old pending snapshot', async () => {
  let failRead = false
  const h = harness({ list: (_trip, server) => {
    if (failRead) { failRead = false; throw new sut.ApiError('暂时断网') }
    return server.decisions
  }, get: (_trip, id, server) => {
    server.decisions = [decision('interpreted', 1)]
    failRead = true
    return run('completed', id)
  } })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0); await h.tick()
  assert.equal(h.session.state.run.status, 'completed')
  assert.equal(h.timers.size, 1)
  // Keep the completed receipt but let its following read succeed.
  h.server.decisions = [decision('interpreted', 1)]
  const recovered = harness({ records: h.records, decisions: h.server.decisions, get: () => run('completed') })
  await recovered.session.resume()
  assert.equal(recovered.session.state.decisions[0].status, 'interpreted')
  assert.equal(recovered.timers.size, 0)
  h.session.dispose()
})

test('hiding during submission suppresses view changes but saves the late receipt for recovery', async () => {
  const pending = deferred()
  const h = harness({ submit: () => pending.promise })
  await h.session.resume()
  const submitting = h.session.submit('d1', '去博物馆', 0)
  h.session.pause()
  const count = h.changes.length
  pending.resolve(run())
  await submitting
  assert.equal(h.changes.length, count)
  assert.equal(h.timers.size, 0)
  assert.equal([...h.records.values()][0].run.id, 'r1')
  const next = harness({ records: h.records, decisions: [decision('interpreted', 1)], get: () => run('completed') })
  await next.session.resume()
  assert.equal(next.session.state.decisions[0].status, 'interpreted')
})

test('disposing during a read does not update the removed view or continue polling', async () => {
  const pending = deferred()
  const h = harness({ list: () => pending.promise })
  const reading = h.session.resume()
  h.session.dispose()
  const count = h.changes.length
  pending.resolve([decision('interpreting', 1)])
  await reading
  assert.equal(h.changes.length, count)
  assert.equal(h.timers.size, 0)
})

test('permission and authentication failures clear displayed interpretations and stop polling', async () => {
  for (const statusCode of [401, 403, 404]) {
    const h = harness({ get: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume(); await h.session.submit('d1', '去博物馆', 0); await h.tick()
    assert.deepEqual(h.session.state.decisions, [])
    assert.equal(h.session.state.loaded, false)
    assert.equal(h.timers.size, 0)
    await h.session.submit('d1', '去公园', 0)
    assert.equal(h.submissions.length, 1)
    if (statusCode !== 401) assert.equal(h.records.size, 0)
  }
})

test('stored consensus is isolated by organizer and trip', async () => {
  const first = harness({ submit: () => { throw new sut.ApiError('timeout') } })
  await first.session.resume(); await first.session.submit('d1', '去博物馆', 0)
  for (const scope of [{ tripId: 't1', userId: 'u2' }, { tripId: 't2', userId: 'u1' }]) {
    const next = harness({ records: first.records, scope })
    await next.session.resume()
    assert.equal(next.session.state.pendingSubmission, null)
    assert.equal(next.submissions.length, 0)
  }
})

test('an obsolete receipt cannot overwrite another page\'s newer command', async () => {
  const pending = deferred()
  const old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.submit('d1', '去博物馆', 0)
  const late = old.session.refresh()
  const next = harness({ records: old.records, prefix: 'b', decisions: [decision('pending', 1)], get: () => run('failed') })
  await next.session.resume(); await next.session.submit('d1', '改去公园', 1)
  pending.resolve(run('running'))
  await late
  const saved = [...old.records.values()][0]
  assert.equal(saved.operationId, 'consensus-b-1')
  assert.equal(old.timers.size, 0)
  next.session.dispose()
})

test('an obsolete 404 cannot discard a newer page\'s receipt', async () => {
  const pending = deferred()
  const old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.submit('d1', '去博物馆', 0)
  const late = old.session.refresh()
  const next = harness({ records: old.records, prefix: 'b', decisions: [decision('pending', 1)], get: () => run('failed') })
  await next.session.resume(); await next.session.submit('d1', '改去公园', 1)
  pending.reject(new sut.ApiError('old missing', { statusCode: 404 }))
  await late
  assert.equal([...old.records.values()][0].operationId, 'consensus-b-1')
  assert.equal(old.timers.size, 0)
  next.session.dispose()
})

test('a late rejected confirmation cannot discard another page\'s newer interpretation receipt', async () => {
  for (const statusCode of [403, 404]) {
    const pending = deferred()
    const old = harness({ decisions: [decision('interpreted', 1), decision('pending', 0, 'd2')], confirm: () => pending.promise })
    await old.session.resume()
    const late = old.session.confirm('d1', 1)
    const next = harness({ records: old.records, prefix: 'b', decisions: [decision('confirmed', 1), decision('pending', 0, 'd2')] })
    await next.session.resume(); await next.session.submit('d2', '去公园', 0)
    pending.reject(new sut.ApiError('不可访问', { statusCode }))
    await late
    assert.equal([...old.records.values()][0].operationId, 'consensus-b-1')
    assert.equal(old.timers.size, 0)
    next.session.dispose()
  }
})

test('a late running reply cannot regress the same receipt after another page completed it', async () => {
  const pending = deferred()
  const old = harness({ get: () => pending.promise })
  await old.session.resume(); await old.session.submit('d1', '去博物馆', 0)
  const late = old.session.refresh()
  old.session.pause()
  const next = harness({ records: old.records, decisions: [decision('interpreted', 1)], get: () => run('completed') })
  await next.session.resume()
  pending.resolve(run('running'))
  await late
  assert.equal([...old.records.values()][0].run.status, 'completed')
})

test('no consensus is sent if durable storage is unavailable', async () => {
  const h = harness({ failStorage: true })
  await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
  assert.equal(h.submissions.length, 0)
  assert.match(h.session.state.error, /保存|存储/)
  assert.equal(h.session.state.busy, false)
})

test('malformed or wrong-scope receipts stay uncertain and cannot be displayed as an interpretation', async () => {
  for (const receipt of [run('pending', 'r1', 'd2'), run('completed', 'r1', 'd1', { trip_id: 'other' }), run('completed', 'r1', 'd1', { kind: 'generate' })]) {
    const h = harness({ submit: () => receipt })
    await h.session.resume(); await h.session.submit('d1', '去博物馆', 0)
    assert.equal(h.session.state.run, null)
    assert.ok(h.session.state.pendingSubmission)
    assert.equal(h.timers.size, 0)
  }
})

test('structured place or hard-conflict decisions require an explicit valid selection', async () => {
  for (const kind of ['place_selection', 'hard_conflict']) {
    const h = harness({ decisions: [decision('pending', 0, 'd1', { kind, target_version: 1, option_effects: [{ action: 'keep' }, { action: 'skip' }], selected_option_index: null })] })
    await h.session.resume()
    for (const selection of [undefined, null, -1, 2, 0.5]) await h.session.submit('d1', '我们选择第一个地点', 0, selection)
    assert.equal(h.submissions.length, 0)
    await h.session.submit('d1', '我们选择第一个地点', 0, 0)
    assert.equal(h.submissions.length, 1)
    assert.equal(h.submissions[0].payload.selected_option_index, 0)
    assert.equal(h.server.decisions[0].selected_option_index, 0)
    h.session.dispose()
  }
})

test('an unknown structured-selection POST recovers the original selection rather than a changed choice', async () => {
  const decisions = [decision('pending', 0, 'd1', { kind: 'hard_conflict', option_effects: [{ action: 'keep' }, { action: 'skip' }] })]
  const first = harness({ decisions, submit: () => { throw new sut.ApiError('lost response') } })
  await first.session.resume(); await first.session.submit('d1', '小队决定保留必去地点', 0, 0)
  const next = harness({ records: first.records, decisions })
  await next.session.resume()
  assert.equal(next.submissions[0].payload.selected_option_index, 0)
  assert.equal(next.submissions[0].payload.content, '小队决定保留必去地点')
  assert.equal(next.submissions[0].payload.request_id, first.submissions[0].payload.request_id)
  first.session.dispose(); next.session.dispose()
})

test('V2 and V3 discussion interpretations accept their own target without auto-generating a version', async () => {
  for (const target of [2, 3]) {
    const h = harness({ decisions: [decision('pending', 0, 'd1', { kind: 'revision', target_version: target })],
      submit: (_trip, id, payload, server) => {
        server.decisions = [decision('interpreted', 1, id, { kind: 'revision', target_version: target, content: payload.content })]
        return run('completed', 'revision-interpret', id, { target_version: target })
      } })
    await h.session.resume(); await h.session.submit('d1', '小队同意修改第二天下午安排', 0)
    assert.equal(h.session.state.run.target_version, target)
    assert.equal(h.session.state.decisions[0].status, 'interpreted')
    await h.session.confirm('d1', 1)
    assert.equal(h.session.state.decisions[0].status, 'confirmed')
    assert.deepEqual(h.calls.filter(x => x === 'submit'), ['submit'])
    h.session.dispose()
  }
})

test('an interpretation receipt from another target version stays uncertain', async () => {
  const h = harness({ decisions: [decision('pending', 0, 'd1', { kind: 'revision', target_version: 3 })],
    submit: () => run('completed', 'old-version', 'd1', { target_version: 2 }) })
  await h.session.resume(); await h.session.submit('d1', '本轮群聊结论', 0)
  assert.equal(h.session.state.run, null)
  assert.ok(h.session.state.pendingSubmission)
  h.session.dispose()
})

test('feedback invalidation prevents confirming a previously displayed discussion revision', async () => {
  const h = harness({ decisions: [decision('interpreted', 1, 'd1', { kind: 'revision', target_version: 2 })] })
  await h.session.resume()
  h.server.decisions = [decision('pending', 2, 'd1', { kind: 'revision', target_version: 2, content: null })]
  await h.session.refresh(); await h.session.confirm('d1', 1)
  assert.equal(h.confirmations.length, 0)
})
