import type { ConfirmationPreview, ConfirmationRecord, VersionOverview } from '../types/business'
import type { FeedbackRecord } from '../types/feedback'
import type { PlanResponse } from '../types/plan'
import type { Trip } from '../types/trip'
import { feedbackApi } from './modules/feedback'
import { planApi } from './modules/plans'
import { tripApi } from './modules/trips'
import { ApiError } from './request'

interface ConfirmationScope {
  tripId: string
  userId: string
  planId: string
  version: number
  manualRevision: number
}

export interface ConfirmationSessionState {
  busy: boolean
  error: string
  result: ConfirmationRecord | null
}

interface Dependencies {
  api?: Pick<typeof planApi, 'getCurrent' | 'listVersions' | 'getConfirmationPreview' | 'confirm'> & {
    getTrip: typeof tripApi.get
    getMine: typeof feedbackApi.getMine
    getOverview: typeof feedbackApi.getOverview
  }
  onChange?: (state: Readonly<ConfirmationSessionState>) => void
}

export type ReviewConfirmationWarnings = (preview: ConfirmationPreview) => Promise<boolean>

const object = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value)
const message = (error: unknown) => error instanceof Error ? error.message : '暂时无法确认行程，请重新读取后再操作。'

/** Confirmation never auto-retries a POST or treats a direct lock as unanimous acceptance. */
export function createConfirmationSession(scope: ConfirmationScope, dependencies: Dependencies = {}) {
  const api = dependencies.api || { ...planApi, getTrip: tripApi.get, getMine: feedbackApi.getMine, getOverview: feedbackApi.getOverview }
  let state: ConfirmationSessionState = { busy: false, error: '', result: null }
  let active = false, disposed = false, lifecycle = 0
  let operation: { directLock: boolean; epoch: number; promise: Promise<ConfirmationRecord | null> } | null = null
  const isCurrent = (epoch: number) => active && !disposed && lifecycle === epoch
  function update(patch: Partial<ConfirmationSessionState>, epoch: number) {
    if (!isCurrent(epoch)) return
    state = { ...state, ...patch }
    dependencies.onChange?.(state)
  }
  function validScope() {
    return Boolean(scope.tripId && scope.userId && scope.planId) && scope.tripId !== 'demo-trip'
      && Number.isInteger(scope.version) && scope.version >= 1 && scope.version <= 3
      && Number.isInteger(scope.manualRevision) && scope.manualRevision >= 0
  }
  function validRecord(value: unknown, directLock: boolean, reviewed?: ConfirmationPreview): value is ConfirmationRecord {
    return object(value) && value.plan_id === scope.planId && value.user_id === scope.userId
      && value.direct_lock === directLock && typeof value.unanimous === 'boolean'
      && (directLock || value.unanimous === true)
      && typeof value.confirmed_at === 'string' && Boolean(value.confirmed_at.trim())
      && (!reviewed?.requires_warning_acknowledgement || value.manual_revision === scope.manualRevision
        && value.acknowledged_warnings === true && value.warnings_token === reviewed.warnings_token
        && JSON.stringify(value.warnings) === JSON.stringify(reviewed.warnings))
  }
  function validatePreview(value: unknown): ConfirmationPreview {
    if (!object(value) || value.plan_id !== scope.planId || value.manual_revision !== scope.manualRevision
      || !Array.isArray(value.warnings) || value.warnings.some(warning => typeof warning !== 'string' || !warning.trim())
      || value.requires_warning_acknowledgement !== Boolean(value.warnings.length)
      || typeof value.warnings_token !== 'string' || !value.warnings_token.trim()
      || !['unverified', 'not_assessed'].includes(String(value.cost_status))
      || !['undetermined', 'not_assessed'].includes(String(value.budget_status))
      || !Array.isArray(value.cost_warnings) || value.cost_warnings.some(warning => typeof warning !== 'string')) {
      throw new Error('确认提示与当前行程不一致，请重新读取后再核对。')
    }
    return { plan_id: value.plan_id, manual_revision: value.manual_revision,
      warnings: [...value.warnings] as string[], requires_warning_acknowledgement: Boolean(value.warnings.length),
      warnings_token: value.warnings_token, cost_status: value.cost_status as ConfirmationPreview['cost_status'],
      budget_status: value.budget_status as ConfirmationPreview['budget_status'], cost_warnings: [...value.cost_warnings] as string[] }
  }
  function previewKey(preview: ConfirmationPreview) {
    return JSON.stringify([preview.plan_id, preview.manual_revision, preview.warnings_token, preview.warnings,
      preview.requires_warning_acknowledgement, preview.cost_status, preview.budget_status, preview.cost_warnings])
  }
  function validFeedback(value: unknown, userId?: string): value is FeedbackRecord {
    return object(value) && value.plan_id === scope.planId && value.version === scope.version
      && typeof value.user_id === 'string' && Boolean(value.user_id) && (!userId || value.user_id === userId)
      && (value.decision === 'accept' || value.decision === 'needs_changes')
  }
  async function requireUnanimity(trip: Trip, epoch: number) {
    const own = await api.getMine(scope.tripId, scope.version)
    if (!isCurrent(epoch)) return false
    if (!validFeedback(own, scope.userId)) throw new Error('请先提交自己对本版行程的反馈，再确认全员意见。')
    if (own.decision !== 'accept') throw new Error('尚未全员接受本版行程，请先处理修改意见。')
    const overview = await api.getOverview(scope.tripId, scope.version)
    if (!isCurrent(epoch)) return false
    const memberIds = trip.members.map((member) => member.id)
    const feedbackIds = Array.isArray(overview.feedback) ? overview.feedback.map((item) => item.user_id) : []
    if (overview.version !== scope.version || !Array.isArray(overview.pending_member_ids)
      || overview.pending_member_ids.length || !Array.isArray(overview.feedback)
      || overview.feedback.length !== memberIds.length || new Set(feedbackIds).size !== memberIds.length
      || new Set(memberIds).size !== memberIds.length
      || overview.feedback.some((item) => !validFeedback(item) || item.decision !== 'accept' || !memberIds.includes(item.user_id))) {
      throw new Error('尚未全员接受本版行程，请核对未反馈成员和修改意见。')
    }
    return true
  }
  function validateSnapshot(trip: Trip, current: PlanResponse, versions: VersionOverview) {
    if (trip.id !== scope.tripId || trip.organizer_id !== scope.userId
      || !Array.isArray(trip.members) || !trip.members.some((member) => member.id === scope.userId)) {
      throw new Error('只有本次旅行的发起人可以确认或锁定行程。')
    }
    const entries = versions.versions
    if (!Array.isArray(entries) || entries.length !== scope.version
      || entries.some((entry, index) => entry.version !== index + 1 || typeof entry.plan_id !== 'string' || !entry.plan_id)
      || entries[entries.length - 1]?.plan_id !== scope.planId
      || trip.current_version !== scope.version || current.trip_id !== scope.tripId
      || current.version !== scope.version || current.plan?.id !== scope.planId
      || current.plan.trip_id !== scope.tripId || current.plan.version !== scope.version
      || current.manual_revision !== scope.manualRevision || versions.manual_revision !== scope.manualRevision) {
      throw new Error('行程版本或人工修订已变化，请重新查看最新内容后再确认。')
    }
  }
  async function snapshot(epoch: number) {
    const [trip, current, versions] = await Promise.all([
      api.getTrip(scope.tripId), api.getCurrent(scope.tripId), api.listVersions(scope.tripId),
    ])
    if (!isCurrent(epoch)) return null
    validateSnapshot(trip, current, versions)
    return { trip, current, versions }
  }
  async function reconcile(directLock: boolean, epoch: number, reviewed?: ConfirmationPreview): Promise<ConfirmationRecord | null> {
    const latest = await snapshot(epoch)
    if (!latest || !isCurrent(epoch)) return null
    if (latest.trip.status === 'confirmed' && validRecord(latest.versions.confirmation, directLock, reviewed)) {
      update({ result: latest.versions.confirmation, error: '' }, epoch)
      return latest.versions.confirmation
    }
    throw new Error('暂时无法确认本次操作是否已保存。请核对最新确认记录后，再决定是否重试。')
  }
  function handleAccessError(error: unknown, epoch: number) {
    if (!(error instanceof ApiError) || ![401, 403].includes(error.statusCode || 0)) return false
    update({ result: null, error: message(error) }, epoch)
    return true
  }

  function confirm(directLock: boolean, acknowledged = false, reviewWarnings?: ReviewConfirmationWarnings): Promise<ConfirmationRecord | null> {
    if (!active || disposed) return Promise.resolve(null)
    if (operation) return operation.directLock === directLock ? operation.promise : Promise.resolve(null)
    if (!validScope()) { update({ error: '请先登录并查看真实旅行的当前行程。', result: null }, lifecycle); return Promise.resolve(null) }
    if (typeof directLock !== 'boolean' || directLock && acknowledged !== true) {
      update({ error: '直接锁定前，请先明确确认小队意见与锁定后果。', result: null }, lifecycle)
      return Promise.resolve(null)
    }
    const entry = { directLock, epoch: lifecycle, promise: Promise.resolve<ConfirmationRecord | null>(null) }
    operation = entry
    update({ busy: true, error: '', result: null }, entry.epoch)
    entry.promise = (async () => {
      let posted = false
      let reviewed: ConfirmationPreview | undefined
      try {
        const latest = await snapshot(entry.epoch)
        if (!latest || !isCurrent(entry.epoch)) return null
        if (latest.trip.status === 'confirmed') {
          if (!validRecord(latest.versions.confirmation, directLock)) throw new Error('行程已以其他方式确认，请重新查看确认记录。')
          update({ result: latest.versions.confirmation }, entry.epoch)
          return latest.versions.confirmation
        }
        if (!['reviewing', 'manual_resolution', 'awaiting_decision'].includes(latest.trip.status) || latest.versions.confirmation !== null) {
          throw new Error('当前阶段不能确认行程，请重新读取最新状态。')
        }
        if (!directLock && !await requireUnanimity(latest.trip, entry.epoch)) return null
        if (!isCurrent(entry.epoch)) return null
        const preview = validatePreview(await api.getConfirmationPreview(scope.tripId))
        if (!isCurrent(entry.epoch)) return null
        if (preview.requires_warning_acknowledgement) {
          if (!reviewWarnings) throw new Error('请先查看并明确接受当前行程的待核实提醒。')
          const acceptedKey = previewKey(preview)
          const accepted = await reviewWarnings({ ...preview, warnings: [...preview.warnings], cost_warnings: [...preview.cost_warnings] })
          if (!isCurrent(entry.epoch) || accepted !== true) return null
          const refreshed = await snapshot(entry.epoch)
          if (!refreshed || !isCurrent(entry.epoch)) return null
          if (!['reviewing', 'manual_resolution', 'awaiting_decision'].includes(refreshed.trip.status) || refreshed.versions.confirmation !== null) {
            throw new Error('行程状态已变化，请重新查看确认记录。')
          }
          if (!directLock && !await requireUnanimity(refreshed.trip, entry.epoch)) return null
          const latestPreview = validatePreview(await api.getConfirmationPreview(scope.tripId))
          if (!isCurrent(entry.epoch)) return null
          if (previewKey(latestPreview) !== acceptedKey) throw new Error('待核实提醒已更新，请重新查看并接受最新提示；本次没有提交确认。')
          reviewed = latestPreview
        }
        posted = true
        const saved = await api.confirm(scope.tripId, {
          plan_id: scope.planId, expected_manual_revision: scope.manualRevision,
          direct_lock: directLock, ...(directLock ? { acknowledged: true } : {}),
          ...(reviewed ? { acknowledged_warnings: true, warnings_token: reviewed.warnings_token } : {}),
        })
        if (!isCurrent(entry.epoch)) return null
        if (!validRecord(saved, directLock, reviewed)) throw new Error('确认响应与本次操作不匹配，请核对最新确认记录。')
        update({ result: saved, error: '' }, entry.epoch)
        return saved
      } catch (error) {
        if (!isCurrent(entry.epoch)) return null
        if (handleAccessError(error, entry.epoch)) return null
        const uncertain = posted && (!(error instanceof ApiError) || error.statusCode === undefined
          || error.statusCode === 408 || error.statusCode >= 500)
        if (uncertain) {
          try { return await reconcile(directLock, entry.epoch, reviewed) }
          catch (readError) {
            if (!handleAccessError(readError, entry.epoch)) update({ error: message(readError), result: null }, entry.epoch)
          }
        } else update({ error: message(error), result: null }, entry.epoch)
        return null
      } finally {
        if (operation === entry) {
          operation = null
          // Returning to the same scope must unlock the new view, without showing the old result.
          update({ busy: false }, lifecycle)
        }
      }
    })()
    return entry.promise
  }
  return {
    get state(): Readonly<ConfirmationSessionState> { return state },
    confirm,
    resume() {
      if (disposed) return
      active = true
      update({ busy: Boolean(operation) }, lifecycle)
    },
    pause() { active = false; lifecycle += 1 },
    dispose() { disposed = true; active = false; lifecycle += 1 },
  }
}
