import type { RunRequest, RunView } from '../types/business'
import { planApi } from './modules/plans'
import { decisionApi } from './modules/decisions'
import { API_BASE_URL, ApiError } from './request'

export interface PlanningRunState {
  run: RunView | null
  pendingRequest: RunRequest | null
  busy: boolean
  refreshing: boolean
  error: string
}

interface PlanningScope {
  tripId: string
  userId: string
}

interface PlanningStorage {
  get(key: string): unknown
  set(key: string, value: unknown): void
  remove(key: string): void
}

interface PlanningDependencies {
  api?: Pick<typeof planApi, 'startRun' | 'getRun' | 'listVersions'>
  decisions?: Pick<typeof decisionApi, 'list'>
  storage?: PlanningStorage
  onChange?: (state: Readonly<PlanningRunState>) => void
  schedule?: (callback: () => void, delay: number) => unknown
  cancel?: (handle: unknown) => void
  createRequestId?: () => string
}

const activeStatuses = new Set(['pending', 'running'])
const statuses = new Set(['pending', 'running', 'completed', 'failed', 'cancelled', 'waiting_for_organizer'])

export function isPlanningRunActive(run: RunView | null): boolean {
  return !!run && activeStatuses.has(run.status)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function validCommand(value: unknown): value is RunRequest {
  return isRecord(value) && typeof value.request_id === 'string'
    && value.request_id.length >= 8 && value.request_id.length <= 80
    && value.expected_version === 0 && typeof value.force === 'boolean'
    && (value.expected_member_submissions === undefined || isRecord(value.expected_member_submissions)
      && Object.values(value.expected_member_submissions).every((submitted) => typeof submitted === 'boolean'))
}

function validRun(value: unknown, tripId: string): value is RunView {
  return isRecord(value) && typeof value.id === 'string' && !!value.id
    && value.trip_id === tripId && value.kind === 'generate' && value.target_version === 1
    && typeof value.status === 'string' && statuses.has(value.status)
    && typeof value.provider === 'string' && typeof value.retry_count === 'number'
    && Array.isArray(value.validation_issues)
    && value.validation_issues.every((issue) => isRecord(issue) && typeof issue.code === 'string'
      && (issue.severity === 'error' || issue.severity === 'warning') && typeof issue.message === 'string'
      && (issue.node_id === null || typeof issue.node_id === 'string'))
    && (value.error === null || typeof value.error === 'string')
    && (value.decision_id === null || typeof value.decision_id === 'string')
    && typeof value.created_at === 'string' && typeof value.updated_at === 'string'
}

/** V1 only. Never stores private preferences, plans, tokens, or decision text. */
export function createPlanningRunSession(scope: PlanningScope, dependencies: PlanningDependencies = {}) {
  const api = dependencies.api || planApi
  const decisions = dependencies.decisions || decisionApi
  const storage = dependencies.storage || {
    get: (key: string) => uni.getStorageSync(key),
    set: (key: string, value: unknown) => uni.setStorageSync(key, value),
    remove: (key: string) => uni.removeStorageSync(key),
  }
  const schedule = dependencies.schedule || ((callback, delay) => setTimeout(callback, delay))
  const cancel = dependencies.cancel || ((handle) => clearTimeout(handle as ReturnType<typeof setTimeout>))
  const createRequestId = dependencies.createRequestId || (() =>
    `planning-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`)
  const key = `planning-v1:${encodeURIComponent(API_BASE_URL)}:${encodeURIComponent(scope.userId)}:${encodeURIComponent(scope.tripId)}`
  let state: PlanningRunState = { run: null, pendingRequest: null, busy: false, refreshing: false, error: '' }
  let active = false
  let visibilityRevision = 0
  let disposed = false
  let timer: unknown = null
  let submission: Promise<RunView | null> | null = null
  let continuation: Promise<RunView | null> | null = null
  let refreshPromise: Promise<void> | null = null
  let blocked = false
  let operationId: string | null = null

  function update(patch: Partial<PlanningRunState>) {
    state = { ...state, ...patch }
    if (!disposed && active) dependencies.onChange?.(state)
  }

  function stopTimer() {
    if (timer !== null) cancel(timer)
    timer = null
  }

  function currentOperation(value: unknown): string | null {
    if (!isRecord(value) || value.version !== 1) return null
    if (typeof value.operationId === 'string') return value.operationId
    if (validCommand(value.pendingRequest)) return value.pendingRequest.request_id
    if (validRun(value.run, scope.tripId)) return value.run.id
    return null
  }

  function superseded(): boolean {
    const latest = currentOperation(storage.get(key))
    return latest !== null && latest !== operationId
  }

  function remember(nextOperation = operationId): boolean {
    try {
      if (superseded()) {
        blocked = true
        stopTimer()
        update({ error: '任务已在其他页面更新，请重新进入小队查看。' })
        return false
      }
      storage.set(key, { version: 1, operationId: nextOperation, run: state.run, pendingRequest: state.pendingRequest })
      operationId = nextOperation
      return true
    } catch {
      update({ error: '无法保存本机任务记录，请检查存储后重试。' })
      return false
    }
  }

  function discard() {
    try { storage.remove(key) } catch { /* A future read still validates the record. */ }
    update({ run: null, pendingRequest: null })
    operationId = null
  }

  function restore() {
    try {
      const saved = storage.get(key)
      if (isRecord(saved) && saved.version === 1) {
        const run = saved.run === null || validRun(saved.run, scope.tripId) ? saved.run : undefined
        const command = saved.pendingRequest === null || validCommand(saved.pendingRequest) ? saved.pendingRequest : undefined
        if (run !== undefined && command !== undefined && !(run && command)) {
          operationId = currentOperation(saved)
          update({ run, pendingRequest: command })
        } else discard()
      } else if (saved) discard()
    } catch {
      update({ error: '无法读取本机任务记录，请检查存储后重试。' })
    }
  }
  restore()

  function queueRefresh() {
    stopTimer()
    if (!active || disposed || blocked || !isPlanningRunActive(state.run)) return
    timer = schedule(() => { timer = null; void refresh() }, 3000)
  }

  function acceptRun(run: RunView) {
    if (!validRun(run, scope.tripId)) throw new Error('任务响应与当前旅行不匹配，请刷新小队。')
    if (superseded()) {
      blocked = true
      stopTimer()
      throw new Error('任务已在其他页面更新，请重新进入小队查看。')
    }
    const latest = storage.get(key)
    if (isRecord(latest) && validRun(latest.run, scope.tripId) && latest.run.id === run.id
      && !isPlanningRunActive(latest.run) && isPlanningRunActive(run)) run = latest.run
    update({ run, pendingRequest: null, error: '' })
    remember()
  }

  function startCommand(force = false, expectedMemberSubmissions?: RunRequest['expected_member_submissions'], afterDecisions = false): Promise<RunView | null> {
    if (disposed) return Promise.resolve(null)
    if (submission) return submission
    if (refreshPromise) return Promise.resolve(null)
    if (isPlanningRunActive(state.run)) return Promise.resolve(state.run)
    // Decisions and completed V1 cannot be resumed by silently starting a new V1.
    if (state.run?.status === 'completed' || (state.run?.status === 'waiting_for_organizer' && !afterDecisions)) return Promise.resolve(state.run)
    const command = state.pendingRequest || {
      request_id: createRequestId(), expected_version: 0, force,
      ...(expectedMemberSubmissions && { expected_member_submissions: { ...expectedMemberSubmissions } }),
    }
    if (!validCommand(command) || !scope.tripId || !scope.userId) {
      update({ error: '请先登录并确认当前旅行后再生成。' })
      return Promise.resolve(null)
    }
    stopTimer()
    blocked = false
    update({ run: null, pendingRequest: command, busy: true, error: '' })
    // Durable BEFORE POST: a lost response can safely replay this exact command.
    if (!remember(command.request_id)) { update({ busy: false }); return Promise.resolve(null) }
    submission = (async () => {
      try {
        const run = await api.startRun(scope.tripId, command)
        acceptRun(run)
        return run
      } catch (error) {
        // A network error/5xx does not prove the command was not accepted.
        const definiteRejection = error instanceof ApiError && error.statusCode !== undefined
          && error.statusCode >= 400 && error.statusCode < 500 && error.statusCode !== 408
        if (definiteRejection) { update({ pendingRequest: null }); remember() }
        update({ error: error instanceof Error ? error.message : '暂时无法确认提交结果，请重试同一次提交。' })
        return null
      } finally {
        update({ busy: false })
        queueRefresh()
      }
    })().finally(() => { submission = null })
    return submission
  }

  function start(force = false, expectedMemberSubmissions?: RunRequest['expected_member_submissions']): Promise<RunView | null> {
    return continuation || startCommand(force, expectedMemberSubmissions)
  }

  function continueAfterDecisions(force = false, expectedMemberSubmissions?: RunRequest['expected_member_submissions']): Promise<RunView | null> {
    if (disposed || !active || refreshPromise) return Promise.resolve(null)
    if (continuation) return continuation
    if (submission) return submission
    if (state.pendingRequest) return startCommand(force, expectedMemberSubmissions)
    if (isPlanningRunActive(state.run) || state.run?.status === 'completed') return Promise.resolve(null)
    stopTimer()
    update({ busy: true, error: '' })
    const requestedVisibility = visibilityRevision
    continuation = (async () => {
      try {
        const [latestDecisions, versions] = await Promise.all([
          decisions.list(scope.tripId), api.listVersions(scope.tripId),
        ])
        // This verification must never turn a click on a hidden/obsolete page into a POST.
        if (!active || disposed || visibilityRevision !== requestedVisibility) return null
        if (superseded()) throw new Error('任务已在其他页面更新，请重新进入小队查看。')
        if (versions.versions.length) throw new Error('第一版行程已经发布，请刷新后查看。')
        if (!latestDecisions.length || latestDecisions.some((decision) => decision.status !== 'confirmed')) {
          throw new Error('请先查看并确认全部协商解读，再继续生成。')
        }
        return await startCommand(force, expectedMemberSubmissions, true)
      } catch (error) {
        update({ error: error instanceof Error ? error.message : '暂时无法确认协商状态，请刷新后重试。' })
        return null
      } finally { update({ busy: false }) }
    })().finally(() => { continuation = null })
    return continuation
  }

  function refresh(): Promise<void> {
    if (disposed) return Promise.resolve()
    if (continuation) return continuation.then(() => undefined)
    if (refreshPromise) return refreshPromise
    if (submission) return submission.then(() => undefined)
    if (!state.run) return Promise.resolve()
    stopTimer()
    blocked = false
    const runId = state.run.id
    update({ refreshing: true })
    refreshPromise = (async () => {
      try {
        acceptRun(await api.getRun(scope.tripId, runId))
      } catch (error) {
        let outdated = false
        try { outdated = superseded() } catch { /* Preserve the original request error. */ }
        if (outdated) {
          blocked = true
          stopTimer()
        } else if (error instanceof ApiError && [401, 403, 404].includes(error.statusCode || 0)) {
          blocked = true
          if (error.statusCode !== 401) discard()
        }
        update({ error: error instanceof Error ? error.message : '暂时无法获取进度，稍后重新连接。' })
      } finally {
        update({ refreshing: false })
        queueRefresh()
      }
    })().finally(() => { refreshPromise = null })
    return refreshPromise
  }

  return {
    get state(): Readonly<PlanningRunState> { return state },
    start,
    continueAfterDecisions,
    refresh,
    async resume() {
      if (disposed) return
      active = true
      blocked = false
      if (continuation) { await continuation; return }
      if (!submission && !refreshPromise) restore()
      update({})
      if (state.pendingRequest) await start()
      else if (state.run) await refresh()
    },
    pause() { active = false; visibilityRevision += 1; stopTimer() },
    dispose() { disposed = true; active = false; visibilityRevision += 1; stopTimer() },
  }
}
