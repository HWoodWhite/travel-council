import { computed, onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { RunRequest, RunView } from '../types/business'
import { createPlanningRunSession, isPlanningRunActive } from '../services/planning-run'

export function usePlanningRun(tripId: Ref<string>, userId: Ref<string>) {
  const run = ref<RunView | null>(null)
  const pendingRequest = ref<RunRequest | null>(null)
  const busy = ref(false)
  const refreshing = ref(false)
  const error = ref('')
  let session: ReturnType<typeof createPlanningRunSession> | null = null
  let identity = ''

  function connect() {
    const nextIdentity = JSON.stringify([tripId.value, userId.value])
    if (nextIdentity === identity) return session
    session?.dispose()
    identity = nextIdentity
    run.value = null; pendingRequest.value = null; busy.value = false; refreshing.value = false; error.value = ''
    if (!tripId.value || !userId.value || tripId.value === 'demo-trip') { session = null; return null }
    session = createPlanningRunSession({ tripId: tripId.value, userId: userId.value }, {
      onChange(state) {
        run.value = state.run
        pendingRequest.value = state.pendingRequest
        busy.value = state.busy
        refreshing.value = state.refreshing
        error.value = state.error
      },
    })
    run.value = session.state.run
    pendingRequest.value = session.state.pendingRequest
    error.value = session.state.error
    return session
  }

  watch([tripId, userId], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())

  return {
    run, pendingRequest, busy, refreshing, error,
    isActive: computed(() => isPlanningRunActive(run.value)),
    resume: async () => { await connect()?.resume() },
    refresh: async () => { await connect()?.refresh() },
    start: async (force = false, expectedMemberSubmissions?: RunRequest['expected_member_submissions']) => {
      const current = connect()
      if (!current) { error.value = '请先登录并进入真实旅行后再生成。'; return null }
      return current.start(force, expectedMemberSubmissions)
    },
    continueAfterDecisions: async (force = false, expectedMemberSubmissions?: RunRequest['expected_member_submissions']) => {
      const current = connect()
      if (!current) { error.value = '请先登录并进入真实旅行后再生成。'; return null }
      return current.continueAfterDecisions(force, expectedMemberSubmissions)
    },
    pause: () => session?.pause(),
  }
}
