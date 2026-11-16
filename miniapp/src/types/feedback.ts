export type FeedbackDecision = 'accept' | 'needs_changes'

export interface FeedbackPayload {
  plan_id: string
  decision: FeedbackDecision
  content?: string | null
  node_id?: string | null
}

export interface FeedbackRecord extends FeedbackPayload {
  content: string | null
  node_id: string | null
  user_id: string
  version: number
  updated_at: string
}

export interface FeedbackOverview {
  version: number
  feedback: FeedbackRecord[]
  pending_member_ids: string[]
}
