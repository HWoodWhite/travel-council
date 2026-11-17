import type {
  ConfirmationRecord,
  ConfirmationPreview,
  ConfirmPlan,
  ManualPlanUpdate,
  ManualUpdateResponse,
  RunRequest,
  RunView,
  VersionOverview,
} from '../../types/business'
import type { PlanResponse } from '../../types/plan'
import { request } from '../request'

export const planApi = {
  // Compatibility path for existing pages; new generation flows should use startRun.
  generate: (tripId: string, force = false) =>
    request<PlanResponse>(`/api/trips/${encodeURIComponent(tripId)}/generate?force=${force}`, { method: 'POST' }),
  getCurrent: (tripId: string) =>
    request<PlanResponse>(`/api/trips/${encodeURIComponent(tripId)}/plans`),
  startRun: (tripId: string, data: RunRequest) =>
    request<RunView>(`/api/trips/${encodeURIComponent(tripId)}/planning-runs`, { method: 'POST', data }),
  getRun: (tripId: string, runId: string) =>
    request<RunView>(`/api/trips/${encodeURIComponent(tripId)}/planning-runs/${encodeURIComponent(runId)}`),
  getLatestRun: (tripId: string) =>
    request<RunView | null>(`/api/trips/${encodeURIComponent(tripId)}/planning-runs/latest`),
  revise: (tripId: string, data: RunRequest) =>
    request<RunView>(`/api/trips/${encodeURIComponent(tripId)}/revise`, { method: 'POST', data }),
  listVersions: (tripId: string) =>
    request<VersionOverview>(`/api/trips/${encodeURIComponent(tripId)}/plans/versions`),
  getVersion: (tripId: string, version: number) =>
    request<PlanResponse>(`/api/trips/${encodeURIComponent(tripId)}/plans/versions/${version}`),
  getConfirmationPreview: (tripId: string) =>
    request<ConfirmationPreview>(`/api/trips/${encodeURIComponent(tripId)}/confirmation-preview`),
  confirm: (tripId: string, data: ConfirmPlan) =>
    request<ConfirmationRecord>(`/api/trips/${encodeURIComponent(tripId)}/confirm`, { method: 'POST', data }),
  updateCurrent: (tripId: string, data: ManualPlanUpdate) =>
    request<ManualUpdateResponse>(`/api/trips/${encodeURIComponent(tripId)}/plans/current`, { method: 'PUT', data }),
}
