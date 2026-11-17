import type { TimelineNode } from '../types/plan'

export function isUnverifiedLocation(node: TimelineNode): boolean {
  return (node.type === 'poi' || node.type === 'meal') && !node.poi_id
}

/** Server statuses distinguish a verified free ticket from an unknown zero. */
export function nodeCostText(node: TimelineNode): string {
  if (node.cost_status === 'verified' && node.poi_id) return `已核实 ¥${node.estimated_cost}`
  if (node.estimated_cost > 0) return `估算 ¥${node.estimated_cost}（已计入合计）`
  if (node.type === 'rest' && node.cost_status === 'not_assessed') return '未设置费用'
  return '费用待核实，未计入当前合计'
}
