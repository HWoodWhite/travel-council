import type { ApiValidationIssue, ValidationIssue } from '../types/api'
import type { ManualUpdateResponse, VersionOverview } from '../types/business'
import type { Plan, PlanDay, PlanResponse } from '../types/plan'
import type { Trip } from '../types/trip'
import { planApi } from './modules/plans'
import { tripApi } from './modules/trips'
import { ensureLogin, getCachedUser } from './modules/auth'
import { clonePlan, validateManualPlan } from './manual-plan-draft'
import { validateVersionOverview } from './plan-history'
import { isTripActive } from './planning-status'
import { ApiError, AUTH_TOKEN_KEY } from './request'

interface Scope { tripId: string; userId: string }
interface Snapshot { trip: Trip; current: PlanResponse; versions: VersionOverview; authSession: string | null }
interface PendingSave { plan: Plan; base: Plan; revision: number }
export interface ManualPlanSessionState {
  trip: Trip | null
  base: Plan | null
  draft: Plan | null
  manualRevision: number | null
  loaded: boolean
  refreshing: boolean
  busy: boolean
  dirty: boolean
  error: string
  issues: ApiValidationIssue[]
  conflict: boolean
  uncertain: boolean
  authRequired: boolean
}
interface Dependencies {
  authenticate?: () => Promise<{ id: string }>
  sessionKey?: () => string | null
  api?: Pick<typeof planApi, 'getCurrent' | 'listVersions' | 'updateCurrent'> & { getTrip: typeof tripApi.get }
  onChange?: (state: Readonly<ManualPlanSessionState>) => void
}
const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
const message = (error: unknown) => error instanceof Error ? error.message : '暂时无法保存行程，请重新核对后再操作。'

// Unlike JSON equality, this preserves an invalid number while a cost input is being edited.
function equal(left: unknown, right: unknown): boolean {
  if (Object.is(left, right)) return true
  if (Array.isArray(left) || Array.isArray(right)) return Array.isArray(left) && Array.isArray(right)
    && left.length === right.length && left.every((value, index) => equal(value, right[index]))
  if (!object(left) || !object(right)) return false
  const keys = Object.keys(left)
  return keys.length === Object.keys(right).length && keys.every((key) => key in right && equal(left[key], right[key]))
}
function editablePlan(plan: Plan) {
  const { warnings, cost_status, budget_status, cost_warnings, estimated_cost_per_member, transport_cost_per_member,
    days, ...fields } = plan as Plan & { cost_warnings?: string[] }
  return { ...fields, days: days.map(({ transfers, nodes, ...day }) => ({ ...day,
    nodes: nodes.map(({ cost_status, location_status, ...node }) => node),
  })) }
}

function schedule(day: PlanDay) {
  return day.nodes.map((node) => [node.id, node.type, node.poi_id, node.start_time, node.end_time, node.city, node.title])
}

function matchesRoundedAmount(actual: number, amount: number): boolean {
  // Server amounts are rounded to cents. Allow either rounding at an exact half cent.
  const precision = Number.EPSILON * Math.max(1, Math.abs(amount))
  return Number.isFinite(actual) && Number.isFinite(amount) && actual >= 0 && actual === Number(actual.toFixed(2))
    && Math.abs(actual - amount) <= 0.005 + precision
}

function sameSavedPlan(saved: Plan, { plan: candidate, base }: PendingSave): boolean {
  if (!Array.isArray(saved.warnings) || !saved.warnings.every((warning) => typeof warning === 'string')
    || !equal(editablePlan(saved), editablePlan(candidate))) return false

  // The server keeps exactly the old transfers for an unchanged schedule and clears changed days.
  const expectedTransfers = candidate.days.map((day) => {
    const old = base.days.find((previous) => previous.day === day.day)
    return old && equal(schedule(old), schedule(day)) ? old.transfers ?? [] : []
  })
  if (!equal(saved.days.map((day) => day.transfers ?? []), expectedTransfers)) return false
  const oldTransfers = base.days.flatMap((day) => day.transfers ?? [])
  const retainedTransfers = expectedTransfers.flat()
  const fare = (transfers: typeof oldTransfers) => transfers.reduce((total, transfer) => total
    + (transfer.options.find((option) => option.mode === transfer.selected_mode)?.reference_cost_per_member_cny ?? 0), 0)
  const retainedFare = fare(retainedTransfers)
  if (saved.transport_cost_per_member !== undefined && !matchesRoundedAmount(saved.transport_cost_per_member, retainedFare)) return false
  const expectedTotal = candidate.estimated_cost_per_member
    - (base.transport_cost_per_member ?? fare(oldTransfers)) + (saved.transport_cost_per_member ?? retainedFare)
  const totalMatches = oldTransfers.length > 0 ? matchesRoundedAmount(saved.estimated_cost_per_member, expectedTotal)
    : saved.estimated_cost_per_member === candidate.estimated_cost_per_member
  if (!totalMatches) return false

  // The server regenerates cost warnings and refreshes route warnings when routes are removed.
  const routesChanged = retainedTransfers.length !== oldTransfers.length
  return candidate.warnings.every((warning) => saved.warnings.includes(warning)
    || routesChanged && warning.startsWith('待核实｜行程交通：')
    || /cost_unverified/i.test(warning)
    || /费用|票价|门票|价格|金额/.test(warning) && /待核实|未核实|未知|未验证|不完整|未提供|缺少|缺失/.test(warning))
}
function validIssue(value: unknown): value is ValidationIssue {
  return object(value) && typeof value.code === 'string' && typeof value.message === 'string'
    && ['error', 'warning'].includes(String(value.severity)) && (value.node_id === null || typeof value.node_id === 'string')
}

/** Editable draft stays in this member/trip scope; saves never retry an uncertain PUT automatically. */
export function createManualPlanSession(scope: Scope, dependencies: Dependencies = {}) {
  const api = dependencies.api || { ...planApi, getTrip: tripApi.get }
  const authenticate = dependencies.authenticate || ensureLogin
  const sessionKey = dependencies.sessionKey || (dependencies.authenticate ? () => null
    : () => {
      const token = uni.getStorageSync(AUTH_TOKEN_KEY), userId = getCachedUser()?.id
      if (!token || !userId) throw new ApiError('登录状态需要重新验证。', { statusCode: 401 })
      if (userId !== scope.userId) throw new ApiError('登录成员已变化，已清除原成员的编辑草稿。', { statusCode: 403 })
      return JSON.stringify([token, userId])
    })
  function requireSameSession(expected: string | null) {
    if (sessionKey() !== expected) throw new ApiError('登录状态已变化，请重新读取。', { code: 'auth_session_changed' })
  }
  let state: ManualPlanSessionState = {
    trip: null, base: null, draft: null, manualRevision: null, loaded: false, refreshing: false,
    busy: false, dirty: false, error: '', issues: [], conflict: false, uncertain: false, authRequired: false,
  }
  let active = false, disposed = false, lifecycle = 0
  let reading: { epoch: number; promise: Promise<void> } | null = null
  let mutation: { epoch: number; promise: Promise<ManualUpdateResponse | null> } | null = null
  let pendingSave: PendingSave | null = null
  let deferredFailure: ApiError | null = null
  const isCurrent = (epoch: number) => active && !disposed && lifecycle === epoch
  function update(patch: Partial<ManualPlanSessionState>, epoch: number) {
    if (!isCurrent(epoch)) return
    state = { ...state, ...patch }
    dependencies.onChange?.(state)
  }
  function clearEditor(error: string, epoch: number) {
    if (!isCurrent(epoch)) return
    pendingSave = null
    deferredFailure = null
    update({ trip: null, base: null, draft: null, manualRevision: null, loaded: false,
      dirty: false, conflict: false, uncertain: false, authRequired: false, issues: [], error }, epoch)
  }
  function handleAccessError(error: unknown, epoch: number): boolean {
    if (error instanceof ApiError && (error.statusCode === 401 || error.code === 'auth_session_changed')) {
      update({ loaded: false, authRequired: true, uncertain: Boolean(pendingSave) && state.uncertain,
        error: '登录状态需要重新验证。未保存的修改仍保留在本页，请重新读取；身份和编辑权限确认前不能继续编辑或保存。' }, epoch)
      return true
    }
    if (!(error instanceof ApiError) || !([403, 404].includes(error.statusCode || 0)
      || error.code === 'manual_edit_not_available')) return false
    clearEditor(message(error), epoch)
    return true
  }
  function applyDeferredFailure(epoch: number): boolean {
    if (!deferredFailure || !isCurrent(epoch)) return false
    const error = deferredFailure
    deferredFailure = null
    if (handleAccessError(error, epoch)) return true
    update({ uncertain: false, ...(error.statusCode === 409 ? { conflict: true } : {}),
      error: message(error), issues: error.issues }, epoch)
    return false
  }
  function validateSnapshot(trip: Trip, current: PlanResponse, versions: VersionOverview) {
    if (trip.id !== scope.tripId || trip.organizer_id !== scope.userId
      || !Array.isArray(trip.members) || !trip.members.some((member) => member.id === scope.userId)) {
      throw new ApiError('只有本次旅行的发起人可以手工编辑行程。', { statusCode: 403 })
    }
    if (trip.status !== 'confirmed' || !isTripActive(trip)) throw new ApiError('仅尚未结束、已确认的当前行程可以手工编辑。', { code: 'manual_edit_not_available' })
    if (!validateVersionOverview(versions)) throw new Error('行程版本信息不完整，请重新读取。')
    const latest = versions.versions[versions.versions.length - 1]
    if (current.trip_id !== scope.tripId || current.plan?.trip_id !== scope.tripId
      || current.plan.version !== current.version || latest?.plan_id !== current.plan.id
      || latest.version !== current.version || trip.current_version !== current.version
      || !Number.isInteger(current.manual_revision) || current.manual_revision < 0
      || current.manual_revision !== versions.manual_revision
      || !versions.confirmation || versions.confirmation.plan_id !== current.plan.id
      || versions.confirmation.user_id !== scope.userId
      || !Array.isArray(current.plan.days) || !Array.isArray(current.plan.warnings)
      || !current.plan.days.every((day) => Array.isArray(day.nodes) && day.nodes.every((node) => Array.isArray(node.inspirations)))) {
      throw new Error('当前行程与版本信息正在变化，请重新读取后再编辑。')
    }
  }
  async function snapshot(epoch: number): Promise<Snapshot | null> {
    const user = await authenticate()
    if (!isCurrent(epoch)) return null
    if (user.id !== scope.userId) throw new ApiError('登录成员已变化，已清除原成员的编辑草稿。', { statusCode: 403 })
    const verifiedSession = sessionKey()
    const [trip, current, versions] = await Promise.all([
      api.getTrip(scope.tripId), api.getCurrent(scope.tripId), api.listVersions(scope.tripId),
    ])
    if (!isCurrent(epoch)) return null
    requireSameSession(verifiedSession)
    validateSnapshot(trip, current, versions)
    return { trip, current, versions, authSession: verifiedSession }
  }
  function validSaved(response: ManualUpdateResponse, pending: PendingSave) {
    return response.manual_revision === pending.revision + 1 && response.confirmation_applies_to_original === true
      && Array.isArray(response.validation_issues) && response.validation_issues.every(validIssue)
      && response.validation_issues.every((issue) => issue.severity !== 'error')
      && sameSavedPlan(response.plan, pending)
  }
  function applySaved(response: ManualUpdateResponse, epoch: number) {
    if (!isCurrent(epoch)) return
    pendingSave = null
    deferredFailure = null
    update({ base: clonePlan(response.plan), draft: clonePlan(response.plan), manualRevision: response.manual_revision,
      loaded: true, dirty: false, conflict: false, uncertain: false, authRequired: false, error: '', issues: response.validation_issues }, epoch)
  }
  function acceptSnapshot(latest: Snapshot, epoch: number) {
    if (!isCurrent(epoch)) return
    requireSameSession(latest.authSession)
    const { trip, current } = latest
    if (state.authRequired) update({ authRequired: false, error: '' }, epoch)
    if (pendingSave) {
      if (current.manual_revision === pendingSave.revision + 1 && sameSavedPlan(current.plan, pendingSave)) {
        applySaved({ plan: current.plan, manual_revision: current.manual_revision,
          validation_issues: [], confirmation_applies_to_original: true }, epoch)
        update({ trip }, epoch)
      } else {
        update({ trip, loaded: true, uncertain: true,
          conflict: state.conflict || current.manual_revision !== pendingSave.revision || current.plan.id !== pendingSave.plan.id,
          error: '尚未确认这次修改是否已保存。草稿已保留，请核对最新行程；不会自动再次保存。' }, epoch)
      }
      return
    }
    if (state.dirty || state.conflict) {
      const changed = state.manualRevision !== current.manual_revision || state.base?.id !== current.plan.id
        || state.base?.version !== current.plan.version || !equal(state.base, current.plan)
      update({ trip, loaded: true, ...(changed ? { conflict: true, error: '行程已在其他页面修改。当前草稿已保留，请放弃草稿并重新载入后再编辑。' }
        : {}) }, epoch)
      return
    }
    const sameBase = state.manualRevision === current.manual_revision && equal(state.base, current.plan)
    update({ trip, base: clonePlan(current.plan), draft: clonePlan(current.plan), manualRevision: current.manual_revision,
      loaded: true, dirty: false, conflict: false, uncertain: false, error: '', issues: sameBase ? state.issues : [] }, epoch)
  }
  function refresh(): Promise<void> {
    if (!active || disposed) return Promise.resolve()
    if (reading?.epoch === lifecycle) return reading.promise
    if (mutation) {
      const epoch = lifecycle
      return mutation.promise.then(() => { if (isCurrent(epoch)) return refresh() })
    }
    // A definite late rejection is not an uncertain write. Surface it only in the resumed view.
    if (applyDeferredFailure(lifecycle)) return Promise.resolve()
    if (!scope.tripId || !scope.userId || scope.tripId === 'demo-trip') {
      clearEditor('请先登录并选择真实旅行。', lifecycle)
      return Promise.resolve()
    }
    const entry = { epoch: lifecycle, promise: Promise.resolve() }
    reading = entry
    update({ refreshing: true }, entry.epoch)
    entry.promise = (async () => {
      try {
        const latest = await snapshot(entry.epoch)
        if (latest) acceptSnapshot(latest, entry.epoch)
      } catch (error) {
        if (!isCurrent(entry.epoch)) return
        if (!handleAccessError(error, entry.epoch)) update({ loaded: false, error: message(error) }, entry.epoch)
      } finally {
        if (reading === entry) reading = null
        update({ refreshing: false }, entry.epoch)
      }
    })()
    return entry.promise
  }
  function setDraft(plan: Plan) {
    if (!active || disposed || mutation || state.refreshing || !state.loaded || state.authRequired || !state.base || !state.draft || state.conflict || state.uncertain) return
    const draft = clonePlan(plan)
    // Plan identity is controlled by the loaded version, never by an edit field.
    draft.id = state.base.id; draft.trip_id = state.base.trip_id; draft.version = state.base.version
    update({ draft, dirty: !equal(draft, state.base), issues: [], error: '' }, lifecycle)
  }
  function save(): Promise<ManualUpdateResponse | null> {
    if (!active || disposed) return Promise.resolve(null)
    if (mutation) return mutation.promise
    if (reading?.epoch === lifecycle) {
      const epoch = lifecycle
      return reading.promise.then(() => isCurrent(epoch) ? save() : null)
    }
    if (!state.loaded || state.authRequired || !state.base || !state.draft || !state.trip || state.manualRevision === null) return Promise.resolve(null)
    if (state.conflict || state.uncertain) return Promise.resolve(null)
    if (!state.dirty) { update({ error: '当前没有尚未保存的修改。' }, lifecycle); return Promise.resolve(null) }
    const candidate = clonePlan(state.draft)
    const localIssues = validateManualPlan(candidate, state.trip, state.base)
    if (localIssues.some((issue) => issue.severity === 'error')) {
      update({ issues: localIssues, error: '请先处理下方校验问题，当前修改尚未保存。' }, lifecycle)
      return Promise.resolve(null)
    }
    const expected = state.manualRevision
    const entry = { epoch: lifecycle, promise: Promise.resolve<ManualUpdateResponse | null>(null) }
    mutation = entry
    update({ busy: true, error: '', issues: localIssues }, entry.epoch)
    entry.promise = (async () => {
      let posted = false
      let submitted: PendingSave | null = null
      let submittedSession: string | null = null
      try {
        const latest = await snapshot(entry.epoch)
        if (!latest || !isCurrent(entry.epoch)) return null
        if (latest.current.manual_revision !== expected || latest.current.plan.id !== candidate.id
          || latest.current.version !== candidate.version || !equal(latest.current.plan, state.base)) {
          update({ conflict: true, trip: latest.trip,
            error: '行程已被其他页面修改，未保存当前草稿。请核对后放弃草稿并重新载入。' }, entry.epoch)
          return null
        }
        requireSameSession(latest.authSession)
        const pending = { plan: candidate, base: latest.current.plan, revision: expected }
        pendingSave = pending
        submitted = pending
        submittedSession = latest.authSession
        posted = true
        const response = await api.updateCurrent(scope.tripId, {
          plan_id: candidate.id, expected_manual_revision: expected, plan: candidate,
        })
        if (!isCurrent(entry.epoch)) return null
        try {
          requireSameSession(submittedSession)
        } catch (authError) {
          // The PUT may have saved. Reauthenticate and read it back; never replay it.
          update({ uncertain: true }, entry.epoch)
          handleAccessError(authError, entry.epoch)
          return null
        }
        if (!validSaved(response, pending)) throw new Error('保存响应与本次修改不一致，请核对最新行程。')
        applySaved(response, entry.epoch)
        return response
      } catch (error) {
        if (!isCurrent(entry.epoch)) {
          if (!disposed && posted && submitted && pendingSave === submitted && error instanceof ApiError
            && error.statusCode !== undefined && error.statusCode >= 400 && error.statusCode < 500 && error.statusCode !== 408) {
            pendingSave = null
            deferredFailure = error
          }
          return null
        }
        if (posted && error instanceof ApiError && error.statusCode === 401) {
          pendingSave = null
          update({ uncertain: false }, entry.epoch)
        }
        if (handleAccessError(error, entry.epoch)) return null
        if (posted) {
          try {
            requireSameSession(submittedSession)
          } catch (authError) {
            const definite = error instanceof ApiError && error.statusCode !== undefined
              && error.statusCode >= 400 && error.statusCode < 500 && error.statusCode !== 408
            if (definite) pendingSave = null
            update({ uncertain: Boolean(pendingSave) }, entry.epoch)
            handleAccessError(authError, entry.epoch)
            return null
          }
        }
        if (error instanceof ApiError && error.statusCode === 409) {
          pendingSave = null
          update({ conflict: true, uncertain: false, error: message(error), issues: error.issues }, entry.epoch)
          return null
        }
        const unknown = posted && (!(error instanceof ApiError) || error.statusCode === undefined
          || error.statusCode === 408 || error.statusCode >= 500)
        if (unknown) {
          update({ uncertain: true, error: '尚未确认修改是否保存，正在核对服务器记录；不会自动再次保存。' }, entry.epoch)
          try {
            const latest = await snapshot(entry.epoch)
            if (latest) {
              acceptSnapshot(latest, entry.epoch)
              if (!state.uncertain && !state.conflict && state.base) return {
                plan: clonePlan(state.base), manual_revision: state.manualRevision!,
                validation_issues: state.issues.filter(validIssue), confirmation_applies_to_original: true,
              }
            }
          } catch (readError) {
            if (!handleAccessError(readError, entry.epoch)) update({ uncertain: true,
              error: `无法确认保存结果：${message(readError)}。草稿已保留，请先重新核对。` }, entry.epoch)
          }
        } else {
          pendingSave = null
          update({ error: message(error), issues: error instanceof ApiError ? error.issues : [] }, entry.epoch)
        }
        return null
      } finally {
        if (mutation === entry) { mutation = null; update({ busy: false }, lifecycle) }
      }
    })()
    return entry.promise
  }
  async function discardAndReload() {
    if (!active || disposed || mutation) return
    lifecycle += 1
    pendingSave = null
    deferredFailure = null
    update({ base: null, draft: null, manualRevision: null, loaded: false, refreshing: false,
      dirty: false, conflict: false, uncertain: false, authRequired: false, issues: [], error: '' }, lifecycle)
    await refresh()
  }
  return {
    get state(): Readonly<ManualPlanSessionState> { return state },
    refresh, setDraft, save, discardAndReload,
    async resume() {
      if (disposed) return
      active = true
      update({ busy: Boolean(mutation), refreshing: false, uncertain: Boolean(pendingSave) || state.uncertain }, lifecycle)
      await refresh()
    },
    pause() { active = false; lifecycle += 1 },
    dispose() { disposed = true; active = false; lifecycle += 1 },
  }
}
