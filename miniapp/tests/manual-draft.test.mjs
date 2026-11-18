import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadApi } from './load-api.mjs'
const sut = await loadApi()

test('warnings distinguish missing evidence, dated uncertainty, failed lookup and real conflicts', () => {
  const warnings = [
    '待核实｜信息缺失｜「甲馆」缺少近期营业原文或已维护日期规则',
    '待核实｜已有资料待确认｜「乙馆」已取得常规营业时段，节假日需确认',
    '「乙馆」营业信息待核实：原文含假日例外',
    '待核实｜查询未完成｜「餐馆」详情查询失败',
    '「甲馆 → 乙馆」没有留够交通时间，需要调整',
    '费用信息不完整，不能判断整趟行程未超预算',
    '供数提示｜用餐参考人均：餐馆约33元',
  ]
  const before = [...warnings]
  const groups = sut.groupPlanWarnings(warnings), items = groups.flatMap(g => g.items)
  assert.equal(groups[0].requiresAction, true)
  assert.equal(items.find(i => i.subject === '甲馆').state, 'missing')
  const dated = items.find(i => i.subject === '乙馆')
  assert.equal(dated.state, 'pending'); assert.equal(dated.details.length, 2)
  assert.equal(items.find(i => i.subject === '餐馆').state, 'lookup')
  assert.equal(groups.find(g => g.id === 'cost').requiresAction, false)
  assert.ok(items.some(i => i.state === 'reference'))
  assert.deepEqual(new Set(items.flatMap(i => i.details)), new Set(warnings))
  assert.deepEqual(warnings, before)
})

test('warning summaries retain all distinct details without changing confirmation evidence', () => {
  const warnings = ['费用信息不完整，不能判断未超预算', '「陈家祠」票价待核实',
    '缺少营业时间', '第1天交通耗时未知', '素食供应待核实', '地点未匹配', '其他说明', '费用信息不完整，不能判断未超预算']
  const before = [...warnings]
  const groups = sut.groupPlanWarnings(warnings)
  assert.equal(groups.length, 6)
  assert.equal(groups.find(g => g.id === 'cost').details.length, 2)
  assert.deepEqual(new Set(groups.flatMap(g => g.details)), new Set(warnings))
  assert.deepEqual(warnings, before)
  assert.deepEqual(sut.groupPlanWarnings(['', '  ']), [])
})

test('incomplete day, meal and destination remain visible with their own source details', () => {
  const warnings = [
    '待核实｜行程完整性：第1天未排入可核对的游览地点。',
    '待核实｜行程完整性：第2天有餐厅待选。本轮查询受限（项目高德额度已用完）。',
    '待核实｜行程完整性：「延吉」缺少可用的游览地点。',
  ]
  const [group] = sut.groupPlanWarnings(warnings)
  assert.equal(group.title, '行程完整性')
  assert.deepEqual(new Set(group.items.map(item => item.subject)), new Set(['第1天', '第2天', '延吉']))
  assert.equal(group.items.find(item => item.subject === '第2天').state, 'lookup')
  assert.deepEqual(group.details, warnings)
})

function warningPanel(t, initialSelection = null) {
  const scope = sut.effectScope()
  t.after(() => scope.stop())
  const plan = sut.ref({ version: 1, warnings: ['门票待核实', '营业时间待核实'] })
  const tripId = sut.ref('t1'), userId = sut.ref('m1'), selectedVersion = sut.ref(initialSelection)
  const panel = scope.run(() => sut.usePlanWarnings(plan, tripId, userId, selectedVersion))
  return { plan, tripId, userId, selectedVersion, ...panel }
}

for (const selection of [null, 1]) {
  test(`${selection === null ? 'current' : 'historical'} warning expansion survives refresh and removes vanished groups`, (t) => {
    const h = warningPanel(t, selection)
    h.toggleWarningGroup('cost')
    h.toggleWarningGroup('opening')
    const original = h.plan.value
    h.plan.value = { ...original, warnings: [...original.warnings] }
    assert.deepEqual(h.expandedWarningGroups.value, ['cost', 'opening'])

    h.toggleWarningGroup('opening')
    h.plan.value = null // A temporary failed read is followed by a successful refresh.
    h.plan.value = original
    assert.deepEqual(h.expandedWarningGroups.value, ['cost'])

    h.plan.value = { ...original, warnings: ['营业时间待核实', '交通路线待核实'] }
    assert.deepEqual(h.expandedWarningGroups.value, [])
    h.plan.value = original
    assert.deepEqual(h.expandedWarningGroups.value, [])
  })
}

test('warning expansion resets for a new published version or a different view', (t) => {
  const h = warningPanel(t)
  h.toggleWarningGroup('cost')
  h.plan.value = { ...h.plan.value, version: 2 }
  assert.deepEqual(h.expandedWarningGroups.value, [])

  for (const [context, value] of [[h.selectedVersion, 1], [h.tripId, 't2'], [h.userId, 'm2']]) {
    h.toggleWarningGroup('cost')
    context.value = value
    assert.deepEqual(h.expandedWarningGroups.value, [])
  }
})

const node = (id = 'a', extra = {}) => ({ id, poi_id: 'poi-original', type: 'poi', city: '广州', title: id,
  start_time: '10:00', end_time: '11:00', estimated_cost: 10, description: 'original',
  inspirations: [{ platform: 'other', title: '来源', source_url: 'https://example.com' }], ...extra })
const plan = () => ({ id: 'p1', trip_id: 't1', version: 1, name: '路线', score: 80, estimated_cost_per_member: 30,
  pace: 'balanced', summary: '原摘要', warnings: ['原待核实事项'], days: [
    { day: 1, city: '广州', theme: 'day1', nodes: [node('a'), node('b', { start_time: '12:00', end_time: '13:00' })] },
    { day: 2, city: '佛山', theme: 'day2', nodes: [node('c', { city: '佛山' })] },
  ] })
const trip = { id: 't1', days: 2, start_date: '2099-01-01', start_time: '09:00', end_date: '2099-01-02', end_time: '18:00', cities: [{ city: '广州' }, { city: '佛山' }] }
const codes = (p, t = trip, b) => sut.validateManualPlan(p, t, b).map(i => i.code)

test('unknown catalog ticket is displayed as unverified rather than free', () => {
  assert.match(sut.nodeCostText(node('a', { estimated_cost: 0, cost_status: 'unknown' })), /费用待核实/)
  assert.doesNotMatch(sut.nodeCostText(node('a', { estimated_cost: 0, cost_status: 'unknown' })), /¥0/)
})

test('positive custom estimate is shown and included in the total', () => {
  const custom = node('a', { poi_id: null, estimated_cost: 500, cost_status: 'estimated' })
  assert.match(sut.nodeCostText(custom), /估算 ¥500.*已计入合计/)
  assert.doesNotMatch(sut.nodeCostText(custom), /未计入/)
})

test('a verified zero ticket differs from an unknown zero', () => {
  assert.equal(sut.nodeCostText(node('a', { estimated_cost: 0, cost_status: 'verified' })), '已核实 ¥0')
  assert.match(sut.nodeCostText(node('a', { poi_id: null, estimated_cost: 0, cost_status: 'verified' })), /待核实/)
})

test('restaurant association uses a personal reference amount and never uses the ticket field', () => {
  const meal = { category: 'meal', id: 'restaurant', name: '本地菜', city: '广州',
    reference_cost_cny: 68, ticket_cny: 7 }
  const draft = plan(), edited = draft.days[0].nodes[0]
  sut.attachCatalogPoi(edited, meal, ['广州', '佛山'])
  assert.deepEqual([edited.poi_id, edited.type, edited.title, edited.estimated_cost, edited.cost_status],
    ['restaurant', 'meal', '本地菜', 68, 'estimated'])
  assert.match(sut.nodeCostText(edited), /估算 ¥68/)
  assert.equal(sut.catalogPoiCost({ ...meal, category: 'museum', ticket_cny: 0 }), 0)

  sut.attachCatalogPoi(edited, { ...meal, reference_cost_cny: null }, ['广州', '佛山'])
  assert.equal(edited.estimated_cost, 0)
  assert.equal(edited.cost_status, 'unknown')
  assert.match(sut.nodeCostText(edited), /费用待核实/)
  assert.deepEqual(codes(draft), [])
  sut.setNodeCostEstimate(edited, '39.50')
  assert.equal(edited.estimated_cost, 39.5)
  assert.equal(edited.cost_status, 'estimated')
  sut.setNodeCostEstimate(edited, 'invalid')
  assert.ok(codes(draft).includes('negative_cost'))
  sut.setNodeCostEstimate(edited, ' ')
  assert.equal(edited.estimated_cost, 0)
  assert.equal(edited.cost_status, 'unknown')
  assert.deepEqual(codes(draft), [])
})

test('a restaurant edit subtotal includes current route fares for the server to reconcile', () => {
  const base = plan(), draft = structuredClone(base)
  base.days[0].transfers = [{ selected_mode: 'transit', options: [
    { mode: 'walking', reference_cost_per_member_cny: 0 },
    { mode: 'transit', reference_cost_per_member_cny: 6 },
  ] }]
  sut.attachCatalogPoi(draft.days[0].nodes[0], { category: 'meal', id: 'restaurant', name: '本地菜', city: '广州',
    reference_cost_cny: 68, ticket_cny: null }, ['广州', '佛山'])
  draft.estimated_cost_per_member = sut.calculateNodeCostTotal(draft)
  assert.equal(draft.estimated_cost_per_member, 88)
  assert.ok(codes(draft, trip, base).includes('underestimated_cost'))
  draft.estimated_cost_per_member = sut.calculateManualCostSubtotal(draft, base)
  assert.equal(draft.estimated_cost_per_member, 94)
  assert.deepEqual(codes(draft, trip, base), [])
})

test('cloning isolates nodes, warning lists and inspiration links from the published plan', () => {
  const original = plan(), copy = sut.clonePlan(original)
  copy.days[0].nodes[0].title = 'edit'; copy.days[0].nodes[0].inspirations[0].title = 'edit'; copy.warnings.push('new')
  assert.equal(original.days[0].nodes[0].title, 'a'); assert.equal(original.days[0].nodes[0].inspirations[0].title, '来源'); assert.equal(original.warnings.length, 1)
})

test('invalid numeric input remains invalid instead of becoming a free activity', () => {
  for (const text of ['', ' ', 'unknown', 'NaN']) assert.equal(Number.isNaN(sut.parseCostInput(text)), true)
  assert.equal(sut.parseCostInput('0'), 0); assert.equal(sut.parseCostInput('12.50'), 12.5)
  const original = plan(); original.days[0].nodes[0].estimated_cost = NaN
  assert.equal(Number.isNaN(sut.clonePlan(original).days[0].nodes[0].estimated_cost), true)
  assert.ok(codes(original).includes('negative_cost'))
})

test('new rest nodes have unique identities and do not claim a catalog match', () => {
  const a = sut.makeNewNode('广州'), b = sut.makeNewNode('广州')
  assert.notEqual(a.id, b.id); assert.equal(a.poi_id, null); assert.equal(a.type, 'rest'); assert.equal(a.estimated_cost, 0)
})

test('adding and deleting nodes leaves the published plan and its identity unchanged', () => {
  const original = plan(), added = sut.addNode(original, 1, node('new'))
  const removed = sut.removeNode(added, 'b')
  assert.equal(original.days[0].nodes.length, 2); assert.deepEqual(removed.days[0].nodes.map(n => n.id), ['a', 'new'])
  assert.equal(removed.id, original.id); assert.equal(removed.version, original.version)
})

test('duplicate node additions and stale target days cannot silently mutate a draft', () => {
  const original = plan()
  assert.throws(() => sut.addNode(original, 1, node('a')))
  assert.throws(() => sut.addNode(original, 3))
  assert.throws(() => sut.removeNode(original, 'missing'))
  assert.equal(original.days[0].nodes.length, 2)
})

test('up/down reordering preserves node identity, metadata, fees and times', () => {
  const original = plan(), moved = sut.moveNode(original, 'b', 1, 0)
  assert.deepEqual(moved.days[0].nodes.map(n => n.id), ['b', 'a'])
  assert.deepEqual(moved.days[0].nodes[0], original.days[0].nodes[1])
  assert.deepEqual(original.days[0].nodes.map(n => n.id), ['a', 'b'])
  assert.ok(codes(moved).includes('schedule_overlap'))
})

test('cross-day moves preserve dates and require the user to check chronology', () => {
  const original = plan(), moved = sut.moveNode(original, 'b', 2, 1)
  assert.deepEqual(moved.days.map(d => d.day), [1, 2]); assert.deepEqual(moved.days[0].nodes.map(n => n.id), ['a'])
  assert.deepEqual(moved.days[1].nodes.map(n => n.id), ['c', 'b'])
  assert.equal(moved.days[1].nodes[1].city, '广州'); assert.equal(moved.days[1].nodes[1].start_time, '12:00')
})

test('invalid move positions never corrupt or partially remove the original node', () => {
  const original = plan()
  for (const [id, day, index] of [['a', 9, 0], ['missing', 1, 0], ['a', 1, 2], ['a', 1, -1], ['a', 1, 0.5]]) assert.throws(() => sut.moveNode(original, id, day, index))
  assert.deepEqual(original.days[0].nodes.map(n => n.id), ['a', 'b'])
})

test('a valid draft passes public checks without claiming to validate private member constraints', () => {
  assert.deepEqual(sut.validateManualPlan(plan(), trip, plan()), [])
})

test('immutable plan identity, AI version and trip day count cannot change during manual edits', () => {
  for (const change of [{ id: 'other' }, { trip_id: 'other' }, { version: 2 }]) assert.ok(codes({ ...plan(), ...change }, trip, plan()).includes('immutable_identity'))
  const shortened = plan(); shortened.days.pop(); assert.ok(codes(shortened).includes('trip_days_mismatch'))
  const reordered = plan(); reordered.days.reverse(); assert.ok(codes(reordered).includes('trip_days_mismatch'))
})

test('empty days, blank titles and duplicate node ids return actionable node-linked issues', () => {
  const draft = plan(); draft.days[1].nodes = []; draft.days[0].nodes[1].id = 'a'; draft.days[0].nodes[0].title = ''
  const issues = sut.validateManualPlan(draft, trip)
  assert.ok(issues.some(i => i.code === 'empty_day'))
  assert.ok(issues.some(i => i.code === 'duplicate_node_id' && i.node_id === 'a'))
  assert.ok(issues.some(i => i.code === 'empty_node_title' && i.node_id === 'a'))
})

test('invalid clocks, reversed intervals and order conflicts are rejected', () => {
  for (const change of [{ start_time: '24:00' }, { end_time: '10:00' }, { end_time: '09:59' }]) {
    const draft = plan(); Object.assign(draft.days[0].nodes[0], change)
    assert.ok(codes(draft).some(code => ['invalid_time_format', 'invalid_time_range'].includes(code)))
  }
  const draft = plan(); draft.days[0].nodes[1].start_time = '10:30'; assert.ok(codes(draft).includes('schedule_overlap'))
})

test('only the first/last day boundaries constrain local activity times', () => {
  const draft = plan(); draft.days[0].nodes[0].start_time = '08:30'; draft.days[1].nodes[0].end_time = '19:00'
  assert.equal(sut.validateManualPlan(draft, trip).filter(i => i.code === 'outside_trip_window').length, 2)
  assert.equal(codes(plan()).includes('outside_trip_window'), false)
})

test('legacy trips without an end date retain the declared day count for the last-day boundary', () => {
  const legacy = { ...trip, end_date: null, end_time: null }
  assert.equal(codes(plan(), legacy).includes('outside_trip_window'), false)
  const draft = plan(); draft.days[1].nodes[0].end_time = '23:59'
  assert.equal(codes(draft, legacy).includes('outside_trip_window'), false)
})

test('cost checks reject negative, infinite and underestimated amounts while allowing zero', () => {
  for (const value of [-1, Infinity, NaN]) { const draft = plan(); draft.estimated_cost_per_member = value; assert.ok(codes(draft).includes('invalid_total_cost')) }
  const draft = plan(); draft.estimated_cost_per_member = 20; assert.ok(codes(draft).includes('underestimated_cost'))
  assert.equal(sut.calculateNodeCostTotal(plan()), 30)
  draft.days.forEach(d => d.nodes.forEach(n => n.estimated_cost = 0)); draft.estimated_cost_per_member = 0
  assert.equal(codes(draft).some(c => c.includes('cost')), false)
})

test('city and node type checks reject arrangements outside the public trip specification', () => {
  const draft = plan(); draft.days[0].city = '北京'; draft.days[0].nodes[0].city = '北京'; draft.days[0].nodes[0].type = 'unknown'
  const result = codes(draft)
  assert.ok(result.includes('day_city_outside_trip')); assert.ok(result.includes('city_outside_trip')); assert.ok(result.includes('invalid_node_type'))
})
