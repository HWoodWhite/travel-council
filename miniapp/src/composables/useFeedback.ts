import { onScopeDispose, ref, watch } from 'vue'
import type { Ref } from 'vue'
import type { Plan } from '../types/plan'
import type { FeedbackOverview, FeedbackPayload, FeedbackRecord } from '../types/feedback'
import { createFeedbackSession } from '../services/feedback-session'
import { API_BASE_URL } from '../services/request'

export function useFeedback(tripId: Ref<string>, userId: Ref<string>, plan: Ref<Plan | null>, organizer: Ref<boolean>) {
  const mine = ref<FeedbackRecord | null>(null)
  const overview = ref<FeedbackOverview | null>(null)
  const loaded = ref(false), refreshing = ref(false), busy = ref(false)
  const error = ref(''), overviewError = ref('')
  let session: ReturnType<typeof createFeedbackSession> | null = null
  let identity = ''

  function connect() {
    const current = plan.value
    const nodes = current?.days.flatMap((day) => day.nodes.map((node) => node.id)) || []
    const next = JSON.stringify([API_BASE_URL, tripId.value, userId.value, current?.id, current?.version, organizer.value, nodes])
    if (next === identity) return session
    session?.dispose(); identity = next
    mine.value = null; overview.value = null; loaded.value = false; refreshing.value = false
    busy.value = false; error.value = ''; overviewError.value = ''
    if (!tripId.value || !userId.value || tripId.value === 'demo-trip' || !current || current.trip_id !== tripId.value) {
      session = null
      return null
    }
    session = createFeedbackSession({ tripId: tripId.value, userId: userId.value, planId: current.id, version: current.version, organizer: organizer.value }, {
      allowedNodeIds: nodes,
      onChange(state) {
        mine.value = state.mine; overview.value = state.overview; loaded.value = state.loaded
        refreshing.value = state.refreshing; busy.value = state.busy; error.value = state.error; overviewError.value = state.overviewError
      },
    })
    return session
  }

  watch([tripId, userId, plan, organizer], connect, { flush: 'sync' })
  onScopeDispose(() => session?.dispose())
  return {
    mine, overview, loaded, refreshing, busy, error, overviewError,
    resume: async (options?: { currentPlanVerified?: boolean }) => {
      const current = plan.value
      await connect()?.resume(options?.currentPlanVerified && current ? { planId: current.id, version: current.version } : undefined)
    },
    refresh: async () => { await connect()?.refresh() },
    submit: async (payload: FeedbackPayload) => {
      const current = connect()
      if (!current) { error.value = '请先登录并读取真实旅行的当前行程。'; return null }
      return current.submit(payload)
    },
    pause: () => session?.pause(),
  }
}
