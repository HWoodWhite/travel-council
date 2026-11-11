import type { PlanResponse } from '../../types/contracts'
import { request } from '../request'

export const planApi = {
  generate: (tripId: string, force = false) =>
    request<PlanResponse>(`/api/trips/${tripId}/generate?force=${force}`, { method: 'POST' }),
  getCurrent: (tripId: string) =>
    request<PlanResponse>(`/api/trips/${tripId}/plans`),
}
