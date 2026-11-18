import { computed, ref, watch } from 'vue'
import type { Ref } from 'vue'
import { groupPlanWarnings } from '../services/plan-warnings'
import type { Plan } from '../types/plan'

export function usePlanWarnings(plan: Ref<Plan | null>, tripId: Ref<string>, userId: Ref<string>, selectedVersion: Ref<number | null>) {
  const warningGroups = computed(() => groupPlanWarnings(plan.value?.warnings ?? []))
  const expandedWarningGroups = ref<string[]>([])
  let displayedVersion = plan.value?.version

  function toggleWarningGroup(id: string) {
    expandedWarningGroups.value = expandedWarningGroups.value.includes(id)
      ? expandedWarningGroups.value.filter(value => value !== id)
      : [...expandedWarningGroups.value, id]
  }

  watch([tripId, userId, selectedVersion], () => { expandedWarningGroups.value = [] }, { flush: 'sync' })
  watch(plan, (next) => {
    // A failed historical read hides the plan until another refresh succeeds.
    if (!next) return
    if (next.version !== displayedVersion) {
      displayedVersion = next.version
      expandedWarningGroups.value = []
    } else if (expandedWarningGroups.value.length) {
      expandedWarningGroups.value = expandedWarningGroups.value.filter(id => warningGroups.value.some(group => group.id === id))
    }
  }, { flush: 'sync' })

  return { warningGroups, expandedWarningGroups, toggleWarningGroup }
}
