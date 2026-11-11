import { request } from '../request'

export interface PreferencePayload {
  budget?: number
  pace?: 'relaxed' | 'balanced' | 'packed'
  interests?: string[]
  must_visit?: string[]
  avoid?: string[]
  available_from?: string
  available_until?: string
  walking_limit_minutes?: number
  dietary_restrictions?: string[]
  dietary_note?: string
  accessibility_needs?: string
  note?: string
  submitted?: boolean
}

export interface PreferenceRecord extends PreferencePayload {
  trip_id: string
  user_id: string
  updated_at: string
}

export const preferenceApi = {
  getMine: (tripId: string) => request<PreferenceRecord | null>(`/api/trips/${tripId}/preferences/me`),
  saveMine: (tripId: string, data: PreferencePayload) =>
    request<PreferenceRecord>(`/api/trips/${tripId}/preferences/me`, { method: 'PUT', data }),
}
