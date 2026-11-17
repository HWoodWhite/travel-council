import { computed, onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { DecisionRecord, RunView } from '../types/business'
import { createDecisionSession } from '../services/decision-session'
import type { PendingConsensus } from '../services/decision-session'

export function useDecisions(tripId: Ref<string>, userId: Ref<string>) {
  const decisions = ref<DecisionRecord[]>([])
  const run = ref<RunView | null>(null)
  const pendingSubmission = ref<PendingConsensus | null>(null)
  const busy = ref(false), refreshing = ref(false), loaded = ref(false)
  const confirmingId = ref<string | null>(null)
  const error = ref('')
  let session: ReturnType<typeof createDecisionSession> | null = null
  let identity = ''
  function connect() {
    const next = JSON.stringify([tripId.value, userId.value])
    if (next === identity) return session
    session?.dispose(); identity = next
    decisions.value = []; run.value = null; pendingSubmission.value = null
    busy.value = false; refreshing.value = false; loaded.value = false; confirmingId.value = null; error.value = ''
    if (!tripId.value || !userId.value || tripId.value === 'demo-trip') { session = null; return null }
    session = createDecisionSession({ tripId: tripId.value, userId: userId.value }, {
      onChange(state) {
        decisions.value = state.decisions; run.value = state.run; pendingSubmission.value = state.pendingSubmission
        busy.value = state.busy; refreshing.value = state.refreshing; loaded.value = state.loaded
        confirmingId.value = state.confirmingId; error.value = state.error
      },
    })
    run.value = session.state.run; pendingSubmission.value = session.state.pendingSubmission; error.value = session.state.error
    return session
  }
  watch([tripId, userId], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())
  return {
    decisions, run, pendingSubmission, busy, refreshing, loaded, confirmingId, error,
    isActive: computed(() => busy.value || !!confirmingId.value || !!pendingSubmission.value
      || !!run.value && ['pending', 'running'].includes(run.value.status)
      || decisions.value.some((item) => item.status === 'interpreting')),
    resume: async () => { await connect()?.resume() },
    refresh: async () => { await connect()?.refresh() },
    submit: async (decisionId: string, content: string, expectedRevision: number, selectedOptionIndex?: number | null) => connect()?.submit(decisionId, content, expectedRevision, selectedOptionIndex) ?? null,
    confirm: async (decisionId: string, expectedRevision: number) => connect()?.confirm(decisionId, expectedRevision) ?? null,
    pause: () => session?.pause(),
  }
}
