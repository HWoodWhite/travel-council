import type { ValidationIssue } from './api'
import type { Plan } from './plan'

export interface RunRequest {
  request_id: string
  // Number of published AI versions: 0 before V1, 1 before V2, 2 before V3.
  expected_version?: number
  force?: boolean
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
}

export type DecisionStatus = 'pending' | 'interpreting' | 'interpreted' | 'confirmed'

export interface DecisionRecord extends DecisionQuestion {
  id: string
  status: DecisionStatus
  content: string | null
  interpretation: string | null
  revision: number
}

export interface ConsensusRequest {
  request_id: string
  expected_revision: number
  content: string
}

export interface ConfirmDecision {
  expected_revision: number
  acknowledged: true
}

export interface ConfirmPlan {
  plan_id: string
  expected_manual_revision?: number
  direct_lock?: boolean
  acknowledged?: boolean
}

export interface ConfirmationRecord {
  plan_id: string
  user_id: string
  direct_lock: boolean
  unanimous: boolean
  confirmed_at: string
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
