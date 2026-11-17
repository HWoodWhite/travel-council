import type { RunRequest, RunView } from '../types/business'
import { feedbackApi } from './modules/feedback'
import { decisionApi } from './modules/decisions'
import { planApi } from './modules/plans'
import { tripApi } from './modules/trips'
import { API_BASE_URL, ApiError } from './request'

export type RevisionCommand = RunRequest & { expected_version: 1 | 2; force: boolean }
export interface RevisionRunState {
  run: RunView | null
  pendingRequest: RevisionCommand | null
  busy: boolean
  refreshing: boolean
  error: string
}
interface Scope { tripId: string; userId: string }
interface Dependencies {
  api?: Pick<typeof planApi, 'revise' | 'getRun' | 'listVersions'> & {
    getTrip: typeof tripApi.get
    getMine: typeof feedbackApi.getMine
    getOverview: typeof feedbackApi.getOverview
    getDecisions: typeof decisionApi.list
  }
  storage?: { get(key: string): unknown; set(key: string, value: unknown): void; remove(key: string): void }
  onChange?: (state: Readonly<RevisionRunState>) => void
  schedule?: (callback: () => void, delay: number) => unknown
  cancel?: (handle: unknown) => void
  createRequestId?: () => string
}
const activeRun = (run: RunView | null) => !!run && ['pending', 'running'].includes(run.status)
const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
function validCommand(value: unknown): value is RevisionCommand {
  return record(value) && typeof value.request_id === 'string' && value.request_id.length >= 8 && value.request_id.length <= 80
    && [1, 2].includes(Number(value.expected_version)) && typeof value.expected_version === 'number' && typeof value.force === 'boolean'
}
function validRun(value: unknown, tripId: string, expectedVersion?: number): value is RunView {
  return record(value) && typeof value.id === 'string' && !!value.id && value.trip_id === tripId && value.kind === 'revise'
    && [2, 3].includes(Number(value.target_version)) && typeof value.target_version === 'number'
    && (expectedVersion === undefined || value.target_version === expectedVersion + 1)
    && ['pending', 'running', 'waiting_for_organizer', 'completed', 'failed', 'cancelled'].includes(String(value.status))
    && typeof value.provider === 'string' && typeof value.retry_count === 'number'
    && Array.isArray(value.validation_issues) && value.validation_issues.every((issue) => record(issue)
      && typeof issue.code === 'string' && typeof issue.message === 'string'
      && ['error', 'warning'].includes(String(issue.severity)) && (issue.node_id === null || typeof issue.node_id === 'string'))
    && (value.error === null || typeof value.error === 'string') && value.decision_id === null
    && typeof value.created_at === 'string' && typeof value.updated_at === 'string'
}
const message = (error: unknown) => (error instanceof Error ? error.message : '暂时无法确认修订结果，请重新读取。')
  .replace('请使用新的 request_id 重试', '请重新发起修订任务')

/** Only V2/V3 receipts and uncertain commands are persisted; feedback stays on the server. */
export function createRevisionRunSession(scope: Scope, dependencies: Dependencies = {}) {
  const api = dependencies.api || { ...planApi, getTrip: tripApi.get, getMine: feedbackApi.getMine, getOverview: feedbackApi.getOverview, getDecisions: decisionApi.list }
  const storage = dependencies.storage || {
    get: (key: string) => uni.getStorageSync(key),
    set: (key: string, value: unknown) => uni.setStorageSync(key, value),
    remove: (key: string) => uni.removeStorageSync(key),
  }
  const schedule = dependencies.schedule || ((callback, delay) => setTimeout(callback, delay))
  const cancel = dependencies.cancel || ((handle) => clearTimeout(handle as ReturnType<typeof setTimeout>))
  const createRequestId = dependencies.createRequestId || (() => `revise-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`)
  const key = `revision-v1:${encodeURIComponent(API_BASE_URL)}:${encodeURIComponent(scope.userId)}:${encodeURIComponent(scope.tripId)}`
  let state: RevisionRunState = { run: null, pendingRequest: null, busy: false, refreshing: false, error: '' }
  let active = false, disposed = false, blocked = false, visibilityRevision = 0
  let operationId: string | null = null
  let timer: unknown = null
  let submission: Promise<RunView | null> | null = null
  let starting: Promise<RunView | null> | null = null
  let refreshPromise: Promise<void> | null = null
  function update(patch: Partial<RevisionRunState>) {
    state = { ...state, ...patch }
    if (active && !disposed) dependencies.onChange?.(state)
  }
  function stopTimer() { if (timer !== null) cancel(timer); timer = null }
  function superseded() {
    const saved = storage.get(key)
    return record(saved) && saved.version === 1 && typeof saved.operationId === 'string' && saved.operationId !== operationId
  }
  function ownsRecord() {
    if (!superseded()) return true
    blocked = true; stopTimer(); update({ error: '修订任务已在其他页面更新，请重新进入行程。' })
    return false
  }
  function remember(nextOperation = operationId) {
    try {
      if (!ownsRecord()) return false
      storage.set(key, { version: 1, operationId: nextOperation, run: state.run, pendingRequest: state.pendingRequest })
      operationId = nextOperation
      return true
    } catch { update({ error: '无法保存本机修订记录，请检查存储后重试。' }); return false }
  }
  function discard() {
    try { storage.remove(key) } catch { /* Future reads validate stored scope. */ }
    operationId = null; update({ run: null, pendingRequest: null })
  }
  function restore() {
    try {
      const saved = storage.get(key)
      if (!saved) return
      if (record(saved) && saved.version === 1 && typeof saved.operationId === 'string'
        && (saved.run === null || validRun(saved.run, scope.tripId))
        && (saved.pendingRequest === null || validCommand(saved.pendingRequest)) && !(saved.run && saved.pendingRequest)) {
        operationId = saved.operationId
        update({ run: saved.run as RunView | null, pendingRequest: saved.pendingRequest as RevisionCommand | null })
      } else discard()
    } catch { update({ error: '无法读取本机修订记录，请检查存储后重试。' }) }
  }
  restore()
  function queueRefresh() {
    stopTimer()
    if (active && !disposed && !blocked && activeRun(state.run)) timer = schedule(() => { timer = null; void refresh() }, 3000)
  }
  function acceptRun(run: RunView, expectedVersion: number) {
    if (!validRun(run, scope.tripId, expectedVersion)) throw new Error('修订任务与当前旅行或版本不匹配，请重新读取。')
    if (!ownsRecord()) throw new Error('修订任务已在其他页面更新，请重新进入行程。')
    const saved = storage.get(key)
    if (record(saved) && validRun(saved.run, scope.tripId, expectedVersion) && saved.run.id === run.id
      && !activeRun(saved.run) && activeRun(run)) run = saved.run
    update({ run, pendingRequest: null, error: '' }); remember()
  }
  function accessError(error: unknown) {
    if (!(error instanceof ApiError) || ![401, 403, 404].includes(error.statusCode || 0)) return
    blocked = true; stopTimer()
    if (error.statusCode !== 401) discard()
  }
  function post(command: RevisionCommand): Promise<RunView | null> {
    stopTimer(); blocked = false
    update({ busy: true, run: null, pendingRequest: command, error: '' })
    if (!remember(command.request_id)) { update({ busy: false }); return Promise.resolve(null) }
    submission = (async () => {
      try {
        const run = await api.revise(scope.tripId, command)
        acceptRun(run, command.expected_version)
        return run
      } catch (error) {
        let outdated = false
        try { outdated = !ownsRecord() } catch { /* Preserve uncertain command if storage fails. */ }
        if (!outdated) {
          const definite = error instanceof ApiError && error.statusCode !== undefined
            && error.statusCode >= 400 && error.statusCode < 500 && error.statusCode !== 408
          if (definite) { update({ pendingRequest: null }); remember() }
          accessError(error)
          update({ error: message(error) })
        }
        return null
      } finally { update({ busy: false }); queueRefresh() }
    })().finally(() => { submission = null })
    return submission
  }
  function start(expectedVersion: number, force = false): Promise<RunView | null> {
    if (disposed || !active) return Promise.resolve(null)
    if (refreshPromise) {
      const epoch = visibilityRevision
      return refreshPromise.then(() => active && !disposed && visibilityRevision === epoch ? start(expectedVersion, force) : null)
    }
    if (starting) return starting
    if (submission) return submission
    if (state.pendingRequest) return post(state.pendingRequest)
    if (activeRun(state.run)) return Promise.resolve(state.run)
    if (![1, 2].includes(expectedVersion)) { update({ error: '最多生成 V3，请协商处理当前版本。' }); return Promise.resolve(null) }
    if (state.run?.status === 'completed' && state.run.target_version > expectedVersion) return Promise.resolve(state.run)
    const epoch = visibilityRevision
    stopTimer(); update({ busy: true, error: '' })
    starting = (async () => {
      try {
        const [trip, versions, own] = await Promise.all([
          api.getTrip(scope.tripId), api.listVersions(scope.tripId), api.getMine(scope.tripId, expectedVersion),
        ])
        if (!active || disposed || visibilityRevision !== epoch) return null
        if (!ownsRecord()) return null
        if (trip.organizer_id !== scope.userId || !trip.members.some((member) => member.id === scope.userId)) throw new Error('只有本次旅行的发起人可以生成修订版本。')
        if (trip.status !== 'awaiting_decision') throw new Error('请先组织本版讨论、提交共同结论并确认解读，再继续生成。')
        if (versions.versions.length !== expectedVersion) throw new Error('行程版本已更新，请先查看并反馈新版本。')
        const current = versions.versions.find((item) => item.version === expectedVersion)
        if (!own || own.user_id !== scope.userId || own.version !== expectedVersion || own.plan_id !== current?.plan_id) throw new Error('请先提交自己对当前版本的反馈，再查看成员意见。')
        const overview = await api.getOverview(scope.tripId, expectedVersion)
        if (!active || disposed || visibilityRevision !== epoch || !ownsRecord()) return null
        if (overview.version !== expectedVersion || overview.feedback.some((item) => item.version !== expectedVersion || item.plan_id !== current.plan_id)) throw new Error('成员反馈与当前版本不匹配，请重新读取。')
        if (!overview.feedback.some((item) => item.decision === 'needs_changes')) throw new Error('当前没有需要修改的反馈。')
        if (!force && overview.pending_member_ids.length) throw new Error('仍有成员未反馈，请等待或明确确认跳过后再生成。')
        const decisions = await api.getDecisions(scope.tripId)
        if (!active || disposed || visibilityRevision !== epoch || !ownsRecord()) return null
        if (!Array.isArray(decisions) || !decisions.length
          || !decisions.some((item) => item.kind === 'revision' && item.target_version === expectedVersion + 1)
          || decisions.some((item) => item.target_version !== expectedVersion + 1 || item.status !== 'confirmed')) {
          throw new Error('请先查看并确认本次修订的全部协商解读，旧版本结论不能用于新版本。')
        }
        return await post({ request_id: createRequestId(), expected_version: expectedVersion as 1 | 2, force })
      } catch (error) {
        let outdated = false
        try { outdated = !ownsRecord() } catch { /* Preserve the original verification error. */ }
        if (!outdated) { accessError(error); update({ error: message(error) }) }
        return null
      } finally { update({ busy: false }) }
    })().finally(() => { starting = null })
    return starting
  }
  function refresh(): Promise<void> {
    if (disposed || !active) return Promise.resolve()
    if (starting) return starting.then(() => undefined)
    if (refreshPromise) return refreshPromise
    if (submission) return submission.then(() => undefined)
    if (!state.run) return Promise.resolve()
    const run = state.run
    stopTimer(); blocked = false; update({ refreshing: true })
    refreshPromise = (async () => {
      try { acceptRun(await api.getRun(scope.tripId, run.id), run.target_version - 1) }
      catch (error) {
        let outdated = false
        try { outdated = !ownsRecord() } catch { /* Report original request error. */ }
        if (!outdated) { accessError(error); update({ error: message(error) }) }
      } finally { update({ refreshing: false }); queueRefresh() }
    })().finally(() => { refreshPromise = null })
    return refreshPromise
  }
  return {
    get state(): Readonly<RevisionRunState> { return state },
    start, refresh,
    async resume() {
      if (disposed) return
      active = true; blocked = false
      if (starting) { await starting; return }
      if (!submission && !refreshPromise) restore()
      update({})
      if (submission) { await submission; return }
      if (state.pendingRequest) await post(state.pendingRequest)
      else if (state.run) await refresh()
    },
    pause() { active = false; visibilityRevision += 1; stopTimer() },
    dispose() { disposed = true; active = false; visibilityRevision += 1; stopTimer() },
  }
}
