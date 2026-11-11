import { request } from '../request'

export interface FeedbackPayload {
  plan_id: string
  decision: 'accept' | 'needs_changes'
  content?: string
  node_id?: string
}

export const feedbackApi = {
  submit: (tripId: string, data: FeedbackPayload) =>
    request<void>(`/api/trips/${tripId}/feedback`, { method: 'POST', data }),
}
