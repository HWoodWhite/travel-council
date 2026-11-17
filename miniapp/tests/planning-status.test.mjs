import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const now = new Date('2099-01-02T12:00:00').getTime()

test('room continuation binds confirmed decisions to the next version and requires a revision discussion after V1', () => {
  assert.equal(sut.canContinueDecisionGeneration([{ status: 'confirmed' }], 0), true)
  assert.equal(sut.canContinueDecisionGeneration([{ status: 'confirmed', target_version: 2, kind: 'revision' }], 1), true)
  assert.equal(sut.canContinueDecisionGeneration([{ status: 'confirmed', target_version: 3, kind: 'revision' }], 2), true)
  for (const [decisions, base] of [[[], 0], [[{ status: 'interpreted', target_version: 2, kind: 'revision' }], 1],
    [[{ status: 'confirmed', target_version: 1, kind: 'general' }], 1],
    [[{ status: 'confirmed', target_version: 2, kind: 'general' }], 1],
    [[{ status: 'confirmed', target_version: 4, kind: 'revision' }], 3]]) {
    assert.equal(sut.canContinueDecisionGeneration(decisions, base), false)
  }
})

function trip(overrides = {}) {
  return {
    id: 'trip-1',
    title: '小队旅行',
    start_date: '2099-01-03',
    start_time: '09:00',
    end_date: '2099-01-04',
    end_time: '18:00',
    days: 2,
    status: 'collecting',
    current_version: 1,
    organizer_id: 'owner',
    invite_code: 'ABC123',
    cities: [{ city: '广州', day_start: null, day_end: null, theme: '' }],
    members: [
      { id: 'owner', nickname: '发起人', role: 'organizer', submitted: true, avatar: '' },
      { id: 'member', nickname: '成员', role: 'member', submitted: true, avatar: '' },
    ],
    ...overrides,
  }
}

function taskFor(status, userId, suffix, overrides = {}, feedbackByTrip) {
  const result = sut.buildPlanningTasks([trip({ status, ...overrides })], userId, now, feedbackByTrip)
  const task = result.find((item) => item.id.endsWith(`-${suffix}`))
  assert.ok(task, `${status} should expose ${suffix} for ${userId}`)
  return task
}

function feedback(userId = 'member', version = 1, overrides = {}) {
  return { plan_id: `trip-1-v${version}`, user_id: userId, version, decision: 'accept', content: null,
    node_id: null, updated_at: '2099-01-02T11:00:00Z', ...overrides }
}

test('only the collection stages allow an unsubmitted member to open the requirement form', () => {
  const members = trip().members.map((member) => ({ ...member, submitted: member.id !== 'member' }))
  for (const status of ['collecting', 'ready_to_plan']) {
    const task = taskFor(status, 'member', 'need', { members })
    assert.equal(task.kind, 'pending')
    assert.match(task.route, /^\/pages\/preference\/preference\?tripId=/)
    assert.equal(sut.canCollectPreferences(status), true)
  }
  for (const status of ['planning', 'awaiting_decision', 'reviewing', 'revising', 'manual_resolution', 'confirmed']) {
    const tasks = sut.buildPlanningTasks([trip({ status, members })], 'member', now)
    assert.equal(sut.canCollectPreferences(status), false)
    assert.equal(tasks.some((task) => task.route.includes('/pages/preference/')), false)
    assert.equal(tasks.find((task) => task.id.endsWith('-need-frozen'))?.kind, 'waiting')
  }
  assert.equal(sut.canCollectPreferences('dissolved'), false)
})

test('collecting tasks wait only for actual missing preferences and stop after planning begins', () => {
  const members = trip().members.map((member) => ({ ...member, submitted: member.id === 'owner' }))
  const waiting = taskFor('collecting', 'owner', 'members', { members })
  assert.equal(waiting.kind, 'waiting')
  assert.match(waiting.route, /^\/pages\/room\/room\?tripId=/)
  const afterStart = sut.buildPlanningTasks([trip({ status: 'planning', members })], 'owner', now)
  assert.equal(afterStart.some((task) => task.id.endsWith('-members')), false)
  assert.equal(afterStart.some((task) => task.id.endsWith('-generate')), false)
})

test('a submitted member can edit requirements before V1 and only view them once planning starts', () => {
  for (const userId of ['owner', 'member']) {
    for (const status of ['collecting', 'ready_to_plan']) {
      const task = taskFor(status, userId, 'need-done')
      assert.equal(task.action, '修改需求')
      assert.match(task.description, /V1 开始生成前仍可修改/)
      assert.match(task.route, /^\/pages\/preference\/preference\?tripId=/)
    }
    for (const status of ['planning', 'awaiting_decision', 'reviewing', 'revising', 'manual_resolution', 'confirmed']) {
      const task = taskFor(status, userId, 'need-done')
      assert.equal(task.action, '查看需求')
      assert.match(task.description, /原始需求已锁定/)
    }
  }
})

test('ready_to_plan offers generation to the organizer and a room waiting entry to members', () => {
  const ownerTask = taskFor('ready_to_plan', 'owner', 'generate')
  const memberTask = taskFor('ready_to_plan', 'member', 'generate')
  assert.equal(ownerTask.kind, 'pending')
  assert.equal(memberTask.kind, 'waiting')
  assert.equal(ownerTask.route, '/pages/room/room?tripId=trip-1')
  assert.equal(memberTask.route, ownerTask.route)
})

test('generation and revision wait without accepting feedback on a version being generated', () => {
  for (const status of ['planning', 'revising']) {
    for (const userId of ['owner', 'member']) {
      const task = taskFor(status, userId, 'planning')
      assert.equal(task.kind, 'waiting')
      assert.equal(task.route, '/pages/room/room?tripId=trip-1')
      assert.doesNotMatch(task.action + task.description, /提交反馈/)
    }
  }
})

test('awaiting_decision is actionable for the organizer and waiting for a member, both via the room', () => {
  const ownerTask = taskFor('awaiting_decision', 'owner', 'decision')
  const memberTask = taskFor('awaiting_decision', 'member', 'decision')
  assert.equal(ownerTask.kind, 'pending')
  assert.equal(memberTask.kind, 'waiting')
  assert.equal(ownerTask.route, '/pages/room/room?tripId=trip-1')
  assert.equal(memberTask.route, ownerTask.route)
})

test('unknown feedback status opens the plan without inventing an unsubmitted or completed response', () => {
  for (const userId of ['owner', 'member']) {
    const task = taskFor('reviewing', userId, 'review')
    assert.equal(task.route, '/pages/plan/plan?tripId=trip-1')
    assert.doesNotMatch(task.title + task.action, /已提交|去反馈|提交.*反馈/)
    assert.match(task.description, /核实/)
    assert.match(task.description, /尚未确认/)
  }
})

test('manual_resolution opens current feedback and coordination without promising V4 or editing', () => {
  const ownerTask = taskFor('manual_resolution', 'owner', 'manual', { current_version: 3 })
  const memberTask = taskFor('manual_resolution', 'member', 'manual', { current_version: 3 })
  assert.equal(ownerTask.kind, 'pending')
  assert.equal(memberTask.kind, 'waiting')
  assert.equal(ownerTask.route, '/pages/plan/plan?tripId=trip-1')
  assert.equal(memberTask.route, ownerTask.route)
  assert.doesNotMatch(ownerTask.action + ownerTask.description, /生成.*V4|去编辑|修改行程/)
  assert.match(ownerTask.description, /仍可补充本版反馈/)
})

test('a successful empty read offers current-version feedback to both organizer and member', () => {
  for (const userId of ['owner', 'member']) {
    const task = taskFor('reviewing', userId, 'feedback', { current_version: 2 }, { 'trip-1': null })
    assert.equal(task.kind, 'pending')
    assert.match(task.title, /V2/)
    assert.equal(task.action, '去反馈')
    assert.equal(task.route, '/pages/plan/plan?tripId=trip-1')
    const tasks = sut.buildPlanningTasks([trip({ status: 'reviewing', current_version: 2 })], userId, now, { 'trip-1': null })
    assert.equal(tasks.some((item) => item.id.endsWith('-feedback-overview')), false)
  }
})

test('only the matching member and AI version can mark feedback completed', () => {
  const own = { 'trip-1': feedback('member', 2, { decision: 'needs_changes', content: '希望减少步行' }) }
  const task = taskFor('reviewing', 'member', 'feedback-done', { current_version: 2 }, own)
  assert.equal(task.kind, 'completed')
  assert.match(task.title, /V2.*已提交/)
  const tasks = sut.buildPlanningTasks([trip({ status: 'reviewing', current_version: 2 })], 'member', now, own)
  assert.equal(tasks.some((item) => item.id.endsWith('-feedback')), false)
  assert.equal(tasks.some((item) => item.id.endsWith('-feedback-overview')), false)
})

test('an organizer who submitted can view member feedback without pretending all feedback is ready', () => {
  const own = { 'trip-1': feedback('owner', 1) }
  const task = taskFor('reviewing', 'owner', 'feedback-overview', {}, own)
  assert.equal(task.kind, 'pending')
  assert.match(task.title, /反馈.*修订.*确认/)
  assert.equal(task.route, '/pages/plan/plan?tripId=trip-1')
  assert.match(task.description, /未反馈/)
  assert.doesNotMatch(task.title + task.description, /已收齐|全部已反馈|开始生成|生成 V2/)
})

test('stale-version or another member feedback is treated as unknown rather than completed', () => {
  for (const record of [feedback('member', 1), feedback('owner', 2)]) {
    const tasks = sut.buildPlanningTasks([trip({ status: 'reviewing', current_version: 2 })], 'member', now, { 'trip-1': record })
    assert.equal(tasks.some((item) => item.id.endsWith('-feedback-done')), false)
    assert.equal(tasks.some((item) => item.id.endsWith('-feedback')), false)
    assert.match(tasks.find((item) => item.id.endsWith('-review')).description, /尚未确认/)
  }
})

test('a failed or omitted read keeps the generic entry and never means no feedback exists', () => {
  const unknown = sut.buildPlanningTasks([trip({ status: 'reviewing' })], 'member', now, {})
  const absent = sut.buildPlanningTasks([trip({ status: 'reviewing' })], 'member', now)
  assert.deepEqual(unknown, absent)
  assert.equal(unknown.some((item) => item.id.endsWith('-feedback') || item.id.endsWith('-feedback-done')), false)
  assert.equal(unknown.find((item) => item.id.endsWith('-review')).action, '查看行程')
})

test('V3 manual resolution still accepts missing feedback but never offers V4', () => {
  const missing = taskFor('manual_resolution', 'member', 'feedback', { current_version: 3 }, { 'trip-1': null })
  assert.equal(missing.kind, 'pending')
  assert.match(missing.title, /V3/)
  const ownerTasks = sut.buildPlanningTasks([trip({ status: 'manual_resolution', current_version: 3 })], 'owner', now, { 'trip-1': feedback('owner', 3) })
  const overview = ownerTasks.find((item) => item.id.endsWith('-feedback-overview'))
  assert.match(overview.title, /协商/)
  assert.doesNotMatch(ownerTasks.map((item) => item.title + item.description + item.action).join(' '), /V4|去编辑|全员接受/)
})

test('closed and revising stages never offer a writable feedback task, even with a cached empty result', () => {
  for (const status of ['planning', 'revising', 'confirmed', 'awaiting_decision', 'dissolved']) {
    const tasks = sut.buildPlanningTasks([trip({ status })], 'owner', now, { 'trip-1': null })
    assert.equal(tasks.some((item) => item.id.endsWith('-feedback') || item.id.endsWith('-feedback-overview')), false)
  }
})

test('feedback summaries cannot create tasks for an expired or removed membership', () => {
  const expired = trip({ status: 'reviewing', end_date: '2099-01-01' })
  const removed = trip({ status: 'reviewing', members: trip().members.filter((member) => member.id !== 'owner') })
  assert.deepEqual(sut.buildPlanningTasks([expired, removed], 'owner', now, { 'trip-1': feedback('owner') }), [])
})

test('confirmed is completed and opens the current plan while retaining the verification caveat', () => {
  const task = taskFor('confirmed', 'member', 'confirmed')
  assert.equal(task.kind, 'completed')
  assert.equal(task.route, '/pages/plan/plan?tripId=trip-1')
  assert.match(task.description, /核实/)
  const stage = sut.getPlanStage('confirmed', true)
  assert.equal(stage.tone, 'success')
  assert.match(stage.description, /核实/)
  assert.doesNotMatch(stage.title + stage.description, /全员接受|全部.*已验证/)
})

test('only the organizer gets a direct-lock coordination entry in manual resolution', () => {
  for (const own of [{}, { 'trip-1': null }, { 'trip-1': feedback('owner', 3) }]) {
    const ownerTask = taskFor('manual_resolution', 'owner', 'manual', { current_version: 3 }, own)
    assert.equal(ownerTask.kind, 'pending')
    assert.match(ownerTask.description, /二次确认后直接锁定/)
    assert.equal(ownerTask.route, '/pages/plan/plan?tripId=trip-1')
  }
  const memberTask = taskFor('manual_resolution', 'member', 'manual', { current_version: 3 }, { 'trip-1': feedback('member', 3) })
  assert.equal(memberTask.kind, 'waiting')
  assert.doesNotMatch(memberTask.title + memberTask.description + memberTask.action, /直接锁定|去确认/)
  assert.match(memberTask.description, /等待发起人/)
})

test('confirmation remains a completed viewing task rather than creating another confirmation task', () => {
  for (const userId of ['owner', 'member']) {
    const tasks = sut.buildPlanningTasks([trip({ status: 'confirmed', current_version: 3 })], userId, now,
      { 'trip-1': feedback(userId, 3, { decision: 'needs_changes', content: '旧反馈保留' }) })
    const final = tasks.find((task) => task.id.endsWith('-confirmed'))
    assert.equal(final.kind, 'completed')
    assert.equal(final.action, '查看最终行程')
    assert.equal(final.route, '/pages/plan/plan?tripId=trip-1')
    assert.equal(tasks.some((task) => task.id.endsWith('-manual') || task.id.endsWith('-feedback-overview')), false)
    assert.doesNotMatch(final.description, /已经全员|全部已接受|已接受修改/)
  }
  assert.match(sut.getPlanStage('confirmed', true).description, /原确认.*不代表.*后续人工修改/)
})

function editContext(overrides = {}) {
  const plan = { id: 'trip-1-v3', trip_id: 'trip-1', version: 3 }
  return {
    plan, currentPlan: plan, currentManualRevision: 1, displayedManualRevision: 1,
    versions: { versions: [1, 2, 3].map((version) => ({ version, plan_id: `trip-1-v${version}` })), manual_revision: 1,
      confirmation: { plan_id: plan.id, user_id: 'owner', direct_lock: true, unanimous: false, confirmed_at: '2099-01-02T10:00:00Z' },
      confirmation_applies_to_original: true },
    historical: false, readReady: true, ...overrides,
  }
}

test('only the current organizer with membership can enter confirmed-plan editing', () => {
  const confirmed = trip({ status: 'confirmed', current_version: 3 })
  assert.equal(sut.canEditConfirmedPlan(confirmed, 'owner', editContext(), now), true)
  assert.equal(sut.canEditConfirmedPlan(confirmed, 'member', editContext(), now), false)
  assert.equal(sut.canEditConfirmedPlan(confirmed, 'outsider', editContext(), now), false)
  assert.equal(sut.canEditConfirmedPlan({ ...confirmed, members: confirmed.members.filter((member) => member.id !== 'owner') }, 'owner', editContext(), now), false)
  assert.match(taskFor('confirmed', 'owner', 'confirmed', { current_version: 3 }).description, /发起人可.*手工编辑/)
  assert.doesNotMatch(taskFor('confirmed', 'member', 'confirmed', { current_version: 3 }).description, /可.*编辑|去编辑/)
})

test('unconfirmed, dissolved, expired and public demo plans cannot expose a manual edit entry', () => {
  for (const status of ['collecting', 'ready_to_plan', 'planning', 'awaiting_decision', 'reviewing', 'revising', 'manual_resolution', 'dissolved']) {
    assert.equal(sut.canEditConfirmedPlan(trip({ status, current_version: 3 }), 'owner', editContext(), now), false)
  }
  assert.equal(sut.canEditConfirmedPlan(trip({ status: 'confirmed', current_version: 3, end_date: '2099-01-01' }), 'owner', editContext(), now), false)
  assert.equal(sut.canEditConfirmedPlan(trip({ id: 'demo-trip', status: 'confirmed', current_version: 3 }), 'owner', editContext(), now), false)
})

test('historical selection or a failed read never inherits the current plan edit permission', () => {
  const confirmed = trip({ status: 'confirmed', current_version: 3 })
  for (const change of [{ historical: true }, { readReady: false }, { plan: null }, { currentPlan: null }, { versions: null },
    { plan: { id: 'trip-1-v1', trip_id: 'trip-1', version: 1 } }, { plan: { id: 'trip-1-v3', trip_id: 'another-trip', version: 3 } }]) {
    assert.equal(sut.canEditConfirmedPlan(confirmed, 'owner', editContext(change), now), false)
  }
})

test('manual revision or latest-version drift requires a fresh matching snapshot before editing', () => {
  const confirmed = trip({ status: 'confirmed', current_version: 3 })
  for (const change of [{ currentManualRevision: 2 }, { displayedManualRevision: 0 }, { currentManualRevision: -1 },
    { versions: { ...editContext().versions, manual_revision: 2 } },
    { versions: { ...editContext().versions, confirmation: null } },
    { versions: { ...editContext().versions, versions: [{ version: 1, plan_id: 'other' }] } }]) {
    assert.equal(sut.canEditConfirmedPlan(confirmed, 'owner', editContext(change), now), false)
  }
})

test('expired and dissolved trips produce no tasks, including previously confirmed trips', () => {
  const expired = trip({ status: 'confirmed', end_date: '2099-01-01' })
  const dissolved = trip({ status: 'dissolved' })
  assert.equal(sut.isTripActive(expired, now), false)
  assert.equal(sut.isTripActive(dissolved, now), false)
  assert.deepEqual(sut.buildPlanningTasks([expired, dissolved], 'owner', now), [])
})

test('the end-time boundary is included, and a missing end date falls back to the start date', () => {
  const ending = trip({ start_date: '2099-01-02', days: 1, end_date: null, end_time: '12:00' })
  assert.equal(sut.isTripActive(ending, now), true)
  assert.equal(sut.isTripActive(ending, now + 1), false)
})

test('a legacy multi-day trip without an end date remains active until its declared last day', () => {
  const legacy = trip({ start_date: '2099-01-01', days: 3, end_date: null, end_time: '12:00' })
  const lastDay = new Date('2099-01-03T12:00:00').getTime()
  assert.equal(sut.isTripActive(legacy, new Date('2099-01-02T12:00:00').getTime()), true)
  assert.equal(sut.isTripActive(legacy, lastDay), true)
  assert.equal(sut.isTripActive(legacy, lastDay + 1), false)
})

test('no task is inferred solely from organizer_id when the current user is no longer a member', () => {
  const removed = trip({ members: trip().members.filter((member) => member.id !== 'owner') })
  assert.deepEqual(sut.buildPlanningTasks([removed], 'owner', now), [])
  assert.deepEqual(sut.buildPlanningTasks([trip()], 'outsider', now), [])
})

test('task routes preserve the intended trip identifier through query encoding', () => {
  const id = 'trip /?&中文'
  const task = taskFor('reviewing', 'member', 'review', { id })
  assert.equal(task.tripId, id)
  assert.equal(task.route, `/pages/plan/plan?tripId=${encodeURIComponent(id)}`)
  const waiting = taskFor('planning', 'member', 'planning', { id })
  assert.equal(waiting.route, `/pages/room/room?tripId=${encodeURIComponent(id)}`)
})

test('plan presentation distinguishes an unpublished plan, generation, decisions and an older revision', () => {
  assert.match(sut.getPlanStage('collecting', false).title, /尚未/)
  assert.equal(sut.getPlanStage('planning', false).tone, 'waiting')
  assert.equal(sut.getPlanStage('awaiting_decision', false).tone, 'warning')
  assert.match(sut.getPlanStage('awaiting_decision', false).description, /人工|取舍/)
  assert.match(sut.getPlanStage('revising', true).description, /上一版/)
  assert.doesNotMatch(sut.getPlanStage('revising', false).description, /下方保留上一版/)
  assert.equal(sut.getPlanStage('manual_resolution', true).tone, 'warning')
  assert.equal(sut.getPlanStage('dissolved', true).tone, 'neutral')
  assert.doesNotMatch(sut.getPlanStage('dissolved', true).title, /正在生成/)
})

test('a published or confirmed trip status does not hide a missing plan payload', () => {
  for (const status of ['reviewing', 'confirmed']) {
    const stage = sut.getPlanStage(status, false)
    assert.equal(stage.tone, 'neutral')
    assert.match(stage.title, /未读取/)
    assert.match(stage.description, /重新读取/)
  }
})

test('building display tasks does not mutate trip or member data', () => {
  const source = [trip({ status: 'reviewing' })]
  const snapshot = structuredClone(source)
  const records = { 'trip-1': feedback() }
  const recordSnapshot = structuredClone(records)
  sut.buildPlanningTasks(source, 'member', now, records)
  assert.deepEqual(source, snapshot)
  assert.deepEqual(records, recordSnapshot)
})
