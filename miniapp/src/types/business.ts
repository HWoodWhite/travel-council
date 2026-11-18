import type { ValidationIssue } from './api'
import type { Plan } from './plan'

export interface RunRequest {
  request_id: string
  // Number of published AI versions: 0 before V1, 1 before V2, 2 before V3.
  expected_version?: number
  force?: boolean
  // V1 force confirmation includes every member and their submission status.
  expected_member_submissions?: Record<string, boolean>
}

export type RunKind = 'generate' | 'revise' | 'interpret'
export type RunStatus = 'pending' | 'running' | 'waiting_for_organizer' | 'completed' | 'failed' | 'cancelled'

export interface RunView {
  id: string
  trip_id: string
  kind: RunKind
  target_version: number
  status: RunStatus
  provider: string
  retry_count: number
  validation_issues: ValidationIssue[]
  error: string | null
  decision_id: string | null
  created_at: string
  updated_at: string
}

export interface DecisionQuestion {
  question: string
  options: string[]
  kind?: 'general' | 'place_selection' | 'hard_conflict' | 'revision'
  target_version?: 1 | 2 | 3
  option_effects?: Array<Record<string, unknown>>
}

export type DecisionStatus = 'pending' | 'interpreting' | 'interpreted' | 'confirmed'

export interface DecisionRecord extends DecisionQuestion {
  id: string
  status: DecisionStatus
  content: string | null
  interpretation: string | null
  revision: number
  selected_option_index?: number | null
}

export interface ConsensusRequest {
  request_id: string
  expected_revision: number
  content: string
  selected_option_index?: number | null
}

export interface ConfirmDecision {
  expected_revision: number
  acknowledged: true
}

export interface MemberPlaceEffect {
  requirement: 'must_visit' | 'avoid'
  term: string
  outcome: 'pending' | 'kept' | 'waived' | 'place_selected' | 'city_assigned'
  place: string | null
  city: string | null
}

export interface MemberDecisionView {
  id: string
  target_version: number
  revision: number
  status: DecisionStatus
  effects: MemberPlaceEffect[]
  acknowledged: boolean
}

export interface ConfirmPlan {
  plan_id: string
  expected_manual_revision?: number
  direct_lock?: boolean
  acknowledged?: boolean
  acknowledged_warnings?: boolean
  warnings_token?: string
}

export interface ConfirmationPreview {
  plan_id: string
  manual_revision: number
  warnings: string[]
  requires_warning_acknowledgement: boolean
  warnings_token: string
  cost_status: 'unverified' | 'not_assessed'
  budget_status: 'undetermined' | 'not_assessed'
  cost_warnings: string[]
}

export interface ConfirmationRecord {
  plan_id: string
  user_id: string
  direct_lock: boolean
  unanimous: boolean
  confirmed_at: string
  manual_revision?: number
  acknowledged_warnings?: boolean
  warnings?: string[]
  warnings_token?: string | null
}

export interface VersionEntry {
  plan_id: string
  version: number
}

export interface VersionOverview {
  versions: VersionEntry[]
  manual_revision: number
  confirmation: ConfirmationRecord | null
  confirmation_applies_to_original: boolean
}

export interface ManualPlanUpdate {
  plan_id: string
  expected_manual_revision: number
  plan: Plan
}

export interface ManualUpdateResponse {
  plan: Plan
  manual_revision: number
  validation_issues: ValidationIssue[]
  confirmation_applies_to_original: boolean
}
