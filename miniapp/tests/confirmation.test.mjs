import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const clone = value => value === undefined ? undefined : JSON.parse(JSON.stringify(value))
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
const record = (directLock = false, extra = {}) => ({ plan_id: 'p1', user_id: 'u1', direct_lock: directLock,
  unanimous: !directLock, confirmed_at: '2099-01-01T00:00:00Z', ...extra })
const feedback = (userId = 'u1', extra = {}) => ({ plan_id: 'p1', version: 1, user_id: userId,
  decision: 'accept', content: null, node_id: null, updated_at: '2099-01-01T00:00:00Z', ...extra })

function harness(options = {}) {
  const scope = { tripId: 't1', userId: 'u1', planId: 'p1', version: 1, manualRevision: 0, ...options.scope }
  const calls = [], posts = [], changes = []
  const server = {
    trip: { id: 't1', organizer_id: 'u1', current_version: scope.version, status: 'reviewing', members: [{ id: 'u1' }, { id: 'u2' }] },
    current: { trip_id: 't1', version: scope.version, manual_revision: scope.manualRevision, plan: { id: scope.planId, trip_id: 't1', version: scope.version } },
    versions: { versions: Array.from({ length: scope.version }, (_, i) => ({ version: i + 1, plan_id: i + 1 === scope.version ? scope.planId : `p${i + 1}` })),
      manual_revision: scope.manualRevision, confirmation: null, confirmation_applies_to_original: scope.manualRevision > 0 },
    mine: feedback('u1', { plan_id: scope.planId, version: scope.version }),
    overview: { version: scope.version, feedback: [feedback('u1', { plan_id: scope.planId, version: scope.version }), feedback('u2', { plan_id: scope.planId, version: scope.version })], pending_member_ids: [] },
    preview: { plan_id: scope.planId, manual_revision: scope.manualRevision, warnings: [],
      requires_warning_acknowledgement: false, warnings_token: 'preview-0', cost_status: 'not_assessed',
      budget_status: 'not_assessed', cost_warnings: [] },
  }
  function save(command) {
    const saved = record(command.direct_lock, { plan_id: scope.planId, manual_revision: scope.manualRevision,
      acknowledged_warnings: command.acknowledged_warnings === true,
      warnings_token: command.warnings_token || null, warnings: clone(server.preview.warnings) })
    server.trip.status = 'confirmed'; server.versions.confirmation = saved
    return clone(saved)
  }
  const session = sut.createConfirmationSession(scope, {
    onChange: state => changes.push(clone(state)),
    api: {
      async getTrip(id) { calls.push({ type: 'trip', id }); return clone(options.getTrip ? await options.getTrip(server) : server.trip) },
      async getCurrent(id) { calls.push({ type: 'current', id }); return clone(options.getCurrent ? await options.getCurrent(server) : server.current) },
      async listVersions(id) { calls.push({ type: 'versions', id }); return clone(options.listVersions ? await options.listVersions(server) : server.versions) },
      async getMine(id, version) { calls.push({ type: 'mine', id, version }); return clone(options.getMine ? await options.getMine(server) : server.mine) },
      async getOverview(id, version) { calls.push({ type: 'overview', id, version }); return clone(options.getOverview ? await options.getOverview(server) : server.overview) },
      async getConfirmationPreview(id) { calls.push({ type: 'preview', id }); return clone(options.getPreview ? await options.getPreview(server) : server.preview) },
      async confirm(id, command) { calls.push({ type: 'POST', id }); posts.push(clone(command)); return clone(options.post ? await options.post(command, server, save) : save(command)) },
    },
  })
  return { session, server, calls, posts, changes, save }
}

test('normal confirmation verifies current plan and own feedback before reading unanimous member opinions', async () => {
  const h = harness(); h.session.resume()
  const saved = await h.session.confirm(false)
  assert.equal(saved.unanimous, true)
  assert.deepEqual(h.posts, [{ plan_id: 'p1', expected_manual_revision: 0, direct_lock: false }])
  assert.deepEqual(h.calls.map(call => call.type), ['trip', 'current', 'versions', 'mine', 'overview', 'preview', 'POST'])
  assert.equal(h.session.state.result.direct_lock, false)
  assert.equal(h.session.state.busy, false)
})

test('direct locking requires an explicit acknowledgement before even starting preflight', async () => {
  const h = harness(); h.session.resume()
  assert.equal(await h.session.confirm(true), null)
  assert.equal(await h.session.confirm(true, false), null)
  assert.equal(h.calls.length, 0)
  assert.match(h.session.state.error, /明确确认/)
})

test('an acknowledged direct lock does not require own feedback or read the private overview', async () => {
  const h = harness(); h.server.mine = null; h.session.resume()
  const saved = await h.session.confirm(true, true)
  assert.deepEqual(h.posts, [{ plan_id: 'p1', expected_manual_revision: 0, direct_lock: true, acknowledged: true }])
  assert.equal(saved.direct_lock, true); assert.equal(saved.unanimous, false)
  assert.equal(h.calls.some(call => ['mine', 'overview'].includes(call.type)), false)
})

test('a direct lock preserves the actual unanimous flag instead of inventing disagreement', async () => {
  const h = harness({ post: (command, server) => { const saved = record(true, { unanimous: true }); server.trip.status = 'confirmed'; server.versions.confirmation = saved; return saved } })
  h.session.resume(); const saved = await h.session.confirm(true, true)
  assert.equal(saved.direct_lock, true); assert.equal(saved.unanimous, true)
})

test('missing, foreign-user, old-plan and old-version own feedback never opens the overview', async () => {
  for (const mine of [null, feedback('u2'), feedback('u1', { plan_id: 'old' }), feedback('u1', { version: 2 })]) {
    const h = harness(); h.server.mine = mine; h.session.resume()
    assert.equal(await h.session.confirm(false), null)
    assert.equal(h.calls.some(call => call.type === 'overview'), false)
    assert.equal(h.posts.length, 0)
  }
})

test('an organizer who requested changes cannot claim unanimous acceptance', async () => {
  const h = harness(); h.server.mine.decision = 'needs_changes'; h.server.mine.content = '修改'; h.session.resume()
  await h.session.confirm(false)
  assert.equal(h.posts.length, 0); assert.match(h.session.state.error, /全员接受/)
})

test('ordinary confirmation rejects missing, dissenting, duplicate, foreign and mismatched feedback', async () => {
  for (const overview of [
    { version: 1, feedback: [feedback()], pending_member_ids: ['u2'] },
    { version: 1, feedback: [feedback(), feedback('u2', { decision: 'needs_changes' })], pending_member_ids: [] },
    { version: 1, feedback: [feedback(), feedback()], pending_member_ids: [] },
    { version: 1, feedback: [feedback(), feedback('outside')], pending_member_ids: [] },
    { version: 1, feedback: [feedback(), feedback('u2', { plan_id: 'old' })], pending_member_ids: [] },
    { version: 2, feedback: [feedback(), feedback('u2')], pending_member_ids: [] },
    { version: 1, feedback: [feedback(), feedback('u2', { version: 2 })], pending_member_ids: [] },
  ]) {
    const h = harness(); h.server.overview = overview; h.session.resume(); await h.session.confirm(false)
    assert.equal(h.posts.length, 0)
  }
})

test('members, removed organizers and wrong-trip responses cannot confirm or lock a plan', async () => {
  for (const change of [trip => { trip.organizer_id = 'u2' }, trip => { trip.members = [{ id: 'u2' }] }, trip => { trip.id = 'other' }]) {
    const h = harness(); change(h.server.trip); h.session.resume()
    await h.session.confirm(true, true)
    assert.equal(h.posts.length, 0); assert.equal(h.calls.some(call => call.type === 'overview'), false)
  }
})

test('generation, revision and dissolved stages cannot be confirmed', async () => {
  for (const status of ['collecting', 'planning', 'revising', 'dissolved']) {
    const h = harness(); h.server.trip.status = status; h.session.resume()
    await h.session.confirm(true, true); assert.equal(h.posts.length, 0)
  }
})

test('an organizer can stop revision discussion by explicitly locking the already published plan', async () => {
  const h = harness(); h.server.trip.status = 'awaiting_decision'; h.session.resume()
  const saved = await h.session.confirm(true, true)
  assert.equal(saved.direct_lock, true)
  assert.equal(h.posts.length, 1)
})

test('old plan identities and manual revision conflicts stop before POST', async () => {
  for (const change of [
    server => { server.current.plan.id = 'new' },
    server => { server.current.manual_revision += 1 },
    server => { server.versions.manual_revision += 1 },
    server => { server.trip.current_version = 2 },
    server => { server.versions.versions.push({ version: 2, plan_id: 'p2' }) },
    server => { server.versions.versions[0].plan_id = 'new' },
  ]) {
    const h = harness(); change(h.server); h.session.resume(); await h.session.confirm(false)
    assert.equal(h.posts.length, 0); assert.match(h.session.state.error, /版本|修订/)
  }
})

test('the expected manual revision comes from the exact displayed scope', async () => {
  const h = harness({ scope: { planId: 'p3', version: 3, manualRevision: 2 } })
  h.server.trip.status = 'manual_resolution'; h.session.resume(); await h.session.confirm(true, true)
  assert.deepEqual(h.posts[0], { plan_id: 'p3', expected_manual_revision: 2, direct_lock: true, acknowledged: true })
})

test('matching existing confirmation is recovered read-only and never reposted', async () => {
  const h = harness(); h.server.trip.status = 'confirmed'; h.server.versions.confirmation = record(); h.server.mine = null; h.session.resume()
  const saved = await h.session.confirm(false)
  assert.equal(saved.plan_id, 'p1'); assert.equal(h.posts.length, 0)
  assert.equal(h.calls.some(call => call.type === 'overview'), false)
})

test('an existing confirmation in another mode cannot be silently changed', async () => {
  const h = harness(); h.server.trip.status = 'confirmed'; h.server.versions.confirmation = record(true); h.session.resume()
  assert.equal(await h.session.confirm(false), null)
  assert.equal(h.posts.length, 0); assert.match(h.session.state.error, /其他方式/)
})

test('double clicks share one operation and cannot change confirmation mode in flight', async () => {
  const waiting = deferred(), h = harness({ post: () => waiting.promise }); h.session.resume()
  const first = h.session.confirm(false), second = h.session.confirm(false)
  while (!h.posts.length) await Promise.resolve()
  assert.equal(await h.session.confirm(true, true), null)
  waiting.resolve(record()); assert.deepEqual(await first, await second)
  assert.equal(h.posts.length, 1)
})

test('a failed preflight reports its error without posting or pretending to reconcile a save', async () => {
  const h = harness({ getCurrent: () => { throw new sut.ApiError('读取失败', { statusCode: 500 }) } }); h.session.resume()
  await h.session.confirm(false)
  assert.equal(h.posts.length, 0); assert.equal(h.calls.filter(call => call.type === 'current').length, 1)
  assert.equal(h.session.state.error, '读取失败')
})

test('a definite POST conflict is not retried and preserves the backend explanation', async () => {
  const h = harness({ post: () => { throw new sut.ApiError('版本已变化', { statusCode: 409, code: 'stale_version' }) } }); h.session.resume()
  await h.session.confirm(false)
  assert.equal(h.posts.length, 1); assert.equal(h.calls.filter(call => call.type === 'versions').length, 1)
  assert.equal(h.session.state.error, '版本已变化'); assert.equal(h.session.state.result, null)
})

test('a lost successful POST response is reconciled read-only against the saved confirmation', async () => {
  for (const statusCode of [undefined, 408, 500]) {
    const h = harness({ post: (command, _server, save) => { save(command); throw new sut.ApiError('lost', { statusCode }) } }); h.session.resume()
    const result = await h.session.confirm(false)
    assert.equal(result.plan_id, 'p1'); assert.equal(result.unanimous, true)
    assert.equal(h.posts.length, 1); assert.equal(h.calls.filter(call => call.type === 'versions').length, 2)
    assert.equal(h.session.state.error, '')
    h.session.resume(); assert.equal(h.posts.length, 1)
  }
})

test('an unresolved unknown result remains visible without automatic POST on resume', async () => {
  const h = harness({ post: () => { throw new sut.ApiError('断网') } }); h.session.resume()
  assert.equal(await h.session.confirm(true, true), null)
  assert.match(h.session.state.error, /核对最新确认记录/)
  h.session.pause(); h.session.resume()
  assert.match(h.session.state.error, /核对最新确认记录/)
  assert.equal(h.posts.length, 1)
})

test('a later explicit check finds a delayed saved confirmation without sending another POST', async () => {
  const h = harness({ post: () => { throw new sut.ApiError('断网') } }); h.session.resume()
  await h.session.confirm(true, true)
  h.server.trip.status = 'confirmed'; h.server.versions.confirmation = record(true)
  const result = await h.session.confirm(true, true)
  assert.equal(result.direct_lock, true); assert.equal(h.posts.length, 1)
})

test('read-back in a different mode or for a different actor is never reported as this operation', async () => {
  for (const saved of [record(true), record(false, { user_id: 'other' }), record(false, { plan_id: 'old' })]) {
    const h = harness({ post: (_command, server) => { server.trip.status = 'confirmed'; server.versions.confirmation = saved; throw new sut.ApiError('lost') } }); h.session.resume()
    assert.equal(await h.session.confirm(false), null)
    assert.equal(h.posts.length, 1); assert.equal(h.session.state.result, null)
  }
})

test('a manual edit during unknown-result recovery is not treated as acceptance of unseen content', async () => {
  const h = harness({ post: (command, server, save) => { save(command); server.current.manual_revision = 1; server.versions.manual_revision = 1; throw new sut.ApiError('lost') } }); h.session.resume()
  assert.equal(await h.session.confirm(false), null)
  assert.equal(h.session.state.result, null); assert.match(h.session.state.error, /人工修订/)
  assert.equal(h.posts.length, 1)
})

test('malformed submit receipts do not create a confirmed result or trigger another POST', async () => {
  for (const saved of [record(false, { unanimous: false }), record(false, { plan_id: 'other' }), record(false, { confirmed_at: '' })]) {
    const h = harness({ post: () => saved }); h.session.resume()
    assert.equal(await h.session.confirm(false), null)
    assert.equal(h.session.state.result, null); assert.equal(h.posts.length, 1)
  }
})

test('authentication and permission failures on POST erase results without private recovery reads', async () => {
  for (const statusCode of [401, 403]) {
    const h = harness({ post: () => { throw new sut.ApiError('无权限', { statusCode }) } }); h.session.resume()
    await h.session.confirm(true, true)
    assert.equal(h.posts.length, 1); assert.equal(h.session.state.result, null)
    assert.equal(h.calls.filter(call => call.type === 'versions').length, 1)
    assert.equal(h.calls.some(call => call.type === 'overview'), false)
  }
})

test('access lost during unknown-result recovery cannot expose a confirmed result', async () => {
  let reads = 0
  const h = harness({ getTrip: server => { if (++reads > 1) throw new sut.ApiError('已不是成员', { statusCode: 403 }); return server.trip }, post: () => { throw new sut.ApiError('断网') } }); h.session.resume()
  assert.equal(await h.session.confirm(true, true), null)
  assert.equal(h.session.state.result, null); assert.equal(h.session.state.error, '已不是成员')
})

test('hiding and returning during preflight cannot revive the stale confirmation click', async () => {
  const waiting = deferred(), h = harness({ getTrip: () => waiting.promise }); h.session.resume()
  const confirming = h.session.confirm(true, true)
  h.session.pause(); h.session.resume()
  waiting.resolve(h.server.trip); await confirming
  assert.equal(h.posts.length, 0); assert.equal(h.session.state.result, null)
  assert.equal(h.session.state.busy, false)
})

test('hiding after POST ignores the late receipt and returning recovers from public confirmation metadata', async () => {
  const waiting = deferred(), h = harness({ post: () => waiting.promise }); h.session.resume()
  const confirming = h.session.confirm(true, true)
  while (!h.posts.length) await Promise.resolve()
  h.session.pause(); const changes = h.changes.length
  const saved = h.save(h.posts[0]); waiting.resolve(saved); await confirming
  assert.equal(h.changes.length, changes); assert.equal(h.session.state.result, null)
  h.session.resume(); const recovered = await h.session.confirm(true, true)
  assert.equal(recovered.direct_lock, true); assert.equal(h.posts.length, 1)
})

test('disposing a scope prevents late preflight and does not publish stale UI changes', async () => {
  const waiting = deferred(), h = harness({ getCurrent: () => waiting.promise }); h.session.resume()
  const confirming = h.session.confirm(false); h.session.dispose(); const changes = h.changes.length
  waiting.resolve(h.server.current); await confirming
  assert.equal(h.posts.length, 0); assert.equal(h.changes.length, changes)
  h.session.resume(); assert.equal(await h.session.confirm(false), null)
})

test('demo, empty identity and invalid displayed versions never start confirmation requests', async () => {
  for (const scope of [{ tripId: 'demo-trip' }, { userId: '' }, { planId: '' }, { version: 0 }, { version: 4 }, { manualRevision: -1 }]) {
    const h = harness({ scope }); h.session.resume(); await h.session.confirm(true, true)
    assert.equal(h.calls.length, 0)
  }
})

function withWarnings(h) {
  h.server.preview = { ...h.server.preview, warnings: ['票价尚未核实', '交通耗时尚未验证'],
    requires_warning_acknowledgement: true, warnings_token: 'warnings-current',
    cost_status: 'unverified', budget_status: 'undetermined', cost_warnings: ['票价尚未核实'] }
  return h
}

test('warning preview is shown in full and only the explicitly accepted current token is posted', async () => {
  const h = withWarnings(harness()); h.session.resume(); const displayed = []
  const saved = await h.session.confirm(false, false, async preview => {
    displayed.push(clone(preview))
    assert.equal(h.posts.length, 0, 'acceptance precedes the command')
    return true
  })
  assert.deepEqual(displayed, [h.server.preview])
  assert.deepEqual(h.posts, [{ plan_id: 'p1', expected_manual_revision: 0, direct_lock: false,
    acknowledged_warnings: true, warnings_token: 'warnings-current' }])
  assert.equal(saved.acknowledged_warnings, true)
  assert.deepEqual(saved.warnings, h.server.preview.warnings)
  assert.equal(h.calls.filter(call => call.type === 'preview').length, 2)
})

test('warning cancellation and missing review UI never send a confirmation', async () => {
  const h = withWarnings(harness()); h.session.resume()
  assert.equal(await h.session.confirm(false), null)
  assert.match(h.session.state.error, /明确接受/)
  assert.equal(h.posts.length, 0)
  assert.equal(await h.session.confirm(false, false, async () => false), null)
  assert.equal(h.session.state.error, '')
  assert.equal(h.session.state.busy, false)
  assert.equal(h.posts.length, 0)
})

test('direct locking needs separate mode acknowledgement and warning acceptance', async () => {
  const h = withWarnings(harness()); h.server.mine = null; h.session.resume()
  assert.equal(await h.session.confirm(true, true, async () => false), null)
  assert.equal(h.posts.length, 0)
  const saved = await h.session.confirm(true, true, async () => true)
  assert.equal(saved.direct_lock, true)
  assert.equal(saved.acknowledged_warnings, true)
  assert.deepEqual(h.posts[0], { plan_id: 'p1', expected_manual_revision: 0, direct_lock: true,
    acknowledged: true, acknowledged_warnings: true, warnings_token: 'warnings-current' })
  assert.equal(h.calls.some(call => call.type === 'overview'), false)
})

test('new reminders or a changed preview token require a fresh explicit review instead of automatic acceptance', async () => {
  for (const change of [preview => { preview.warnings_token = 'new-token' },
    preview => { preview.warnings.push('新出现的营业提醒') }]) {
    const h = withWarnings(harness()); h.session.resume(); let reviews = 0
    const result = await h.session.confirm(false, false, async () => { reviews++; change(h.server.preview); return true })
    assert.equal(result, null); assert.equal(reviews, 1); assert.equal(h.posts.length, 0)
    assert.match(h.session.state.error, /提示|提醒已更新/)
  }
})

test('wrong-plan, wrong-revision and malformed previews never reach human approval or POST', async () => {
  for (const change of [preview => { preview.plan_id = 'foreign' }, preview => { preview.manual_revision = 1 },
    preview => { preview.warnings_token = '' }, preview => { preview.requires_warning_acknowledgement = false },
    preview => { preview.warnings = [null] }]) {
    const h = withWarnings(harness()); change(h.server.preview); h.session.resume(); let reviews = 0
    assert.equal(await h.session.confirm(false, false, async () => { reviews++; return true }), null)
    assert.equal(reviews, 0); assert.equal(h.posts.length, 0)
  }
})

test('a manual revision or permission change during warning review stops the stale action', async () => {
  for (const change of [server => { server.current.manual_revision++; server.versions.manual_revision++ },
    server => { server.trip.organizer_id = 'u2' }, server => { server.trip.status = 'dissolved' }]) {
    const h = withWarnings(harness()); h.session.resume()
    assert.equal(await h.session.confirm(false, false, async () => { change(h.server); return true }), null)
    assert.equal(h.posts.length, 0)
  }
})

test('normal confirmation rechecks unanimous feedback after the human warning review', async () => {
  const h = withWarnings(harness()); h.session.resume()
  assert.equal(await h.session.confirm(false, false, async () => {
    h.server.overview.feedback[1].decision = 'needs_changes'
    return true
  }), null)
  assert.equal(h.posts.length, 0)
  assert.match(h.session.state.error, /全员接受/)
})

test('a server-side expiry race preserves the explanation and does not retry or accept fresh warnings itself', async () => {
  const h = withWarnings(harness({ post: () => { throw new sut.ApiError('请重新核对最新提示', {
    statusCode: 409, code: 'warning_acknowledgement_required' }) } })); h.session.resume(); let reviews = 0
  assert.equal(await h.session.confirm(false, false, async () => { reviews++; return true }), null)
  assert.equal(h.posts.length, 1); assert.equal(reviews, 1)
  assert.equal(h.session.state.error, '请重新核对最新提示')
  h.session.resume(); assert.equal(h.posts.length, 1)
})

test('a lost successful response is recovered with the exact accepted warning snapshot and never replayed', async () => {
  const h = withWarnings(harness({ post: (command, _server, save) => { save(command); throw new sut.ApiError('断网') } }))
  h.session.resume()
  const saved = await h.session.confirm(false, false, async () => true)
  assert.equal(saved.warnings_token, 'warnings-current')
  assert.equal(saved.acknowledged_warnings, true)
  assert.equal(h.posts.length, 1); assert.equal(h.session.state.error, '')
})

test('an unacknowledged or different warning receipt cannot be reported as successful confirmation', async () => {
  for (const patch of [{ acknowledged_warnings: false }, { warnings_token: 'old-token' }, { warnings: [] }, { manual_revision: 1 }]) {
    const h = withWarnings(harness({ post: (command, server, save) => {
      const saved = { ...save(command), ...patch }; server.versions.confirmation = saved; return saved
    } })); h.session.resume()
    assert.equal(await h.session.confirm(false, false, async () => true), null)
    assert.equal(h.session.state.result, null); assert.equal(h.posts.length, 1)
  }
})

test('hiding or disposing during warning review cannot publish a stale confirmation', async () => {
  for (const hide of [session => { session.pause(); session.resume() }, session => session.dispose()]) {
    const h = withWarnings(harness()); h.session.resume(); const answer = deferred(); let reviewing = false
    const confirming = h.session.confirm(false, false, () => { reviewing = true; return answer.promise })
    while (!reviewing) await Promise.resolve()
    hide(h.session); answer.resolve(true); await confirming
    assert.equal(h.posts.length, 0); assert.equal(h.session.state.result, null)
  }
})
