import type { Plan } from './plan'

export interface PlanReviewDay {
  day: number
  city: string
  theme: string
  node_count: number
  cost_per_member_cny: number
  time_range: [start: string, end: string] | null
  node_titles: string[]
}

export interface PlanReviewResponse {
  name: string
  pace: Plan['pace']
  summary: string
  estimated_cost_per_member_cny: number
  days: PlanReviewDay[]
  warnings: string[]
}

export interface FeedbackChangeItem {
  key: string
  source_user_id: string
  source_version: number
  source_node_id: string | null
  original_text: string
  status: 'pending'
}

export interface FeedbackReviewResponse {
  version: number
  change_items: FeedbackChangeItem[]
  pending_member_ids: string[]
}

export interface ReviewInterpretationRequest {
  question: string
  options?: string[]
  content: string
}

export interface ReviewInterpretationResponse {
  interpretation: string
}
