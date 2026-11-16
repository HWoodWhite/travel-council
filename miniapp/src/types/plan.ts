export interface InspirationLink {
  platform: 'xiaohongshu' | 'other'
  title: string
  source_url: string
  cover_url?: string | null
}

export interface TimelineNode {
  id: string
  poi_id: string | null
  type: 'poi' | 'intercity_transport' | 'meal' | 'rest'
  city: string
  title: string
  start_time: string
  end_time: string
  estimated_cost: number
  description: string
  inspirations: InspirationLink[]
}

export interface PlanDay {
  day: number
  city: string
  theme: string
  nodes: TimelineNode[]
}

export interface Plan {
  id: string
  trip_id: string
  version: number
  name: string
  score: number
  estimated_cost_per_member: number
  pace: 'relaxed' | 'balanced' | 'packed'
  summary: string
  warnings: string[]
  days: PlanDay[]
}

export interface PlanResponse {
  trip_id: string
  version: number
  plan: Plan
  manual_revision: number
}

export type PlanListResponse = PlanResponse
