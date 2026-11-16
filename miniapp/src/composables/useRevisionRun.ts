import { computed, onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { RunView } from '../types/business'
import { createRevisionRunSession } from '../services/revision-run'
import type { RevisionCommand } from '../services/revision-run'

export function useRevisionRun(tripId: Ref<string>, userId: Ref<string>) {
  const run = ref<RunView | null>(null)
  const pendingRequest = ref<RevisionCommand | null>(null)
  const busy = ref(false), refreshing = ref(false), error = ref('')
  let session: ReturnType<typeof createRevisionRunSession> | null = null
  let identity = ''
  function connect() {
    const next = JSON.stringify([tripId.value, userId.value])
    if (next === identity) return session
    session?.dispose(); identity = next
    run.value = null; pendingRequest.value = null; busy.value = false; refreshing.value = false; error.value = ''
    if (!tripId.value || !userId.value || tripId.value === 'demo-trip') { session = null; return null }
    session = createRevisionRunSession({ tripId: tripId.value, userId: userId.value }, {
      onChange(state) {
        run.value = state.run; pendingRequest.value = state.pendingRequest; busy.value = state.busy
        refreshing.value = state.refreshing; error.value = state.error
      },
    })
    run.value = session.state.run; pendingRequest.value = session.state.pendingRequest; error.value = session.state.error
    return session
  }
  watch([tripId, userId], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())
  return {
    run, pendingRequest, busy, refreshing, error,
    isActive: computed(() => !!run.value && ['pending', 'running'].includes(run.value.status)),
    resume: async () => { await connect()?.resume() },
    refresh: async () => { await connect()?.refresh() },
    start: async (expectedVersion: number, force = false) => connect()?.start(expectedVersion, force) ?? null,
    pause: () => session?.pause(),
  }
}
