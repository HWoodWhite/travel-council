export interface InspirationLink {
  platform: 'xiaohongshu' | 'other'
  title: string
  source_url: string
  cover_url?: string | null
}

export interface TimelineNode {
  id: string
  poi_id: string | null
  location_status?: 'catalog' | 'unverified' | 'not_applicable'
  type: 'poi' | 'intercity_transport' | 'meal' | 'rest'
  city: string
  title: string
  start_time: string
  end_time: string
  estimated_cost: number
  cost_status?: 'unknown' | 'verified' | 'estimated' | 'not_assessed'
  description: string
  inspirations: InspirationLink[]
}

export type TravelMode = 'walking' | 'transit' | 'driving'

export interface TransferOption {
  mode: TravelMode
  duration_minutes: number | null
  walking_minutes: number | null
  max_continuous_walking_minutes?: number | null
  reference_cost_per_member_cny: number | null
  taxi_cost_per_vehicle_cny: number | null
  note: string | null
}

export interface PlanTransfer {
  from_node_id: string
  to_node_id: string
  from_title: string
  to_title: string
  departure_time: string
  options: TransferOption[]
  selected_mode: TravelMode | null
  adjusted_minutes: number
  requires_review: boolean
}

export interface PlanDay {
  day: number
  city: string
  theme: string
  nodes: TimelineNode[]
  transfers?: PlanTransfer[]
}

export interface Plan {
  id: string
  trip_id: string
  version: number
  name: string
  score: number
  estimated_cost_per_member: number
  transport_cost_per_member?: number
  cost_status?: 'unverified' | 'not_assessed'
  budget_status?: 'undetermined' | 'not_assessed'
  pace: 'relaxed' | 'balanced' | 'packed'
  summary: string
  warnings: string[]
  days: PlanDay[]
}

export interface FeedbackNodeAnchor {
  node_id: string
  day: number
  date: string | null
  title: string
  start_time: string
  end_time: string
}

export interface PlanResponse {
  trip_id: string
  version: number
  plan: Plan
  manual_revision: number
  original_feedback_nodes?: FeedbackNodeAnchor[] | null
}

export type PlanListResponse = PlanResponse
