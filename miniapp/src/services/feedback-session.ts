import type { FeedbackOverview, FeedbackPayload, FeedbackRecord } from '../types/feedback'
import { feedbackApi } from './modules/feedback'
import { ApiError } from './request'

interface FeedbackScope {
  tripId: string
  userId: string
  planId: string
  version: number
  organizer: boolean
}

export interface FeedbackSessionState {
  mine: FeedbackRecord | null
  overview: FeedbackOverview | null
  loaded: boolean
  refreshing: boolean
  busy: boolean
  error: string
  overviewError: string
}

interface Dependencies {
  api?: Pick<typeof feedbackApi, 'getMine' | 'getOverview' | 'submit'>
  allowedNodeIds?: readonly string[]
  onChange?: (state: Readonly<FeedbackSessionState>) => void
}

const object = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value)
const message = (error: unknown) => error instanceof Error ? error.message : '暂时无法读取反馈，请稍后重试。'

/** A single member and AI version. Other members' feedback is never persisted. */
export function createFeedbackSession(scope: FeedbackScope, dependencies: Dependencies = {}) {
  const api = dependencies.api || feedbackApi
  let state: FeedbackSessionState = {
    mine: null, overview: null, loaded: false, refreshing: false, busy: false, error: '', overviewError: '',
  }
  let active = false, disposed = false, blocked = false, stale = false, lifecycle = 0
  let uncertainCommand: FeedbackPayload | null = null
  let reading: { epoch: number; promise: Promise<void> } | null = null
  let mutation: { epoch: number; promise: Promise<FeedbackRecord | null> } | null = null

  const isCurrent = (epoch: number) => active && !disposed && epoch === lifecycle
  function update(patch: Partial<FeedbackSessionState>, epoch: number) {
    if (!isCurrent(epoch)) return
    state = { ...state, ...patch }
    dependencies.onChange?.(state)
  }

  function validRecord(value: unknown, own = false): value is FeedbackRecord {
    return object(value) && value.plan_id === scope.planId && value.version === scope.version
      && typeof value.user_id === 'string' && Boolean(value.user_id) && (!own || value.user_id === scope.userId)
      && (value.decision === 'accept' || value.decision === 'needs_changes')
      && (value.content === null || typeof value.content === 'string' && value.content.length <= 2000)
      && (value.decision !== 'needs_changes' || typeof value.content === 'string' && Boolean(value.content.trim()))
      && (value.node_id === null || typeof value.node_id === 'string')
      && typeof value.updated_at === 'string' && Boolean(value.updated_at)
  }

  function validOverview(value: unknown): value is FeedbackOverview {
    if (!object(value) || value.version !== scope.version || !Array.isArray(value.feedback)
      || !value.feedback.every((item) => validRecord(item)) || !Array.isArray(value.pending_member_ids)
      || !value.pending_member_ids.every((id) => typeof id === 'string' && Boolean(id))) return false
    const userIds = value.feedback.map((item) => item.user_id)
    return new Set(userIds).size === userIds.length && userIds.includes(scope.userId)
      && new Set(value.pending_member_ids).size === value.pending_member_ids.length
      && !value.pending_member_ids.some((id) => userIds.includes(id))
  }

  function accessError(error: unknown, epoch: number): boolean {
    if (!(error instanceof ApiError) || ![401, 403].includes(error.statusCode || 0)) return false
    if (isCurrent(epoch)) {
      blocked = true
      uncertainCommand = null
      update({ mine: null, overview: null, loaded: false, error: message(error), overviewError: '' }, epoch)
    }
    return true
  }

  function versionError(error: unknown, epoch: number): boolean {
    if (!(error instanceof ApiError) || ![404, 409].includes(error.statusCode || 0)) return false
    if (isCurrent(epoch)) {
      stale = true
      uncertainCommand = null
      update({ overview: null, error: '当前行程或反馈阶段已变化，请重新读取行程后再操作。', overviewError: '' }, epoch)
    }
    return true
  }

  async function readMine(epoch: number): Promise<FeedbackRecord | null> {
    const mine = await api.getMine(scope.tripId, scope.version)
    if (mine !== null && !validRecord(mine, true)) throw new Error('反馈响应与当前成员或行程版本不匹配，请重新读取行程。')
    if (isCurrent(epoch) && mine && uncertainCommand && samePayload(mine, uncertainCommand)) {
      uncertainCommand = null
      update({ error: '' }, epoch)
    }
    update({ mine, loaded: true, ...(!mine ? { overview: null, overviewError: '' } : {}) }, epoch)
    return mine
  }

  async function readOverview(epoch: number) {
    if (!isCurrent(epoch) || !scope.organizer || !state.mine) return
    try {
      const overview = await api.getOverview(scope.tripId, scope.version)
      if (!validOverview(overview)) throw new Error('成员反馈响应与当前行程版本不匹配，请重新读取。')
      update({ overview, overviewError: '' }, epoch)
    } catch (error) {
      if (!accessError(error, epoch)) update({ overview: null, overviewError: message(error) }, epoch)
    }
  }

  function refresh(): Promise<void> {
    if (!active || disposed) return Promise.resolve()
    if (reading?.epoch === lifecycle) return reading.promise
    if (mutation) {
      const epoch = lifecycle
      return mutation.promise.then(() => { if (isCurrent(epoch)) return refresh() })
    }
    const entry = { epoch: lifecycle, promise: Promise.resolve() }
    reading = entry
    update({ refreshing: true, busy: false }, entry.epoch)
    entry.promise = (async () => {
      try {
        const mine = await readMine(entry.epoch)
        if (!isCurrent(entry.epoch)) return
        blocked = false
        if (!stale && !uncertainCommand) update({ error: '' }, entry.epoch)
        if (mine && scope.organizer) await readOverview(entry.epoch)
      } catch (error) {
        if (!isCurrent(entry.epoch)) return
        if (!accessError(error, entry.epoch) && !versionError(error, entry.epoch)) {
          update({ loaded: false, overview: null, error: message(error) }, entry.epoch)
        }
      } finally {
        update({ refreshing: false }, entry.epoch)
        if (reading === entry) reading = null
      }
    })()
    return entry.promise
  }

  function normalize(payload: FeedbackPayload): FeedbackPayload | null {
    if (payload.plan_id !== scope.planId || !['accept', 'needs_changes'].includes(payload.decision)
      || !(payload.content === undefined || payload.content === null || typeof payload.content === 'string')
      || !(payload.node_id === undefined || payload.node_id === null || typeof payload.node_id === 'string')) return null
    const content = payload.content?.trim() || null
    const nodeId = payload.node_id || null
    if ((content?.length || 0) > 2000 || payload.decision === 'needs_changes' && !content
      || nodeId && dependencies.allowedNodeIds && !dependencies.allowedNodeIds.includes(nodeId)) return null
    return { plan_id: scope.planId, decision: payload.decision, content, node_id: nodeId }
  }

  function samePayload(record: FeedbackRecord, payload: FeedbackPayload) {
    return record.plan_id === payload.plan_id && record.decision === payload.decision
      && record.content === payload.content && record.node_id === payload.node_id
  }

  function submit(payload: FeedbackPayload): Promise<FeedbackRecord | null> {
    if (!active || disposed || blocked || mutation || reading?.epoch === lifecycle) return Promise.resolve(null)
    if (stale) { update({ error: '当前行程或反馈阶段已变化，请重新读取行程后再操作。' }, lifecycle); return Promise.resolve(null) }
    const command = normalize(payload)
    if (!state.loaded || !scope.tripId || !scope.userId || !scope.planId || !Number.isInteger(scope.version) || scope.version < 1 || scope.version > 3) {
      update({ error: '请先读取当前行程和自己的反馈，再提交。' }, lifecycle)
      return Promise.resolve(null)
    }
    if (!command) {
      update({ error: '请核对反馈版本与关联节点；修改意见须填写具体原因，最多 2000 字。' }, lifecycle)
      return Promise.resolve(null)
    }
    const entry = { epoch: lifecycle, promise: Promise.resolve<FeedbackRecord | null>(null) }
    mutation = entry
    uncertainCommand = null
    update({ busy: true, error: '' }, entry.epoch)
    entry.promise = (async () => {
      try {
        const saved = await api.submit(scope.tripId, command)
        if (!validRecord(saved, true) || !samePayload(saved, command)) throw new Error('提交响应与本次反馈不匹配，请核对保存结果。')
        if (!isCurrent(entry.epoch)) return null
        update({ mine: saved, loaded: true }, entry.epoch)
        if (scope.organizer) await readOverview(entry.epoch)
        return isCurrent(entry.epoch) && !blocked ? saved : null
      } catch (error) {
        if (!isCurrent(entry.epoch)) return null
        if (accessError(error, entry.epoch) || versionError(error, entry.epoch)) return null
        const uncertain = !(error instanceof ApiError) || error.statusCode === undefined
          || error.statusCode === 408 || error.statusCode >= 500
        if (uncertain) {
          uncertainCommand = command
          // This endpoint has no request id. Read back; never blindly overwrite another saved opinion.
          try {
            const recovered = await readMine(entry.epoch)
            if (!isCurrent(entry.epoch)) return null
            if (recovered && samePayload(recovered, command)) {
              update({ error: '' }, entry.epoch)
              if (scope.organizer) await readOverview(entry.epoch)
              return isCurrent(entry.epoch) && !blocked ? recovered : null
            }
          } catch (readError) {
            if (accessError(readError, entry.epoch) || versionError(readError, entry.epoch)) return null
          }
          update({ error: '暂时无法确认这次反馈是否已保存，请核对已提交内容后再重试。' }, entry.epoch)
        } else update({ error: message(error) }, entry.epoch)
        return null
      } finally {
        if (mutation === entry) mutation = null
        update({ busy: false }, entry.epoch)
      }
    })()
    return entry.promise
  }

  return {
    get state(): Readonly<FeedbackSessionState> { return state },
    refresh,
    submit,
    async resume(verifiedCurrentPlan?: { planId: string; version: number }) {
      if (disposed) return
      active = true
      // Only a fresh /plans response can establish that this scope is current again.
      // Reading /feedback/me?version=N merely establishes that the historical version exists.
      if (verifiedCurrentPlan?.planId === scope.planId && verifiedCurrentPlan.version === scope.version) stale = false
      update({ busy: Boolean(mutation), refreshing: false }, lifecycle)
      await refresh()
    },
    pause() { active = false; lifecycle += 1 },
    dispose() { disposed = true; active = false; lifecycle += 1 },
  }
}
