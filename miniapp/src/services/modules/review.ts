import type {
  FeedbackReviewResponse,
  PlanReviewResponse,
  ReviewInterpretationRequest,
  ReviewInterpretationResponse,
} from '../../types/review'
import { request, withQuery } from '../request'

export const reviewApi = {
  getPlan: (tripId: string, version?: number | null) =>
    request<PlanReviewResponse>(withQuery(`/api/trips/${encodeURIComponent(tripId)}/review/plan`, { version })),
  // The server restricts this to the organizer after their own feedback.
  getFeedback: (tripId: string, version?: number | null) =>
    request<FeedbackReviewResponse>(withQuery(`/api/trips/${encodeURIComponent(tripId)}/review/feedback`, { version })),
  // Text-only helper: this does not submit or confirm a business decision.
  interpret: (tripId: string, data: ReviewInterpretationRequest) =>
    request<ReviewInterpretationResponse>(`/api/trips/${encodeURIComponent(tripId)}/review/interpret`, {
      method: 'POST',
      data,
    }),
}
