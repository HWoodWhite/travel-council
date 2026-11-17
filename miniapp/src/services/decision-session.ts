import type { ConsensusRequest, DecisionRecord, RunView } from '../types/business'
import { decisionApi } from './modules/decisions'
import { planApi } from './modules/plans'
import { API_BASE_URL, ApiError } from './request'

export interface PendingConsensus {
  decisionId: string
  payload: ConsensusRequest
}

export interface DecisionSessionState {
  decisions: DecisionRecord[]
  run: RunView | null
  pendingSubmission: PendingConsensus | null
  busy: boolean
  refreshing: boolean
  confirmingId: string | null
  error: string
  loaded: boolean
}

interface Scope { tripId: string; userId: string }
interface Dependencies {
  api?: Pick<typeof decisionApi, 'list' | 'submitConsensus' | 'confirm'> & Pick<typeof planApi, 'getRun'>
  storage?: { get(key: string): unknown; set(key: string, value: unknown): void; remove(key: string): void }
  onChange?: (state: Readonly<DecisionSessionState>) => void
  schedule?: (callback: () => void, delay: number) => unknown
  cancel?: (handle: unknown) => void
  createRequestId?: () => string
}

const activeRun = (run: RunView | null) => !!run && ['pending', 'running'].includes(run.status)
const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
const revision = (value: unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value >= 0
function validPending(value: unknown): value is PendingConsensus {
  if (!record(value) || typeof value.decisionId !== 'string' || !value.decisionId || !record(value.payload)) return false
  const payload = value.payload
  return typeof payload.request_id === 'string' && payload.request_id.length >= 8 && payload.request_id.length <= 80
    && revision(payload.expected_revision) && typeof payload.content === 'string'
    && !!payload.content.trim() && payload.content.length <= 2000
    && (payload.selected_option_index === undefined || payload.selected_option_index === null || revision(payload.selected_option_index))
}
function validDecision(value: unknown): value is DecisionRecord {
  return record(value) && typeof value.id === 'string' && !!value.id && typeof value.question === 'string'
    && Array.isArray(value.options) && value.options.every((option) => typeof option === 'string')
    && revision(value.revision) && ['pending', 'interpreting', 'interpreted', 'confirmed'].includes(String(value.status))
    && (value.content === null || typeof value.content === 'string')
    && (value.interpretation === null || typeof value.interpretation === 'string')
    && (value.target_version === undefined || typeof value.target_version === 'number' && [1, 2, 3].includes(value.target_version))
    && (value.option_effects === undefined || Array.isArray(value.option_effects) && value.option_effects.every(record)
      && (!value.option_effects.length || value.option_effects.length === value.options.length))
    && (value.selected_option_index === undefined || value.selected_option_index === null
      || revision(value.selected_option_index) && value.selected_option_index < value.options.length)
}
function validRun(value: unknown, tripId: string, decisionId?: string): value is RunView {
  return record(value) && typeof value.id === 'string' && !!value.id && value.trip_id === tripId
    && value.kind === 'interpret' && typeof value.target_version === 'number' && [1, 2, 3].includes(value.target_version)
    && typeof value.decision_id === 'string' && !!value.decision_id && (!decisionId || value.decision_id === decisionId)
    && ['pending', 'running', 'completed', 'failed', 'cancelled'].includes(String(value.status))
    && typeof value.provider === 'string' && typeof value.retry_count === 'number'
    && Array.isArray(value.validation_issues) && value.validation_issues.every((issue) => record(issue)
      && typeof issue.code === 'string' && typeof issue.message === 'string'
      && ['error', 'warning'].includes(String(issue.severity)) && (issue.node_id === null || typeof issue.node_id === 'string'))
    && (value.error === null || typeof value.error === 'string')
    && typeof value.created_at === 'string' && typeof value.updated_at === 'string'
}
const message = (error: unknown) => (error instanceof Error ? error.message : '暂时无法连接协商服务，请重新读取。')
  .replace('请使用新的 request_id 重试', '请重新提交协商结论')

/** The durable record holds only this organizer's consensus command / run receipt. */
export function createDecisionSession(scope: Scope, dependencies: Dependencies = {}) {
  const api = dependencies.api || { ...decisionApi, getRun: planApi.getRun }
  const storage = dependencies.storage || {
    get: (key: string) => uni.getStorageSync(key),
    set: (key: string, value: unknown) => uni.setStorageSync(key, value),
    remove: (key: string) => uni.removeStorageSync(key),
  }
  const schedule = dependencies.schedule || ((callback, delay) => setTimeout(callback, delay))
  const cancel = dependencies.cancel || ((handle) => clearTimeout(handle as ReturnType<typeof setTimeout>))
  const createRequestId = dependencies.createRequestId || (() => `consensus-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`)
  const key = `decisions-v1:${encodeURIComponent(API_BASE_URL)}:${encodeURIComponent(scope.userId)}:${encodeURIComponent(scope.tripId)}`
  let state: DecisionSessionState = {
    decisions: [], run: null, pendingSubmission: null, busy: false, refreshing: false, confirmingId: null, error: '', loaded: false,
  }
  let active = false, disposed = false, blocked = false
  let operationId: string | null = null
  let timer: unknown = null
  let needsListRefresh = false
  let mutation: Promise<RunView | DecisionRecord | null> | null = null
  let refreshPromise: Promise<void> | null = null

  function update(patch: Partial<DecisionSessionState>) {
    state = { ...state, ...patch }
    if (active && !disposed) dependencies.onChange?.(state)
  }
  function stopTimer() { if (timer !== null) cancel(timer); timer = null }
  function currentOperation(saved: unknown): string | null {
    return record(saved) && saved.version === 1 && typeof saved.operationId === 'string' ? saved.operationId : null
  }
  function superseded() {
    const latest = currentOperation(storage.get(key))
    return latest !== null && latest !== operationId
  }
  function stillOwned() {
    if (!superseded()) return true
    blocked = true; stopTimer()
    update({ error: '协商任务已在其他页面更新，请重新进入小队。' })
    return false
  }
  function remember(nextOperation = operationId) {
    try {
      if (!stillOwned()) return false
      storage.set(key, { version: 1, operationId: nextOperation, run: state.run, pendingSubmission: state.pendingSubmission })
      operationId = nextOperation
      return true
    } catch {
      update({ error: '无法保存本机协商记录，请检查存储后重试。' })
      return false
    }
  }
  function discard() {
    try { storage.remove(key) } catch { /* Reads will validate the record again. */ }
    operationId = null
    update({ run: null, pendingSubmission: null })
  }
  function restore() {
    try {
      const saved = storage.get(key)
      if (!saved) return
      if (record(saved) && saved.version === 1 && typeof saved.operationId === 'string'
        && (saved.run === null || validRun(saved.run, scope.tripId))
        && (saved.pendingSubmission === null || validPending(saved.pendingSubmission))
        && !(saved.run && saved.pendingSubmission)) {
        operationId = saved.operationId
        update({ run: saved.run as RunView | null, pendingSubmission: saved.pendingSubmission as PendingConsensus | null })
      } else discard()
    } catch { update({ error: '无法读取本机协商记录，请检查存储后重试。' }) }
  }
  restore()

  function queueRefresh() {
    stopTimer()
    if (!active || disposed || blocked || state.pendingSubmission) return
    if (activeRun(state.run) || needsListRefresh || state.decisions.some((item) => item.status === 'interpreting')) {
      timer = schedule(() => { timer = null; void refresh() }, 3000)
    }
  }
  function acceptRun(next: RunView, decisionId: string) {
    if (!validRun(next, scope.tripId, decisionId)) throw new Error('解读任务与当前协商事项不匹配，请重新读取。')
    const shown = state.decisions.find((item) => item.id === decisionId)
    if (shown?.target_version !== undefined && next.target_version !== shown.target_version) throw new Error('解读任务不属于当前版本的协商，请重新读取。')
    if (!stillOwned()) throw new Error('协商任务已在其他页面更新，请重新进入小队。')
    const saved = storage.get(key)
    if (record(saved) && validRun(saved.run, scope.tripId, decisionId) && saved.run.id === next.id
      && !activeRun(saved.run) && activeRun(next)) next = saved.run
    update({ run: next, pendingSubmission: null })
    needsListRefresh = !activeRun(next)
    remember()
  }
  async function readDecisions() {
    const decisions = await api.list(scope.tripId)
    if (!Array.isArray(decisions) || !decisions.every(validDecision)) throw new Error('协商事项响应不完整，请重新读取。')
    if (!stillOwned()) return false
    needsListRefresh = false
    update({ decisions, loaded: true })
    return true
  }
  function handleAccessError(error: unknown) {
    if (!(error instanceof ApiError) || ![401, 403, 404].includes(error.statusCode || 0)) return false
    blocked = true; stopTimer()
    update({ decisions: [], loaded: false })
    if (error.statusCode !== 401) discard()
    return true
  }
  async function recoverConflict(error: unknown) {
    if (error instanceof ApiError && error.statusCode === 409 && active && !disposed) {
      try { await readDecisions() } catch (readError) { handleAccessError(readError) }
    }
    update({ error: message(error) })
  }

  function refresh(): Promise<void> {
    if (disposed || !active) return Promise.resolve()
    if (refreshPromise) return refreshPromise
    if (mutation) return mutation.then(() => undefined)
    stopTimer(); blocked = false
    update({ refreshing: true })
    refreshPromise = (async () => {
      try {
        if (state.run) acceptRun(await api.getRun(scope.tripId, state.run.id), state.run.decision_id!)
        if (!blocked && await readDecisions()) update({ error: '' })
      } catch (error) {
        let obsolete = false
        try { obsolete = !stillOwned() } catch { /* Report the original request error. */ }
        if (!obsolete) handleAccessError(error)
        update({ error: message(error) })
      } finally { update({ refreshing: false }); queueRefresh() }
    })().finally(() => { refreshPromise = null })
    return refreshPromise
  }

  function submitPending(command: PendingConsensus): Promise<RunView | null> {
    stopTimer(); blocked = false
    update({ busy: true, run: null, pendingSubmission: command, error: '' })
    if (!remember(command.payload.request_id)) { update({ busy: false }); return Promise.resolve(null) }
    const result = (async () => {
      try {
        const run = await api.submitConsensus(scope.tripId, command.decisionId, command.payload)
        acceptRun(run, command.decisionId)
        if (active && !disposed) await readDecisions()
        return run
      } catch (error) {
        let obsolete = false
        try { obsolete = !stillOwned() } catch { /* Keep the uncertain command. */ }
        if (!obsolete) {
          const definite = error instanceof ApiError && error.statusCode !== undefined
            && error.statusCode >= 400 && error.statusCode < 500 && error.statusCode !== 408
          if (definite) { update({ pendingSubmission: null }); remember() }
          if (!handleAccessError(error)) await recoverConflict(error)
          else update({ error: message(error) })
        }
        return null
      } finally { update({ busy: false }); queueRefresh() }
    })().finally(() => { mutation = null })
    mutation = result
    return result
  }
  function submit(decisionId: string, content: string, expectedRevision: number, selectedOptionIndex?: number | null): Promise<RunView | null> {
    if (disposed || !active || mutation || refreshPromise) return Promise.resolve(null)
    if (state.pendingSubmission) {
      if (state.pendingSubmission.decisionId === decisionId) return submitPending(state.pendingSubmission)
      update({ error: '请先确认上次协商结论的提交结果。' }); return Promise.resolve(null)
    }
    if (blocked || activeRun(state.run) || state.decisions.some((item) => item.status === 'interpreting')) return Promise.resolve(null)
    const decision = state.decisions.find((item) => item.id === decisionId)
    if (!state.loaded || !decision || decision.revision !== expectedRevision || decision.status === 'confirmed') {
      update({ error: '协商记录已变化，请读取最新内容后再提交。' }); return Promise.resolve(null)
    }
    const requiresSelection = Boolean(decision.option_effects?.length)
    if (requiresSelection && (!revision(selectedOptionIndex) || selectedOptionIndex >= decision.options.length)) {
      update({ error: '请明确选择小队共同决定的选项，再提交结论。' }); return Promise.resolve(null)
    }
    const command = { decisionId, payload: { request_id: createRequestId(), expected_revision: expectedRevision, content: content.trim(),
      ...(requiresSelection ? { selected_option_index: selectedOptionIndex } : {}) } }
    if (!scope.tripId || !scope.userId || !validPending(command)) {
      update({ error: '请填写 1–2000 字的协商结论。' }); return Promise.resolve(null)
    }
    return submitPending(command)
  }

  function confirm(decisionId: string, expectedRevision: number): Promise<DecisionRecord | null> {
    if (disposed || !active || blocked || mutation || refreshPromise || state.pendingSubmission || activeRun(state.run)
      || state.decisions.some((item) => item.status === 'interpreting')) return Promise.resolve(null)
    const shown = state.decisions.find((item) => item.id === decisionId)
    if (!state.loaded || !shown || shown.revision !== expectedRevision || !shown.interpretation?.trim()
      || !['interpreted', 'confirmed'].includes(shown.status)) {
      update({ error: '请先查看最新的 AI 解读，再确认。' }); return Promise.resolve(null)
    }
    stopTimer()
    update({ confirmingId: decisionId, error: '' })
    const result = (async () => {
      try {
        const decision = await api.confirm(scope.tripId, decisionId, { expected_revision: expectedRevision, acknowledged: true })
        if (!validDecision(decision) || decision.id !== decisionId || decision.revision !== expectedRevision
          || decision.status !== 'confirmed' || decision.interpretation !== shown.interpretation
          || decision.selected_option_index !== shown.selected_option_index) {
          throw new Error('确认响应与已查看的解读不一致，请重新读取。')
        }
        if (!stillOwned()) return null
        update({ decisions: state.decisions.map((item) => item.id === decisionId ? decision : item) })
        return decision
      } catch (error) {
        let obsolete = false
        try { obsolete = !stillOwned() } catch { /* Preserve the original response error. */ }
        if (!obsolete) {
          if (!handleAccessError(error)) await recoverConflict(error)
          else update({ error: message(error) })
        }
        return null
      } finally { update({ confirmingId: null }); queueRefresh() }
    })().finally(() => { mutation = null })
    mutation = result
    return result
  }

  return {
    get state(): Readonly<DecisionSessionState> { return state },
    submit, confirm, refresh,
    async resume() {
      if (disposed) return
      active = true; blocked = false
      if (!mutation && !refreshPromise) restore()
      update({})
      if (mutation) { await mutation; return }
      if (state.pendingSubmission) await submitPending(state.pendingSubmission)
      else await refresh()
    },
    pause() { active = false; stopTimer() },
    dispose() { disposed = true; active = false; stopTimer() },
  }
}
