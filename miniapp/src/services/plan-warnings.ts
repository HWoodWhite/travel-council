export interface WarningGroup {
  id: string
  title: string
  summary: string
  details: string[]
  items: WarningItem[]
  requiresAction: boolean
}

type WarningState = 'conflict' | 'lookup' | 'pending' | 'missing' | 'reference'
export interface WarningItem {
  id: string
  state: WarningState
  label: string
  subject: string
  action: string
  details: string[]
}
const states: Record<WarningState, { label: string; action: string }> = {
  conflict: { label: '需要先调整', action: '先修改时间、路线或安排；确认提醒不能解决已发现的冲突。' },
  lookup: { label: '查询未完成', action: '可稍后重试或另行查询；查询失败不代表地点关闭或信息不存在。' },
  pending: { label: '已有资料，仍需确认', action: '已有来源或规则，但尚不能确定本次出行适用，请核对日期及使用条件。' },
  missing: { label: '信息尚缺', action: '目前资料不足，请向场所或服务方确认；未知不代表免费、关闭或不可达。' },
  reference: { label: '参考信息', action: '用于规划的参考值，实际价格或条件可能变化。' },
}
function warningState(detail: string): WarningState {
  if (/需要调整|行程节点时间发生重叠|没有留够交通时间|无法自动排入|安排不在营业时间|已确认.{0,8}(关闭|闭馆)|超过.{0,8}预算/.test(detail)) return 'conflict'
  if (/查询未完成|查询失败|网络失败|查询上限|查询受限|请求预算/.test(detail)) return 'lookup'
  if (/信息缺失|缺少近期营业原文/.test(detail)) return 'missing'
  if (/已有资料待确认|已取得|原文|假日|季节|日期区间|开放窗口重叠|无法无歧义|供应商导航入口/.test(detail)) return 'pending'
  if (/参考人均|费用含 AI 估算|费用为估算/.test(detail) && !/未知|未计入|缺少/.test(detail)) return 'reference'
  if (/信息缺失|缺少|缺失|未知|未提供|未核实|待核实|尚未|不完整/.test(detail)) return 'missing'
  return 'reference'
}

// Presentation only: keep all distinct evidence and leave confirmation data intact.
export function groupPlanWarnings(warnings: readonly string[]): WarningGroup[] {
  const categories = [
    { id: 'completeness', title: '行程完整性', summary: '部分日期或目的地还有安排待补充。', pattern: /^待核实｜行程完整性：/ },
    { id: 'cost', title: '费用与预算', summary: '部分费用未知或为参考估算，不能据此认定整趟行程未超预算。', pattern: /费用|票价|门票|价格|人均|预算|账单/ },
    { id: 'opening', title: '营业与预约', summary: '部分地点的开放时间或入场条件仍需确认。', pattern: /营业|开放|入场|预约|闭馆|详情/ },
    { id: 'transport', title: '交通与步行', summary: '部分路段或步行信息仍不完整，请查看具体地点与路段。', pattern: /交通|路线|路段|步行|坐标|导航/ },
    { id: 'needs', title: '个人需求', summary: '饮食、无障碍或其他个人要求仍需进一步核实。', pattern: /饮食|素食|过敏|无障碍|避开|文字要求/ },
    { id: 'place', title: '地点信息', summary: '部分地点尚未完成匹配，地址或实际可用性仍需确认。', pattern: /地点|地址|地理|地图/ },
    { id: 'other', title: '其他提醒', summary: '还有以下事项需要留意。', pattern: /[\s\S]/ },
  ]
  const groups = new Map<string, WarningGroup>()
  for (const detail of new Set(warnings.map(w => w.trim()).filter(Boolean))) {
    const category = categories.find(c => c.pattern.test(detail))!
    let group = groups.get(category.id)
    if (!group) {
      group = { id: category.id, title: category.title, summary: category.summary, details: [], items: [], requiresAction: false }
      groups.set(category.id, group)
    }
    group.details.push(detail)
    const state = warningState(detail)
    // Only summaries merge; all distinct source messages remain in details.
    const subject = detail.match(/[「“【]([^」”】]+)[」”】]/)?.[1] ?? detail.match(/第\d+天/)?.[0] ?? '整体行程'
    const id = category.id + ':' + state + ':' + subject
    let item = group.items.find(i => i.id === id)
    if (!item) {
      item = { id, state, subject, ...states[state], details: [] }
      group.items.push(item)
    }
    item.details.push(detail)
    group.requiresAction ||= state === 'conflict'
  }
  const order: WarningState[] = ['conflict', 'lookup', 'pending', 'missing', 'reference']
  for (const group of groups.values()) {
    group.items.sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state))
    group.summary = order.flatMap(state => {
      const count = group.items.filter(item => item.state === state).length
      return count ? [states[state].label + ' ' + count + ' 项'] : []
    }).join('；')
  }
  return categories.flatMap(c => groups.has(c.id) ? [groups.get(c.id)!] : [])
    .sort((a, b) => Number(b.requiresAction) - Number(a.requiresAction))
}
