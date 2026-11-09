export interface Member {
  id: string
  nickname: string
  submitted: boolean
  avatar: string
}

export interface CityStop {
  city: string
  day_start: number
  day_end: number
  theme: string
}

export interface Trip {
  id: string
  title: string
  start_date: string
  days: number
  status: 'collecting' | 'planning' | 'negotiating' | 'voting' | 'confirmed'
  current_version: number
  cities: CityStop[]
  members: Member[]
}

export interface InspirationLink {
  platform: 'xiaohongshu' | 'other'
  title: string
  source_url: string
  cover_url?: string | null
}

export interface TimelineNode {
  id: string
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

export interface PlanListResponse {
  trip_id: string
  version: number
  plans: Plan[]
}

