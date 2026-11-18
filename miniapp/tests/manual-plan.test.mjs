import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const copy = value => structuredClone(value)
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
const issue = (code = 'outside_member_window', node_id = 'n1') => ({ code, node_id, severity: 'error', message: '请调整此节点的安排' })
const plan = () => ({ id: 'p1', trip_id: 't1', version: 1, name: '已确认的行程', score: 80,
  estimated_cost_per_member: 50, pace: 'balanced', summary: '编辑测试', warnings: ['原有待核实事项'],
  days: [{ day: 1, city: '广州', theme: '休闲', nodes: [
    { id: 'n1', poi_id: null, type: 'rest', city: '广州', title: '上午休息', start_time: '10:00', end_time: '11:00', estimated_cost: 10, description: '休息', inspirations: [] },
    { id: 'n2', poi_id: null, type: 'meal', city: '广州', title: '午餐', start_time: '12:00', end_time: '13:00', estimated_cost: 20, description: '午餐', inspirations: [] },
  ] }] })
function harness(options = {}) {
  const changes = [], calls = [], puts = []
  const server = {
    trip: { id: 't1', title: '编辑验收', organizer_id: 'u1', status: 'confirmed', current_version: 1,
      start_date: '2099-08-01', start_time: '09:00', end_date: '2099-08-01', end_time: '18:00', days: 1,
      cities: [{ city: '广州', day_start: null, day_end: null, theme: '休闲' }], members: [{ id: 'u1' }, { id: 'u2' }] },
    current: { trip_id: 't1', version: 1, plan: plan(), manual_revision: 0 },
    versions: { versions: [{ plan_id: 'p1', version: 1 }], manual_revision: 0,
      confirmation: { plan_id: 'p1', user_id: 'u1', direct_lock: true, unanimous: false, confirmed_at: '2099-01-01T00:00:00Z' }, confirmation_applies_to_original: false },
  }
  function save(command, warnings = []) {
    const saved = copy(command.plan)
    saved.warnings = [...new Set([...saved.warnings, ...warnings])]
    server.current.plan = saved
    server.current.manual_revision += 1
    server.versions.manual_revision = server.current.manual_revision
    server.versions.confirmation_applies_to_original = true
    return { plan: copy(saved), manual_revision: server.current.manual_revision,
      validation_issues: warnings.map(message => ({ code: 'transport_unverified', severity: 'warning', message, node_id: null })), confirmation_applies_to_original: true }
  }
  const session = sut.createManualPlanSession({ tripId: 't1', userId: 'u1', ...options.scope }, {
    authenticate: options.storedAuth ? undefined : async () => options.authenticate ? options.authenticate() : { id: options.scope?.userId || 'u1' },
    sessionKey: options.sessionKey,
    onChange: state => changes.push(copy(state)),
    api: {
      async getTrip(id) { calls.push('trip'); return copy(options.trip ? await options.trip(server) : server.trip) },
      async getCurrent(id) { calls.push('current'); return copy(options.current ? await options.current(server) : server.current) },
      async listVersions(id) { calls.push('versions'); return copy(options.versions ? await options.versions(server) : server.versions) },
      async updateCurrent(id, command) { calls.push('PUT'); puts.push(copy(command)); return copy(options.put ? await options.put(command, server, save) : save(command)) },
    },
  })
  function edit(change = draft => { draft.days[0].nodes[0].description = '更新休息安排' }) {
    const draft = copy(session.state.draft); change(draft); session.setDraft(draft); return draft
  }
  return { session, server, puts, calls, changes, save, edit }
}

test('loading the current confirmed plan never automatically saves or alters its confirmation', async () => {
  const h = harness(), confirmation = copy(h.server.versions.confirmation)
  await h.session.resume()
  assert.equal(h.session.state.loaded, true); assert.equal(h.session.state.dirty, false)
  assert.equal(h.puts.length, 0); assert.deepEqual(h.server.versions.confirmation, confirmation)
})

test('draft edits are copied while the base and caller objects remain independent', async () => {
  const h = harness(); await h.session.resume()
  const draft = h.edit(); draft.days[0].nodes[0].title = '调用方继续修改'
  assert.equal(h.session.state.base.days[0].nodes[0].description, '休息')
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
  assert.equal(h.session.state.draft.days[0].nodes[0].title, '上午休息')
  assert.equal(h.session.state.dirty, true)
})

test('only the loaded identity is used and clearing cost input preserves NaN for validation', async () => {
  const h = harness(); await h.session.resume()
  h.edit(draft => { draft.id = 'other'; draft.trip_id = 'other'; draft.version = 3; draft.days[0].nodes[0].estimated_cost = NaN })
  assert.equal(h.session.state.draft.id, 'p1'); assert.equal(h.session.state.draft.trip_id, 't1'); assert.equal(h.session.state.draft.version, 1)
  assert.equal(Number.isNaN(h.session.state.draft.days[0].nodes[0].estimated_cost), true)
  await h.session.save()
  assert.equal(h.puts.length, 0); assert.ok(h.session.state.issues.some(item => item.severity === 'error'))
})

test('saving sends the full plan with its base revision and preserves the AI version', async () => {
  const h = harness(); await h.session.resume(); h.edit()
  const saved = await h.session.save()
  assert.equal(saved.manual_revision, 1)
  assert.deepEqual(h.puts[0], { plan_id: 'p1', expected_manual_revision: 0, plan: saved.plan })
  assert.equal(h.session.state.draft.version, 1); assert.equal(h.session.state.manualRevision, 1)
  assert.equal(h.session.state.dirty, false); assert.equal(h.puts.length, 1)
})

test('success preserves all returned warnings and node-linked validation messages', async () => {
  const h = harness({ put: (command, server, save) => save(command, ['新增交通待核实']) })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.deepEqual(h.session.state.draft.warnings, ['原有待核实事项', '新增交通待核实'])
  assert.equal(h.session.state.issues[0].severity, 'warning')
  await h.session.refresh()
  assert.equal(h.session.state.issues[0].severity, 'warning')
  assert.deepEqual(h.session.state.draft.warnings, ['原有待核实事项', '新增交通待核实'])
})

function addTransportFixture(h) {
  const { plan } = h.server.current
  const firstDay = plan.days[0]
  function transfers(nodes, fare) {
    return [{ from_node_id: nodes[0].id, to_node_id: nodes[1].id,
      from_title: nodes[0].title, to_title: nodes[1].title, departure_time: '11:00', selected_mode: 'transit',
      adjusted_minutes: 0, requires_review: false, options: [{ mode: 'transit', duration_minutes: 10,
        walking_minutes: 2, reference_cost_per_member_cny: fare, taxi_cost_per_vehicle_cny: null, note: null }] }]
  }
  firstDay.transfers = transfers(firstDay.nodes, 6)
  const secondDay = { ...copy(firstDay), day: 2, nodes: firstDay.nodes.map(node => ({ ...node, id: `d2-${node.id}` })) }
  secondDay.transfers = transfers(secondDay.nodes, 4)
  plan.days.push(secondDay)
  plan.estimated_cost_per_member = 75
  plan.transport_cost_per_member = 10
  plan.warnings.push('待核实｜行程交通：第一天路线待检查', '旧票价待核实')
  plan.cost_warnings = ['旧票价待核实']
  plan.cost_status = 'unverified'
  h.server.trip.days = 2
  h.server.trip.end_date = '2099-08-02'
}

function saveWithInvalidatedTransport(command, save, change = () => {}) {
  const normalized = copy(command)
  normalized.plan.days[0].transfers = []
  normalized.plan.days[0].nodes[1].cost_status = 'estimated'
  normalized.plan.transport_cost_per_member = 4
  normalized.plan.estimated_cost_per_member -= 6
  normalized.plan.warnings = ['原有待核实事项', '待核实｜行程交通：重新核对第一天路线', '当前费用为估算，待核实']
  normalized.plan.cost_warnings = ['当前费用为估算，待核实']
  change(normalized.plan)
  return save(normalized)
}

for (const lostReceipt of [false, true]) {
  test(`edited schedule accepts the server’s fare normalization ${lostReceipt ? 'after losing the PUT receipt' : 'on success'}`, async () => {
    const h = harness({ put: (command, _server, save) => {
      const result = saveWithInvalidatedTransport(command, save)
      if (lostReceipt) throw new sut.ApiError('连接中断')
      return result
    } })
    addTransportFixture(h)
    await h.session.resume()
    h.edit(draft => { draft.days[0].nodes[1].start_time = '12:15' })
    const saved = await h.session.save()
    assert.equal(saved.manual_revision, 1)
    assert.equal(h.session.state.uncertain, false)
    assert.equal(h.session.state.dirty, false)
    assert.equal(h.session.state.draft.estimated_cost_per_member, 69)
    assert.deepEqual(h.session.state.draft.days[0].transfers, [])
    assert.deepEqual(h.session.state.draft.days[1].transfers, h.puts[0].plan.days[1].transfers)
    await h.session.refresh()
    assert.equal(h.session.state.manualRevision, 1)
    assert.equal(h.session.state.conflict, false)
    assert.equal(h.puts.length, 1)
  })
}

test('restaurant association can save with either a reference quote or an unknown price while fares are reconciled', async () => {
  for (const amount of [68, null]) {
    const h = harness({ put: (command, _server, save) => saveWithInvalidatedTransport(command, save) })
    addTransportFixture(h)
    await h.session.resume()
    h.edit(draft => {
      sut.attachCatalogPoi(draft.days[0].nodes[0], { id: 'restaurant', name: '目录餐厅', city: '广州',
        category: 'meal', ticket_cny: null, reference_cost_cny: amount }, ['广州'])
      draft.estimated_cost_per_member = sut.calculateManualCostSubtotal(draft, h.session.state.base)
    })
    const saved = await h.session.save()
    assert.equal(saved.manual_revision, 1)
    assert.equal(h.session.state.uncertain, false)
    assert.equal(h.puts.length, 1)
    assert.equal(saved.plan.days[0].nodes[0].estimated_cost, amount ?? 0)
    assert.equal(saved.plan.days[0].nodes[0].cost_status, amount === null ? 'unknown' : 'estimated')
    assert.equal(saved.plan.estimated_cost_per_member, 54 + (amount ?? 0))
    assert.equal(saved.plan.transport_cost_per_member, 4)
  }
})

test('reconciliation rejects unexpected totals or route changes despite matching editable content', async () => {
  for (const change of [
    plan => { plan.estimated_cost_per_member -= 1 },
    plan => { plan.days[1].transfers = [] },
  ]) {
    const h = harness({ put: (command, _server, save) => saveWithInvalidatedTransport(command, save, change) })
    addTransportFixture(h)
    await h.session.resume()
    h.edit(draft => { draft.days[0].nodes[1].start_time = '12:15' })
    assert.equal(await h.session.save(), null)
    assert.equal(h.session.state.uncertain, true)
    assert.equal(h.session.state.dirty, true)
    assert.equal(h.session.state.manualRevision, 0)
    assert.equal(h.puts.length, 1)
  }
})

test('an unchanged draft and an unactivated editor cannot create manual revisions', async () => {
  const h = harness(); await h.session.save(); await h.session.resume(); await h.session.save()
  assert.equal(h.puts.length, 0)
})

test('ordinary members, removed organizers and unconfirmed or dissolved trips cannot load editable data', async () => {
  for (const change of [trip => { trip.organizer_id = 'u2' }, trip => { trip.members = [{ id: 'u2' }] },
    trip => { trip.status = 'reviewing' }, trip => { trip.status = 'dissolved' }]) {
    const h = harness({ trip: server => { const trip = copy(server.trip); change(trip); return trip } })
    await h.session.resume(); await h.session.save()
    assert.equal(h.session.state.base, null); assert.equal(h.session.state.draft, null); assert.equal(h.puts.length, 0)
  }
})

test('a wrong trip, AI version, revision or missing confirmation fails closed', async () => {
  for (const options of [
    { current: server => ({ ...server.current, trip_id: 'other' }) },
    { current: server => ({ ...server.current, version: 2 }) },
    { current: server => ({ ...server.current, manual_revision: 2 }) },
    { versions: server => ({ ...server.versions, confirmation: null }) },
  ]) {
    const h = harness(options); await h.session.resume(); await h.session.save()
    assert.equal(h.session.state.loaded, false); assert.equal(h.puts.length, 0)
  }
})

test('background refresh preserves unsaved text and never rebases it onto another revision', async () => {
  const h = harness(); await h.session.resume(); h.edit()
  h.server.current.plan.days[0].nodes[0].description = '其他页面的安排'
  h.server.current.manual_revision = 1; h.server.versions.manual_revision = 1; h.server.versions.confirmation_applies_to_original = true
  await h.session.refresh()
  assert.equal(h.session.state.conflict, true)
  assert.equal(h.session.state.manualRevision, 0)
  assert.equal(h.session.state.base.days[0].nodes[0].description, '休息')
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
  await h.session.save(); assert.equal(h.puts.length, 0)
})

test('only an explicit discard reload adopts the new revision and drops the old draft', async () => {
  const h = harness(); await h.session.resume(); h.edit()
  h.server.current.plan.days[0].nodes[0].description = '别人已保存'
  h.server.current.manual_revision = 1; h.server.versions.manual_revision = 1
  await h.session.refresh(); await h.session.discardAndReload()
  assert.equal(h.session.state.conflict, false); assert.equal(h.session.state.dirty, false)
  assert.equal(h.session.state.manualRevision, 1)
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '别人已保存')
})

test('preflight detects a newly saved remote revision before sending any PUT', async () => {
  const h = harness(); await h.session.resume(); h.edit()
  h.server.current.manual_revision = 1; h.server.versions.manual_revision = 1
  await h.session.save()
  assert.equal(h.puts.length, 0); assert.equal(h.session.state.conflict, true); assert.equal(h.session.state.dirty, true)
})

test('a server 409 preserves the draft and blocks further PUTs until explicit discard', async () => {
  const h = harness({ put: () => { throw new sut.ApiError('行程已被修改，请刷新', { statusCode: 409, code: 'stale_revision' }) } })
  await h.session.resume(); h.edit(); await h.session.save(); await h.session.refresh(); await h.session.save()
  assert.equal(h.puts.length, 1); assert.equal(h.session.state.conflict, true)
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
  await h.session.discardAndReload(); assert.equal(h.session.state.conflict, false)
})

test('server validation errors remain visible across refresh and can be corrected without losing draft', async () => {
  let count = 0
  const h = harness({ put: (command, server, save) => { if (++count === 1) throw new sut.ApiError('修改未通过校验，未保存', { statusCode: 422, issues: [issue()] }); return save(command) } })
  await h.session.resume(); h.edit(); await h.session.save(); await h.session.refresh()
  assert.equal(h.session.state.issues[0].node_id, 'n1'); assert.match(h.session.state.error, /未保存/)
  assert.equal(h.session.state.conflict, false); assert.equal(h.session.state.dirty, true)
  h.edit(draft => { draft.days[0].nodes[0].description = '已按校验修正' }); await h.session.save()
  assert.equal(h.puts.length, 2); assert.equal(h.session.state.manualRevision, 1)
})

test('two save clicks share one in-flight mutation instead of creating two revisions', async () => {
  const pending = deferred(), h = harness({ put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); h.edit()
  const first = h.session.save(), second = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  assert.equal(h.puts.length, 1)
  pending.resolve(); await Promise.all([first, second])
  assert.equal(h.session.state.manualRevision, 1)
})

test('lost PUT receipt is reconciled by GET and permits only appended server warnings', async () => {
  const h = harness({ put: (command, server, save) => { save(command, ['营业信息待核实']); throw new sut.ApiError('timeout') } })
  await h.session.resume(); h.edit(); const result = await h.session.save()
  assert.equal(result.manual_revision, 1); assert.equal(h.puts.length, 1)
  assert.equal(h.session.state.uncertain, false); assert.equal(h.session.state.dirty, false)
  assert.equal(h.session.state.draft.warnings.includes('营业信息待核实'), true)
})

test('a server 500 after saving can be recovered without another PUT', async () => {
  const h = harness({ put: (command, server, save) => { save(command); throw new sut.ApiError('server error', { statusCode: 500 }) } })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.equal(h.puts.length, 1); assert.equal(h.session.state.manualRevision, 1); assert.equal(h.session.state.uncertain, false)
})

test('an unconfirmed network failure locks saving and preserves the entire candidate until explicit discard', async () => {
  const h = harness({ put: () => { throw new sut.ApiError('网络中断') } })
  await h.session.resume(); h.edit(); await h.session.save(); await h.session.refresh(); await h.session.save()
  assert.equal(h.puts.length, 1); assert.equal(h.session.state.uncertain, true); assert.equal(h.session.state.dirty, true)
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
  await h.session.discardAndReload()
  assert.equal(h.session.state.uncertain, false); assert.equal(h.session.state.dirty, false)
})

test('an uncertain save never mistakes a different plan body for this candidate', async () => {
  const h = harness({ put: (command, server, save) => { const different = copy(command); different.plan.days[0].nodes[0].title = '另一个人的修改'; save(different); throw new sut.ApiError('lost') } })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.equal(h.session.state.uncertain, true); assert.equal(h.session.state.conflict, true); assert.equal(h.puts.length, 1)
})

test('matching content at a later revision is not proof that this one PUT saved it', async () => {
  const h = harness({ put: (command, server, save) => { save(command); server.current.manual_revision = 2; server.versions.manual_revision = 2; throw new sut.ApiError('lost') } })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.equal(h.session.state.uncertain, true); assert.equal(h.session.state.conflict, true); assert.equal(h.puts.length, 1)
})

test('a later refresh can recognize a delayed save without another mutation', async () => {
  const h = harness({ put: () => { throw new sut.ApiError('lost') } })
  await h.session.resume(); const candidate = h.edit(); await h.session.save()
  h.save({ plan: candidate }); await h.session.refresh()
  assert.equal(h.session.state.uncertain, false); assert.equal(h.session.state.manualRevision, 1); assert.equal(h.puts.length, 1)
})

test('preflight network failure does not become an uncertain PUT', async () => {
  let count = 0
  const h = harness({ current: server => { if (++count > 1) throw new sut.ApiError('读取失败'); return server.current } })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.equal(h.puts.length, 0); assert.equal(h.session.state.uncertain, false); assert.equal(h.session.state.dirty, true)
})

test('a malformed save receipt is not accepted, but the actual server write can be read back', async () => {
  const h = harness({ put: (command, server, save) => { const response = save(command); response.manual_revision = 99; return response } })
  await h.session.resume(); h.edit(); const result = await h.session.save()
  assert.equal(result.manual_revision, 1); assert.equal(h.puts.length, 1)
})

test('permission or membership loss clears the editor and private draft without retrying', async () => {
  for (const statusCode of [403, 404]) {
    const h = harness({ put: () => { throw new sut.ApiError('不可访问', { statusCode }) } })
    await h.session.resume(); h.edit(); await h.session.save()
    assert.equal(h.session.state.draft, null); assert.equal(h.session.state.base, null); assert.equal(h.session.state.loaded, false)
  }
})

test('a read 401 locks editing and preserves the draft until the same user is verified again', async () => {
  let expired = false
  const h = harness({ current: server => { if (expired) throw new sut.ApiError('登录过期', { statusCode: 401 }); return server.current } })
  await h.session.resume(); const draft = h.edit()
  expired = true; await h.session.refresh()
  assert.equal(h.session.state.loaded, false); assert.equal(h.session.state.authRequired, true)
  assert.equal(h.session.state.dirty, true); assert.deepEqual(h.session.state.draft, draft)
  const edited = copy(draft); edited.name = '锁定期间不可输入'; h.session.setDraft(edited); await h.session.save()
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.puts.length, 0)
  expired = false; await h.session.refresh()
  assert.equal(h.session.state.loaded, true); assert.equal(h.session.state.authRequired, false)
  assert.equal(h.session.state.error, ''); assert.deepEqual(h.session.state.draft, draft)
  assert.equal(h.session.state.dirty, true); assert.equal(h.puts.length, 0)
})

test('authentication network failure keeps the draft locked, and a different user clears it', async () => {
  let authError = null, userId = 'u1'
  const h = harness({ authenticate: () => { if (authError) throw authError; return { id: userId } } })
  await h.session.resume(); const draft = h.edit(), reads = h.calls.length
  authError = new sut.ApiError('登录失效', { statusCode: 401 }); await h.session.refresh()
  authError = new sut.ApiError('网络断开'); await h.session.refresh()
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.loaded, false)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.calls.length, reads)
  authError = null; userId = 'u2'; await h.session.refresh()
  assert.equal(h.session.state.draft, null); assert.equal(h.session.state.base, null)
  assert.equal(h.session.state.dirty, false); assert.equal(h.puts.length, 0)
})

test('a session change during snapshot reads cannot reopen an authenticated editor', async () => {
  let key = 'original', wait = false
  const pending = deferred(), h = harness({ sessionKey: () => key,
    current: server => wait ? pending.promise : server.current })
  await h.session.resume(); const draft = h.edit(); wait = true
  const reading = h.session.refresh()
  while (h.calls.filter(call => call === 'current').length < 2) await Promise.resolve()
  key = 'new-session'; pending.resolve(copy(h.server.current)); await reading
  assert.equal(h.session.state.loaded, false); assert.equal(h.session.state.authRequired, true)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.puts.length, 0)
})

test('a session change after snapshot verification cannot unlock a preserved draft', async () => {
  let key = 'original', expired = false, changeAtReturn = false, reads = 0
  const h = harness({ authenticate: () => { if (expired) throw new sut.ApiError('失效', { statusCode: 401 }); return { id: 'u1' } },
    sessionKey: () => {
      const verified = key
      if (changeAtReturn && ++reads === 2) queueMicrotask(() => { key = 'new-session' })
      return verified
    } })
  await h.session.resume(); const draft = h.edit(); expired = true; await h.session.refresh()
  expired = false; changeAtReturn = true; await h.session.refresh()
  assert.equal(key, 'new-session'); assert.equal(h.session.state.authRequired, true)
  assert.equal(h.session.state.loaded, false); assert.deepEqual(h.session.state.draft, draft)
  assert.equal(h.puts.length, 0)
})

test('reauthentication detects a concurrent server revision and retains the original draft', async () => {
  let expired = false
  const h = harness({ authenticate: () => { if (expired) throw new sut.ApiError('失效', { statusCode: 401 }); return { id: 'u1' } } })
  await h.session.resume(); const draft = h.edit(); expired = true; await h.session.refresh()
  h.save({ plan: { ...plan(), name: '其他页面修改' } })
  expired = false; await h.session.refresh(); await h.session.save()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.conflict, true)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.session.state.manualRevision, 0)
  assert.equal(h.puts.length, 0)
})

test('a definite PUT 401 preserves the draft and does not replay the save on recovery', async () => {
  const h = harness({ put: () => { throw new sut.ApiError('登录失效', { statusCode: 401 }) } })
  await h.session.resume(); const draft = h.edit(); await h.session.save(); await h.session.save()
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.dirty, true); assert.deepEqual(h.session.state.draft, draft)
  await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.loaded, true)
  assert.equal(h.session.state.uncertain, false); assert.deepEqual(h.session.state.draft, draft)
  assert.equal(h.puts.length, 1)
})

test('a lost PUT receipt followed by 401 retains the pending write for readback after recovery', async () => {
  let expired = false
  const h = harness({ current: server => { if (expired) throw new sut.ApiError('登录失效', { statusCode: 401 }); return server.current },
    put: (command, server, save) => { save(command); expired = true; throw new sut.ApiError('回执丢失') } })
  await h.session.resume(); h.edit(); await h.session.save()
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, true)
  assert.equal(h.session.state.dirty, true); await h.session.save(); assert.equal(h.puts.length, 1)
  expired = false; await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.dirty, false); assert.equal(h.session.state.manualRevision, 1)
  assert.equal(h.puts.length, 1)
})

test('a successful PUT from an older session stays locked until the same user can read it back', async () => {
  let key = 'original'
  const pending = deferred(), h = harness({ sessionKey: () => key,
    put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); const draft = h.edit(), saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  key = 'renewed'; pending.resolve(); await saving
  assert.equal(h.session.state.loaded, false); assert.equal(h.session.state.authRequired, true)
  assert.equal(h.session.state.uncertain, true); assert.equal(h.session.state.dirty, true)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.session.state.manualRevision, 0)
  await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.dirty, false); assert.equal(h.session.state.manualRevision, 1)
  assert.equal(h.puts.length, 1)
})

test('switching members while PUT is pending never publishes its stale response to the new member', async () => {
  let userId = 'u1'
  const pending = deferred(), h = harness({ sessionKey: () => userId, authenticate: () => ({ id: userId }),
    put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  userId = 'u2'; pending.resolve(); await saving
  assert.equal(h.session.state.loaded, false); assert.equal(h.session.state.authRequired, true)
  await h.session.refresh()
  assert.equal(h.session.state.draft, null); assert.equal(h.session.state.base, null)
  assert.equal(h.session.state.loaded, false); assert.equal(h.puts.length, 1)
})

test('the real auth integration retains a successful pending PUT when storage loses its token', async (t) => {
  const original = globalThis.uni, storage = new Map([['authToken', 'old-token'], ['currentUser', { id: 'u1' }]])
  t.after(() => { globalThis.uni = original })
  globalThis.uni = {
    getStorageSync: key => storage.get(key) || '', setStorageSync: (key, value) => storage.set(key, value),
    removeStorageSync: key => storage.delete(key),
    request: options => { assert.match(options.url, /\/api\/users\/me$/); options.success({ statusCode: 200, data: { id: 'u1' } }) },
  }
  const pending = deferred(), h = harness({ storedAuth: true,
    put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  storage.delete('authToken'); storage.delete('currentUser'); pending.resolve(); await saving
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, true)
  assert.equal(h.session.state.dirty, true); assert.equal(h.session.state.loaded, false)
  storage.set('authToken', 'new-token'); storage.set('currentUser', { id: 'u1' }); await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.manualRevision, 1); assert.equal(h.puts.length, 1)
})

test('a definite PUT validation rejection during a session change locks without inventing a pending write', async () => {
  let key = 'original'
  const pending = deferred(), h = harness({ sessionKey: () => key, put: () => pending.promise })
  await h.session.resume(); const draft = h.edit(), saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  key = 'renewed'; pending.reject(new sut.ApiError('校验拒绝', { statusCode: 422, issues: [issue()] })); await saving
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, false)
  await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.uncertain, false)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.puts.length, 1)
})

test('a pending write missing from the server stays uncertain across reauthentication', async () => {
  let expired = false
  const h = harness({ authenticate: () => { if (expired) throw new sut.ApiError('登录失效', { statusCode: 401 }); return { id: 'u1' } },
    put: () => { expired = true; throw new sut.ApiError('回执丢失') } })
  await h.session.resume(); const draft = h.edit(); await h.session.save()
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, true)
  expired = false; await h.session.refresh(); await h.session.save()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.uncertain, true)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.puts.length, 1)
})

test('a late definite PUT 401 preserves the hidden draft without leaving an uncertain save', async () => {
  const pending = deferred(), h = harness({ put: () => pending.promise })
  await h.session.resume(); const draft = h.edit(), saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.pause(); pending.reject(new sut.ApiError('明确未授权', { statusCode: 401 })); await saving
  await h.session.resume()
  assert.equal(h.session.state.authRequired, true); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.busy, false); assert.deepEqual(h.session.state.draft, draft)
  await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.loaded, true)
  assert.deepEqual(h.session.state.draft, draft); assert.equal(h.puts.length, 1)
})

test('reauthentication clears its own message while preserving server validation issues', async () => {
  let expired = false
  const h = harness({ authenticate: () => { if (expired) throw new sut.ApiError('失效', { statusCode: 401 }); return { id: 'u1' } },
    put: () => { throw new sut.ApiError('需要调整', { statusCode: 422, issues: [issue()] }) } })
  await h.session.resume(); h.edit(); await h.session.save()
  expired = true; await h.session.refresh(); expired = false; await h.session.refresh()
  assert.equal(h.session.state.authRequired, false); assert.equal(h.session.state.error, '')
  assert.equal(h.session.state.issues[0].node_id, 'n1'); assert.equal(h.session.state.dirty, true)
  assert.equal(h.puts.length, 1)
})

test('dissolving a trip while a draft is open clears editing data on refresh', async () => {
  const h = harness(); await h.session.resume(); h.edit(); h.server.trip.status = 'dissolved'; await h.session.refresh()
  assert.equal(h.session.state.draft, null); assert.equal(h.session.state.base, null)
})

test('an expired confirmed trip is not editable through a direct editor route', async () => {
  const h = harness()
  h.server.trip.start_date = '2000-01-01'; h.server.trip.end_date = '2000-01-01'
  await h.session.resume(); await h.session.save()
  assert.equal(h.session.state.loaded, false); assert.equal(h.session.state.draft, null); assert.equal(h.puts.length, 0)
})

test('hiding during preflight cannot revive the stale save click on return', async () => {
  const pending = deferred(); let count = 0
  const h = harness({ current: server => ++count === 2 ? pending.promise : server.current })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  h.session.pause(); const returning = h.session.resume(); pending.resolve(copy(h.server.current))
  await Promise.all([saving, returning])
  assert.equal(h.puts.length, 0); assert.equal(h.session.state.busy, false); assert.equal(h.session.state.dirty, true)
})

test('a late accepted PUT does not update a hidden view and is reconciled on return', async () => {
  const pending = deferred(), h = harness({ put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.pause(); const count = h.changes.length; pending.resolve(); await saving
  assert.equal(h.changes.length, count)
  await h.session.resume()
  assert.equal(h.session.state.manualRevision, 1); assert.equal(h.session.state.dirty, false); assert.equal(h.puts.length, 1)
})

test('returning before an old PUT completes unlocks the view without publishing its late result', async () => {
  const pending = deferred(), h = harness({ put: (command, server, save) => pending.promise.then(() => save(command)) })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.pause(); const returning = h.session.resume()
  assert.equal(h.session.state.busy, true)
  pending.resolve(); await Promise.all([saving, returning])
  assert.equal(h.session.state.busy, false); assert.equal(h.session.state.manualRevision, 1); assert.equal(h.puts.length, 1)
})

test('discard starts a new read epoch so an earlier GET cannot overwrite the explicitly loaded revision', async () => {
  const pending = deferred(); let count = 0
  const h = harness({ current: server => ++count === 2 ? pending.promise : server.current })
  await h.session.resume(); const old = copy(h.server.current), reading = h.session.refresh()
  while (h.calls.filter(call => call === 'current').length < 2) await Promise.resolve()
  h.server.current.plan.days[0].nodes[0].description = '最新行程'
  h.server.current.manual_revision = 1; h.server.versions.manual_revision = 1
  await h.session.discardAndReload(); pending.resolve(old); await reading
  assert.equal(h.session.state.manualRevision, 1); assert.equal(h.session.state.draft.days[0].nodes[0].description, '最新行程')
})

test('disposing a trip scope suppresses old reads and all future saves', async () => {
  const pending = deferred(), h = harness({ current: () => pending.promise })
  const reading = h.session.resume(); h.session.dispose(); const count = h.changes.length
  pending.resolve(copy(h.server.current)); await reading; await h.session.save()
  assert.equal(h.changes.length, count); assert.equal(h.puts.length, 0)
})

test('demo and empty login scopes cannot load or save a real editor', async () => {
  for (const scope of [{ tripId: 'demo-trip' }, { userId: '' }]) {
    const h = harness({ scope }); await h.session.resume(); await h.session.save()
    assert.equal(h.calls.length, 0); assert.equal(h.session.state.loaded, false)
  }
})

test('a late 422 while hidden preserves the draft and restores its issues without an uncertain-save lock', async () => {
  const pending = deferred(); let count = 0
  const h = harness({ put: (command, server, save) => ++count === 1 ? pending.promise : save(command) })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.pause(); const changes = h.changes.length
  pending.reject(new sut.ApiError('修改未通过校验，未保存', { statusCode: 422, issues: [issue()] }))
  await saving
  assert.equal(h.changes.length, changes)
  await h.session.resume()
  assert.equal(h.session.state.uncertain, false); assert.equal(h.session.state.conflict, false)
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
  assert.equal(h.session.state.issues[0].node_id, 'n1'); assert.match(h.session.state.error, /未保存/)
  h.edit(draft => { draft.days[0].nodes[0].description = '已修正' }); await h.session.save()
  assert.equal(h.puts.length, 2); assert.equal(h.session.state.manualRevision, 1)
})

test('returning before a late 422 restores editable draft and issues when the old mutation settles', async () => {
  const pending = deferred(), h = harness({ put: () => pending.promise })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.pause(); const returning = h.session.resume()
  assert.equal(h.session.state.busy, true)
  pending.reject(new sut.ApiError('请修改该节点', { statusCode: 422, issues: [issue()] }))
  await Promise.all([saving, returning])
  assert.equal(h.session.state.busy, false); assert.equal(h.session.state.uncertain, false)
  assert.equal(h.session.state.dirty, true); assert.equal(h.session.state.issues[0].node_id, 'n1')
  h.edit(draft => { draft.days[0].nodes[0].description = '可继续修正' })
  assert.equal(h.session.state.draft.days[0].nodes[0].description, '可继续修正')
})

test('late definite conflicts retain the conflict lock while late permission errors clear the editor', async () => {
  for (const statusCode of [409, 403, 404]) {
    const pending = deferred(), h = harness({ put: () => pending.promise })
    await h.session.resume(); h.edit(); const saving = h.session.save()
    while (!h.puts.length) await Promise.resolve()
    h.session.pause(); pending.reject(new sut.ApiError('明确拒绝', { statusCode })); await saving; await h.session.resume()
    assert.equal(h.session.state.uncertain, false); assert.equal(h.puts.length, 1)
    if (statusCode === 409) {
      assert.equal(h.session.state.conflict, true); assert.equal(h.session.state.dirty, true)
      assert.equal(h.session.state.draft.days[0].nodes[0].description, '更新休息安排')
      await h.session.save(); assert.equal(h.puts.length, 1)
    } else {
      assert.equal(h.session.state.draft, null); assert.equal(h.session.state.base, null); assert.equal(h.session.state.loaded, false)
    }
  }
})

test('a late rejection of a disposed editor never updates another scope or resurrects its view', async () => {
  const pending = deferred(), h = harness({ put: () => pending.promise })
  await h.session.resume(); h.edit(); const saving = h.session.save()
  while (!h.puts.length) await Promise.resolve()
  h.session.dispose(); const changes = h.changes.length
  pending.reject(new sut.ApiError('旧页面校验拒绝', { statusCode: 422, issues: [issue()] }))
  await saving; await h.session.resume()
  assert.equal(h.changes.length, changes); assert.equal(h.puts.length, 1)
})
