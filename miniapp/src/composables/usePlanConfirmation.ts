import { onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { ConfirmationRecord } from '../types/business'
import type { Plan } from '../types/plan'
import { createConfirmationSession } from '../services/confirmation-session'
import type { ReviewConfirmationWarnings } from '../services/confirmation-session'
import { API_BASE_URL } from '../services/request'

export function usePlanConfirmation(tripId: Ref<string>, userId: Ref<string>, plan: Ref<Plan | null>, manualRevision: Ref<number>) {
  const busy = ref(false), error = ref('')
  const result = ref<ConfirmationRecord | null>(null)
  let identity = ''
  let session: ReturnType<typeof createConfirmationSession> | null = null
  function connect() {
    const current = plan.value
    const next = JSON.stringify([API_BASE_URL, tripId.value, userId.value, current?.id, current?.version, manualRevision.value])
    if (next === identity) return session
    session?.dispose(); identity = next
    busy.value = false; error.value = ''; result.value = null
    if (!current || current.trip_id !== tripId.value || !tripId.value || !userId.value || tripId.value === 'demo-trip') {
      session = null
      return null
    }
    session = createConfirmationSession({ tripId: tripId.value, userId: userId.value, planId: current.id,
      version: current.version, manualRevision: manualRevision.value }, {
      onChange(state) { busy.value = state.busy; error.value = state.error; result.value = state.result },
    })
    return session
  }
  watch([tripId, userId, plan, manualRevision], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())
  return {
    busy, error, result,
    resume: () => connect()?.resume(),
    confirm: async (directLock: boolean, acknowledged = false, reviewWarnings?: ReviewConfirmationWarnings) => {
      const current = connect()
      if (!current) { error.value = '请先登录并查看真实旅行的当前行程。'; return null }
      return current.confirm(directLock, acknowledged, reviewWarnings)
    },
    pause: () => session?.pause(),
  }
}
