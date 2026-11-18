import type { ConfirmationRecord, VersionEntry, VersionOverview } from '../types/business'
import type { FeedbackNodeAnchor } from '../types/plan'

const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)

function validConfirmation(value: unknown): value is ConfirmationRecord {
  return object(value) && typeof value.plan_id === 'string' && !!value.plan_id
    && typeof value.user_id === 'string' && !!value.user_id
    && typeof value.direct_lock === 'boolean' && typeof value.unanimous === 'boolean'
    && (value.direct_lock || value.unanimous)
    && typeof value.confirmed_at === 'string' && Number.isFinite(Date.parse(value.confirmed_at))
}

/** Reject mixed or ambiguous metadata before using it to enable current-version actions. */
export function validateVersionOverview(value: unknown): value is VersionOverview {
  if (!object(value) || !Array.isArray(value.versions) || value.versions.length > 3
    || typeof value.manual_revision !== 'number' || !Number.isInteger(value.manual_revision) || value.manual_revision < 0
    || typeof value.confirmation_applies_to_original !== 'boolean') return false
  const ids = new Set<string>()
  for (const [index, entry] of value.versions.entries()) {
    if (!object(entry) || entry.version !== index + 1 || typeof entry.plan_id !== 'string' || !entry.plan_id || ids.has(entry.plan_id)) return false
    ids.add(entry.plan_id)
  }
  if (value.confirmation !== null) {
    if (!validConfirmation(value.confirmation)) return false
    const latest = value.versions[value.versions.length - 1]
    if (!object(latest) || latest.plan_id !== value.confirmation.plan_id) return false
  }
  return true
}

/** null follows the current version; an explicit number always stays pinned. */
export function getSelectedVersionEntry(overview: VersionOverview, selectedVersion: number | null): VersionEntry | null {
  const target = selectedVersion ?? Math.max(0, ...overview.versions.map((entry) => entry.version))
  return overview.versions.find((entry) => entry.version === target) || null
}

/** Confirmation metadata belongs to one plan, and cannot endorse later manual edits. */
export function getConfirmationSummary(overview: VersionOverview, selectedPlanId: string) {
  if (!overview.confirmation || overview.confirmation.plan_id !== selectedPlanId) return null
  return {
    confirmation: overview.confirmation,
    manualRevision: overview.manual_revision,
    appliesToOriginal: overview.confirmation_applies_to_original || overview.manual_revision > 0,
  }
}

/** Saved feedback predates manual edits; a matching current node ID cannot identify its original context. */
export function savedFeedbackNodeLabel(
  nodeId: string,
  manualRevision: number,
  originalNodes: FeedbackNodeAnchor[] | null,
  currentChoices: { id: string; label: string }[],
): string {
  if (!manualRevision) return currentChoices.find((node) => node.id === nodeId)?.label || '原安排详情无法读取'
  const node = Array.isArray(originalNodes) ? originalNodes.find((node) => node.node_id === nodeId) : undefined
  if (!node) return 'AI 原版关联安排的详情无法读取'
  return `AI 原版 · ${node.date || `第 ${node.day} 天`} · ${node.start_time}–${node.end_time} · ${node.title}`
}
