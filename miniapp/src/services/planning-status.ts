import type { Trip, TripStatus } from '../types/trip'
import type { FeedbackRecord } from '../types/feedback'
import type { Plan } from '../types/plan'
import type { DecisionRecord, VersionOverview } from '../types/business'

export type TaskKind = 'pending' | 'waiting' | 'completed'

export interface PlanningTask {
  id: string
  tripId: string
  tripTitle: string
  kind: TaskKind
  icon: string
  title: string
  description: string
  action: string
  route: string
}

export interface PlanStageMessage {
  title: string
  description: string
  tone: 'neutral' | 'waiting' | 'warning' | 'success'
}

/** A confirmed V1 discussion cannot authorize a later version's generation. */
export function canContinueDecisionGeneration(decisions: readonly DecisionRecord[], publishedVersions: number | null): boolean {
  if (publishedVersions === null || !Number.isInteger(publishedVersions) || publishedVersions < 0 || publishedVersions >= 3 || !decisions.length) return false
  const target = publishedVersions + 1
  return decisions.every((decision) => decision.status === 'confirmed' && (decision.target_version ?? 1) === target)
    && (publishedVersions === 0 || decisions.some((decision) => decision.kind === 'revision'))
}

export function canCollectPreferences(status: TripStatus): boolean {
  return status === 'collecting' || status === 'ready_to_plan'
}

export function isTripActive(trip: Trip, now = Date.now()): boolean {
  const endDate = new Date(`${trip.end_date || trip.start_date}T${trip.end_time || '23:59'}:00`)
  if (!trip.end_date) endDate.setDate(endDate.getDate() + Math.max(0, trip.days - 1))
  const endAt = endDate.getTime()
  return trip.status !== 'dissolved' && (!Number.isFinite(endAt) || endAt >= now)
}

export interface ManualEditContext {
  plan: Plan | null
  currentPlan: Plan | null
  versions: VersionOverview | null
  currentManualRevision: number
  displayedManualRevision: number
  historical: boolean
  readReady: boolean
}

/** An edit entry is only meaningful for the freshly read, confirmed current plan. */
export function canEditConfirmedPlan(trip: Trip | null, userId: string, context: ManualEditContext, now = Date.now()): boolean {
  const { plan, currentPlan, versions, currentManualRevision, displayedManualRevision } = context
  if (!trip || trip.id === 'demo-trip' || !userId || trip.status !== 'confirmed' || !isTripActive(trip, now)
    || trip.organizer_id !== userId || !trip.members.some((member) => member.id === userId)
    || !context.readReady || context.historical || !plan || !currentPlan || !versions) return false
  const latest = versions.versions[versions.versions.length - 1]
  return plan.trip_id === trip.id && currentPlan.trip_id === trip.id && plan.id === currentPlan.id
    && plan.version === currentPlan.version && currentPlan.version === trip.current_version
    && latest?.plan_id === currentPlan.id && latest.version === currentPlan.version
    && versions.confirmation?.plan_id === currentPlan.id
    && Number.isInteger(currentManualRevision) && currentManualRevision >= 0
    && currentManualRevision === versions.manual_revision && displayedManualRevision === currentManualRevision
}

export function getPlanStage(status: TripStatus, hasPlan: boolean): PlanStageMessage {
  switch (status) {
    case 'planning':
      return { title: '正在生成完整行程', description: '行程发布后会自动刷新，也可以返回小队查看任务状态。', tone: 'waiting' }
    case 'revising':
      return { title: '正在生成新版本', description: hasPlan ? '下方保留上一版行程，新版本发布后会自动更新。' : '新版本尚未发布，可以返回小队查看任务状态。', tone: 'waiting' }
    case 'awaiting_decision':
      return { title: '等待发起人处理协商事项', description: '本次规划需要人工确认取舍，请返回小队查看当前状态。', tone: 'warning' }
    case 'reviewing':
      return hasPlan
        ? { title: '当前版本已发布', description: '请查看行程安排与全部待核实提示，并提交你对本版行程的反馈。', tone: 'success' }
        : { title: '暂未读取到已发布的行程', description: '请重新读取，或返回小队核对当前任务状态。', tone: 'neutral' }
    case 'manual_resolution':
      return { title: '本轮 AI 规划已结束', description: '当前版本仍有修改意见。成员仍可补充本版反馈，由发起人组织协商或明确确认后直接锁定。', tone: 'warning' }
    case 'confirmed':
      return hasPlan
        ? { title: '最终行程已确认', description: '请查看确认方式、是否全员一致及待核实提醒；原确认不代表成员已接受后续人工修改。', tone: 'success' }
        : { title: '行程已确认，暂未读取到内容', description: '请重新读取，或返回小队核对当前行程。', tone: 'neutral' }
    case 'dissolved':
      return { title: '旅行已解散', description: hasPlan ? '本次旅行已停止规划，已发布的行程保留供查看。' : '本次旅行已停止规划，尚无已发布的行程。', tone: 'neutral' }
    default:
      return { title: hasPlan ? '已发布的行程' : '尚未发布行程', description: '可以返回小队查看需求进度、生成入口或上次任务结果。', tone: 'neutral' }
  }
}

/** Only a successful read of this user's current-version feedback marks it submitted. */
export function buildPlanningTasks(
  trips: readonly Trip[],
  userId: string,
  now = Date.now(),
  feedbackByTrip: Readonly<Record<string, FeedbackRecord | null>> = {},
): PlanningTask[] {
  const tasks: PlanningTask[] = []
  for (const trip of trips) {
    if (!isTripActive(trip, now)) continue
    const me = trip.members.find((member) => member.id === userId)
    if (!me) continue
    const owner = trip.organizer_id === userId
    const roomRoute = `/pages/room/room?tripId=${encodeURIComponent(trip.id)}`
    const planRoute = `/pages/plan/plan?tripId=${encodeURIComponent(trip.id)}`
    const add = (suffix: string, kind: TaskKind, icon: string, title: string, description: string, action: string, route: string) => {
      tasks.push({ id: `${trip.id}-${suffix}`, tripId: trip.id, tripTitle: trip.title, kind, icon, title, description, action, route })
    }

    if (me.submitted) {
      const editable = canCollectPreferences(trip.status)
      add('need-done', 'completed', '✓', '旅行需求已提交', editable ? 'V1 开始生成前仍可修改；确认修改后会更新本次提交' : '原始需求已锁定；后续调整请通过行程反馈与协商提出', editable ? '修改需求' : '查看需求', `/pages/preference/preference?tripId=${encodeURIComponent(trip.id)}`)
    } else if (canCollectPreferences(trip.status)) {
      add('need', 'pending', '✎', '填写我的旅行需求', '补充预算、节奏、兴趣、饮食和步行限制', '去填写', `/pages/preference/preference?tripId=${encodeURIComponent(trip.id)}`)
    } else {
      add('need-frozen', 'waiting', '⋯', '原始需求已冻结', '规划已开始，不能再补交本次原始需求', '查看小队', roomRoute)
    }

    if (canCollectPreferences(trip.status)) {
      const left = trip.members.filter((member) => !member.submitted).length
      if (me.submitted && left > 0) {
        add('members', 'waiting', '⋯', `等待 ${left} 名队友填写需求`, '可在小队页查看提交进度', '查看进度', roomRoute)
      }
      if (left === 0) {
        add('generate', owner ? 'pending' : 'waiting', owner ? '✦' : '⋯', owner ? '成员需求已收齐，生成行程' : '等待发起人生成行程', owner ? '可以从小队页开始规划' : '需求已经收齐，等待发起人处理', owner ? '去生成' : '查看小队', roomRoute)
      }
    } else if (trip.status === 'planning' || trip.status === 'revising') {
      add('planning', 'waiting', 'AI', trip.status === 'planning' ? '行程正在生成' : '新版本正在生成', '等待任务处理，可在小队页查看当前状态', '查看进度', roomRoute)
    } else if (trip.status === 'awaiting_decision') {
      add('decision', owner ? 'pending' : 'waiting', '⋯', owner ? '本次规划有待协商事项' : '等待发起人处理协商事项', '本次生成需要人工确认取舍，请查看小队状态', '查看小队', roomRoute)
    } else if (trip.status === 'reviewing' || trip.status === 'manual_resolution') {
      const feedback = feedbackByTrip[trip.id]
      const currentFeedback = feedback && feedback.user_id === userId && feedback.version === trip.current_version
      if (feedback === null) {
        add('feedback', 'pending', '✎', `提交 V${trip.current_version} 行程反馈`, '请先查看本版安排与待核实提示，再选择接受或提出具体修改意见', '去反馈', planRoute)
      } else if (currentFeedback) {
        add('feedback-done', 'completed', '✓', `V${trip.current_version} 行程反馈已提交`, '已保存你对本版行程的反馈；当前阶段仍可查看和更新', '查看我的反馈', planRoute)
        if (owner) {
          add('feedback-overview', 'pending', '☑', trip.current_version < 3 ? '查看成员反馈、修订或确认' : '查看成员反馈并协商确认', trip.current_version < 3
            ? '先核对成员意见和未反馈情况，再决定修订、最终确认或二次确认后直接锁定'
            : 'AI 版本已到 V3，请核对成员意见后协商确认，或二次确认后直接锁定', '查看反馈与确认', planRoute)
        }
      } else {
        add('review', 'pending', '☑', '查看本版行程与反馈', '本版行程已发布，反馈状态尚未确认；请打开行程查看安排、待核实提示和反馈', '查看行程', planRoute)
      }
      if (trip.status === 'manual_resolution') {
        add('manual', owner ? 'pending' : 'waiting', '⋯', owner ? '协商并确认当前版本' : '等待发起人确认行程', owner
          ? 'AI 版本已达上限。成员仍可补充本版反馈；发起人可协商后确认，或二次确认后直接锁定'
          : 'AI 版本已达上限。你仍可补充本版反馈，等待发起人组织协商和确认', '查看行程与反馈', planRoute)
      }
    } else if (trip.status === 'confirmed') {
      add('confirmed', 'completed', '✓', '最终行程已确认', owner
        ? '查看最终行程；发起人可在行程页手工编辑。人工修订须另行与成员核对'
        : '查看确认方式、是否全员一致与待核实提示；如有后续人工修改，须另行核对', '查看最终行程', planRoute)
    }
  }
  return tasks
}
