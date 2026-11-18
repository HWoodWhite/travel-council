import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'

const sut = await loadApi()
const confirmation = (overrides = {}) => ({ plan_id: 'p3', user_id: 'owner', direct_lock: false, unanimous: true, confirmed_at: '2026-11-16T06:00:00Z', ...overrides })
const overview = (overrides = {}) => ({ versions: [1, 2, 3].map(version => ({ version, plan_id: `p${version}` })), manual_revision: 0, confirmation: null, confirmation_applies_to_original: false, ...overrides })

test('a valid empty version list has no current or selected plan and never invents V1', () => {
  const value = overview({ versions: [] })
  assert.equal(sut.validateVersionOverview(value), true)
  assert.equal(sut.getSelectedVersionEntry(value, null), null)
  assert.equal(sut.getSelectedVersionEntry(value, 1), null)
})

test('following current differs from pinning a selected historical version when a new version is published', () => {
  const before = overview({ versions: [{ version: 1, plan_id: 'p1' }, { version: 2, plan_id: 'p2' }] })
  const after = overview()
  assert.equal(sut.getSelectedVersionEntry(before, null).plan_id, 'p2')
  assert.equal(sut.getSelectedVersionEntry(after, null).plan_id, 'p3')
  assert.equal(sut.getSelectedVersionEntry(before, 1).plan_id, 'p1')
  assert.equal(sut.getSelectedVersionEntry(after, 1).plan_id, 'p1')
})

test('missing versions and V4 are not silently replaced with a writable current plan', () => {
  const value = overview()
  assert.equal(sut.getSelectedVersionEntry(value, 4), null)
  assert.equal(sut.getSelectedVersionEntry(value, 0), null)
  assert.equal(sut.getSelectedVersionEntry(value, NaN), null)
})

test('version selection leaves the supplied list and confirmation metadata unchanged', () => {
  const value = overview({ confirmation: confirmation() }), original = structuredClone(value)
  sut.getSelectedVersionEntry(value, null); sut.getSelectedVersionEntry(value, 1); sut.getConfirmationSummary(value, 'p3')
  assert.deepEqual(value, original)
})

test('duplicate, missing, out-of-order or non-numeric versions cannot enable current-plan actions', () => {
  for (const versions of [
    [{ version: 2, plan_id: 'p2' }],
    [{ version: 1, plan_id: 'p1' }, { version: 3, plan_id: 'p3' }],
    [{ version: 2, plan_id: 'p2' }, { version: 1, plan_id: 'p1' }],
    [{ version: 1, plan_id: 'p1' }, { version: 2, plan_id: 'p1' }],
    [{ version: '1', plan_id: 'p1' }],
    [1, 2, 3, 4].map(version => ({ version, plan_id: `p${version}` })),
  ]) assert.equal(sut.validateVersionOverview(overview({ versions })), false)
})

test('manual revision metadata must be a nonnegative integer', () => {
  for (const manual_revision of [-1, 0.5, '0', null, NaN]) assert.equal(sut.validateVersionOverview(overview({ manual_revision })), false)
  assert.equal(sut.validateVersionOverview(overview({ manual_revision: 2, confirmation_applies_to_original: true })), true)
})

test('a confirmation can only belong to the current published plan', () => {
  assert.equal(sut.validateVersionOverview(overview({ confirmation: confirmation() })), true)
  assert.equal(sut.validateVersionOverview(overview({ confirmation: confirmation({ plan_id: 'p1' }) })), false)
  assert.equal(sut.validateVersionOverview(overview({ versions: [], confirmation: confirmation() })), false)
})

test('normal unanimous confirmation, non-unanimous direct lock and unanimous direct lock retain distinct facts', () => {
  for (const entry of [confirmation(), confirmation({ direct_lock: true, unanimous: false }), confirmation({ direct_lock: true, unanimous: true })]) {
    const value = overview({ confirmation: entry })
    assert.equal(sut.validateVersionOverview(value), true)
    assert.deepEqual(sut.getConfirmationSummary(value, 'p3').confirmation, entry)
  }
  assert.equal(sut.validateVersionOverview(overview({ confirmation: confirmation({ direct_lock: false, unanimous: false }) })), false)
})

test('malformed confirmation timestamps and flags cannot be presented as confirmed', () => {
  for (const change of [{ confirmed_at: '' }, { confirmed_at: 'not-a-date' }, { direct_lock: 'true' }, { unanimous: null }, { user_id: '' }]) {
    assert.equal(sut.validateVersionOverview(overview({ confirmation: confirmation(change) })), false)
  }
})

test('the current confirmation never appears as an endorsement of a historical version', () => {
  const value = overview({ confirmation: confirmation() })
  assert.equal(sut.getConfirmationSummary(value, 'p1'), null)
  assert.equal(sut.getConfirmationSummary(value, 'unknown'), null)
  assert.equal(sut.getConfirmationSummary(overview(), 'p3'), null)
})

test('manual changes preserve the original confirmation without claiming acceptance of the edited itinerary', () => {
  const value = overview({ confirmation: confirmation(), manual_revision: 1, confirmation_applies_to_original: true })
  const summary = sut.getConfirmationSummary(value, 'p3')
  assert.equal(summary.appliesToOriginal, true)
  assert.equal(summary.manualRevision, 1)
  assert.equal(sut.getConfirmationSummary(overview({ confirmation: confirmation() }), 'p3').appliesToOriginal, false)
})

test('saved node feedback describes the original AI schedule after editing and removing nodes', () => {
  const originals = [
    { node_id: 'm1', day: 1, date: '2099-01-01', start_time: '11:45', end_time: '12:30', title: '老店午餐' },
    { node_id: 'n2', day: 2, date: null, start_time: '15:00', end_time: '16:00', title: '博物馆' },
  ]
  const edited = [{ id: 'm1', label: 'Day 2 · 18:00 新店晚餐' }]
  assert.equal(sut.savedFeedbackNodeLabel('m1', 0, null, edited), edited[0].label)
  assert.equal(sut.savedFeedbackNodeLabel('m1', 1, originals, edited), 'AI 原版 · 2099-01-01 · 11:45–12:30 · 老店午餐')
  assert.equal(sut.savedFeedbackNodeLabel('n2', 2, originals, edited), 'AI 原版 · 第 2 天 · 15:00–16:00 · 博物馆')
  assert.equal(sut.savedFeedbackNodeLabel('m1', 2, null, edited), 'AI 原版关联安排的详情无法读取')
})
