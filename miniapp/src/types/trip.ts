export type TripStatus =
  | 'collecting'
  | 'ready_to_plan'
  | 'planning'
  | 'awaiting_decision'
  | 'reviewing'
  | 'revising'
  | 'manual_resolution'
  | 'confirmed'
  | 'dissolved'

export interface Member {
  id: string
  nickname: string
  submitted: boolean
  avatar: string
  role: 'organizer' | 'member'
}

export interface CityStop {
  city: string
  day_start: number | null
  day_end: number | null
  theme: string
}

export interface Trip {
  id: string
  title: string
  start_date: string
  start_time: string
  end_date: string | null
  end_time: string | null
  days: number
  status: TripStatus
  current_version: number
  organizer_id: string
  invite_code: string
  cities: CityStop[]
  members: Member[]
}

export interface TripListItem extends Trip {
  published_version?: number | null
  latest_planning_status?: 'pending' | 'running' | 'waiting_for_organizer' | 'completed' | 'failed' | 'cancelled' | null
}

export interface TripCreatePayload {
  title: string
  start_date: string
  start_time: string
  end_date: string
  end_time: string
  cities: string[]
  organizer_nickname?: string
}

export interface JoinTripPayload {
  invite_code: string
  nickname: string
}
