import type { ValidationIssue } from '../types/api'
import type { Poi } from '../types/catalog'
import type { Plan, TimelineNode } from '../types/plan'
import type { Trip } from '../types/trip'

/** Explicit cloning preserves invalid numeric input (NaN) until the user fixes it. */
export function clonePlan(plan: Plan): Plan {
  return { ...plan, warnings: [...plan.warnings], days: plan.days.map(day => ({ ...day,
    nodes: day.nodes.map(node => ({ ...node, inspirations: node.inspirations.map(link => ({ ...link })) })),
  })) }
}

export function makeNewNode(city: string): TimelineNode {
  return { id: `manual-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`,
    poi_id: null, type: 'rest', city, title: '休整', start_time: '09:00', end_time: '10:00',
    estimated_cost: 0, description: '', inspirations: [] }
}

export function addNode(plan: Plan, dayNumber: number, node?: TimelineNode): Plan {
  const copy = clonePlan(plan), day = copy.days.find(item => item.day === dayNumber)
  if (!day) throw new Error('目标日期不存在，请重新读取行程。')
  const added = node || makeNewNode(day.city)
  if (copy.days.some(item => item.nodes.some(existing => existing.id === added.id))) throw new Error('节点标识重复，请重新添加。')
  day.nodes.push({ ...added, inspirations: added.inspirations.map(link => ({ ...link })) })
  return copy
}

export function removeNode(plan: Plan, nodeId: string): Plan {
  const copy = clonePlan(plan)
  const day = copy.days.find(item => item.nodes.some(node => node.id === nodeId))
  if (!day) throw new Error('此安排已经变化，请核对后再删除。')
  day.nodes = day.nodes.filter(node => node.id !== nodeId)
  return copy
}

/** targetIndex is the insertion position AFTER removing the source node. Times stay unchanged. */
export function moveNode(plan: Plan, nodeId: string, targetDayNumber: number, targetIndex: number): Plan {
  const copy = clonePlan(plan), target = copy.days.find(day => day.day === targetDayNumber)
  const source = copy.days.find(day => day.nodes.some(node => node.id === nodeId))
  if (!source || !target) throw new Error('安排或目标日期不存在，请重新读取。')
  const index = source.nodes.findIndex(node => node.id === nodeId)
  const [node] = source.nodes.splice(index, 1)
  if (!Number.isInteger(targetIndex) || targetIndex < 0 || targetIndex > target.nodes.length) throw new Error('目标位置已变化，请重新选择。')
  target.nodes.splice(targetIndex, 0, node)
  return copy
}

export function parseCostInput(raw: string): number {
  return raw.trim() ? Number(raw) : NaN
}

export function setNodeCostEstimate(node: TimelineNode, raw: string) {
  node.estimated_cost = raw.trim() ? parseCostInput(raw) : 0
  node.cost_status = node.estimated_cost > 0 ? 'estimated' : 'unknown'
}

export function catalogPoiCost(poi: Pick<Poi, 'category' | 'reference_cost_cny' | 'ticket_cny'>): number | null {
  const value = poi.category === 'meal' ? poi.reference_cost_cny : poi.ticket_cny
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null
}

export function attachCatalogPoi(node: TimelineNode, poi: Poi, cities: string[]) {
  node.poi_id = poi.id
  node.title = poi.name
  node.type = poi.category === 'meal' ? 'meal' : 'poi'
  if (poi.city && cities.includes(poi.city)) node.city = poi.city
  const cost = catalogPoiCost(poi)
  node.estimated_cost = cost ?? 0
  node.cost_status = cost === null ? 'unknown' : 'estimated'
}

export function calculateNodeCostTotal(plan: Plan): number {
  return plan.days.reduce((total, day) => day.nodes.reduce((sum, node) => sum + node.estimated_cost, total), 0)
}

function baseRouteFare(base: Plan): number {
  if (base.transport_cost_per_member !== undefined) return base.transport_cost_per_member
  const fare = base.days.flatMap((day) => day.transfers ?? []).reduce((sum, route) => sum
    + (route.options.find((option) => option.mode === route.selected_mode)?.reference_cost_per_member_cny ?? 0), 0)
  return Number(fare.toFixed(2))
}

export function calculateManualCostSubtotal(plan: Plan, base: Plan = plan): number {
  // The submitted total includes the old fare. The server removes invalidated fares on save.
  return calculateNodeCostTotal(plan) + baseRouteFare(base)
}

function minutes(value: string): number | null {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) return null
  const [hours, minute] = value.split(':').map(Number)
  return hours * 60 + minute
}
function dayNumber(value: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(Date.UTC(year, month - 1, day))
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day ? date.getTime() / 86400000 : null
}

/** Public-trip checks only; private preferences and factual constraints remain server validated. */
export function validateManualPlan(plan: Plan, trip: Trip, base?: Plan): ValidationIssue[] {
  const issues: ValidationIssue[] = []
  const issue = (code: string, message: string, nodeId: string | null = null) => issues.push({ code, message, node_id: nodeId, severity: 'error' })
  if (plan.trip_id !== trip.id || !plan.id || !Number.isInteger(plan.version) || plan.version < 1 || plan.version > 3
    || base && (plan.id !== base.id || plan.trip_id !== base.trip_id || plan.version !== base.version)) {
    issue('immutable_identity', '只能编辑当前行程内容，不能改变旅行、计划或 AI 版本。')
  }
  if (!plan.name.trim()) issue('empty_name', '请填写行程名称。')
  if (!Number.isInteger(plan.score) || plan.score < 0 || plan.score > 100) issue('invalid_score', '行程评分应为 0–100 的整数。')
  if (!['relaxed', 'balanced', 'packed'].includes(plan.pace)) issue('invalid_pace', '请选择有效的行程节奏。')
  if (!Number.isFinite(plan.estimated_cost_per_member) || plan.estimated_cost_per_member < 0) issue('invalid_total_cost', '总人均估算须为非负数，请明确填写金额。')
  if (plan.days.length !== trip.days || plan.days.some((day, index) => day.day !== index + 1)
    || base && plan.days.length !== base.days.length) issue('trip_days_mismatch', '行程须保留旅行日期对应的连续天数。')
  const cities = new Set(trip.cities.map(stop => stop.city)), ids = new Set<string>()
  const firstDay = dayNumber(trip.start_date)
  const lastDay = trip.end_date ? dayNumber(trip.end_date) : firstDay === null ? null : firstDay + trip.days - 1
  const lowerTime = minutes(trip.start_time), upperTime = minutes(trip.end_time || '23:59')
  const lower = firstDay !== null && lowerTime !== null ? firstDay * 1440 + lowerTime : null
  const upper = lastDay !== null && upperTime !== null ? lastDay * 1440 + upperTime : null
  let total = 0
  for (const day of plan.days) {
    if (!cities.has(day.city)) issue('day_city_outside_trip', `第 ${day.day} 天须使用本次旅行的城市。`)
    if (!day.nodes.length) issue('empty_day', `第 ${day.day} 天至少需要一项安排。`)
    let previousEnd: number | null = null
    for (const node of day.nodes) {
      if (!node.id.trim() || ids.has(node.id)) issue('duplicate_node_id', '节点标识重复或为空，请重新添加此安排。', node.id)
      ids.add(node.id)
      if (!node.title.trim()) issue('empty_node_title', '请填写安排标题。', node.id)
      if (!cities.has(node.city)) issue('city_outside_trip', '安排须使用本次旅行选择的城市。', node.id)
      if (!['poi', 'meal', 'rest', 'intercity_transport'].includes(node.type)) issue('invalid_node_type', '请选择有效的安排类型。', node.id)
      if (!Number.isFinite(node.estimated_cost) || node.estimated_cost < 0) issue('negative_cost', '人均估算须为非负数；未知价格请核实后明确填写估算。', node.id)
      else total += node.estimated_cost
      const start = minutes(node.start_time), end = minutes(node.end_time)
      if (start === null || end === null) { issue('invalid_time_format', '请选择有效的 HH:mm 时间。', node.id); continue }
      if (end <= start) issue('invalid_time_range', '结束时间须晚于开始时间，跨日安排请拆开。', node.id)
      if (previousEnd !== null && start < previousEnd) issue('schedule_overlap', '此安排的时间与前项重叠或顺序不符，请调整时间或重排。', node.id)
      previousEnd = Math.max(previousEnd ?? end, end)
      if (firstDay !== null && lower !== null && upper !== null) {
        const date = (firstDay + day.day - 1) * 1440
        if (date + start < lower || date + end > upper) issue('outside_trip_window', '安排超出本次旅行的开始或结束时间。', node.id)
      }
    }
  }
  if (Number.isFinite(plan.estimated_cost_per_member) && total + baseRouteFare(base ?? plan) > plan.estimated_cost_per_member + 0.01) {
    issue('underestimated_cost', '总人均估算低于节点与现有交通费用合计，请核对或使用费用合计。')
  }
  return issues
}
