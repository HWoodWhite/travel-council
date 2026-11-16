import { onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { ApiValidationIssue } from '../types/api'
import type { Plan } from '../types/plan'
import type { Trip } from '../types/trip'
import { createManualPlanSession } from '../services/manual-plan-session'
import { API_BASE_URL } from '../services/request'

export function useManualPlan(tripId: Ref<string>, userId: Ref<string>) {
  const trip = ref<Trip | null>(null), base = ref<Plan | null>(null), draft = ref<Plan | null>(null)
  const manualRevision = ref<number | null>(null)
  const loaded = ref(false), refreshing = ref(false), busy = ref(false), dirty = ref(false)
  const conflict = ref(false), uncertain = ref(false), authRequired = ref(false), error = ref('')
  const issues = ref<ApiValidationIssue[]>([])
  let identity = ''
  let session: ReturnType<typeof createManualPlanSession> | null = null
  function connect() {
    const next = JSON.stringify([API_BASE_URL, tripId.value, userId.value])
    if (next === identity) return session
    session?.dispose(); identity = next
    trip.value = null; base.value = null; draft.value = null; manualRevision.value = null
    loaded.value = false; refreshing.value = false; busy.value = false; dirty.value = false
    conflict.value = false; uncertain.value = false; authRequired.value = false; error.value = ''; issues.value = []
    if (!tripId.value || !userId.value || tripId.value === 'demo-trip') { session = null; return null }
    session = createManualPlanSession({ tripId: tripId.value, userId: userId.value }, {
      onChange(state) {
        trip.value = state.trip; base.value = state.base; draft.value = state.draft; manualRevision.value = state.manualRevision
        loaded.value = state.loaded; refreshing.value = state.refreshing; busy.value = state.busy; dirty.value = state.dirty
        error.value = state.error; issues.value = state.issues; conflict.value = state.conflict; uncertain.value = state.uncertain
        authRequired.value = state.authRequired
      },
    })
    return session
  }
  watch([tripId, userId], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())
  return {
    trip, base, draft, manualRevision, loaded, refreshing, busy, dirty, error, issues, conflict, uncertain, authRequired,
    resume: async () => { await connect()?.resume() },
    refresh: async () => { await connect()?.refresh() },
    save: async () => connect()?.save() ?? null,
    setDraft: (plan: Plan) => connect()?.setDraft(plan),
    discardAndReload: async () => { await connect()?.discardAndReload() },
    pause: () => session?.pause(),
  }
}
