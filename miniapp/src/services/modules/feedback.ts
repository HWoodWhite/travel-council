import type { FeedbackOverview, FeedbackPayload, FeedbackRecord } from '../../types/feedback'
import { request, withQuery } from '../request'

export type { FeedbackPayload } from '../../types/feedback'

export const feedbackApi = {
  submit: (tripId: string, data: FeedbackPayload) =>
    request<FeedbackRecord>(`/api/trips/${encodeURIComponent(tripId)}/feedback`, { method: 'POST', data }),
  getMine: (tripId: string, version?: number) =>
    request<FeedbackRecord | null>(withQuery(`/api/trips/${encodeURIComponent(tripId)}/feedback/me`, { version })),
  getOverview: (tripId: string, version?: number) =>
    request<FeedbackOverview>(withQuery(`/api/trips/${encodeURIComponent(tripId)}/feedback`, { version })),
}
