import type { JoinTripPayload, Trip, TripCreatePayload, TripListItem } from '../../types/contracts'
import { request } from '../request'

export const tripApi = {
  list: () => request<TripListItem[]>('/api/trips'),
  get: (tripId: string) => request<Trip>(`/api/trips/${tripId}`),
  create: (data: TripCreatePayload) => request<Trip>('/api/trips', { method: 'POST', data }),
  join: (data: JoinTripPayload) => request<{ status: 'joined' | 'pending'; trip: Trip | null }>('/api/trips/join', { method: 'POST', data }),
  archive: (tripId: string) => request<void>(`/api/trips/${tripId}/members/me`, { method: 'DELETE' }),
  recycleBin: () => request<Array<{ trip: Trip; archived_at: string; expires_at: string }>>('/api/trips/recycle-bin'),
  restore: (tripId: string) => request<Trip>(`/api/trips/${tripId}/restore`, { method: 'POST' }),
  dissolve: (tripId: string) => request<Trip>(`/api/trips/${tripId}/dissolve`, { method: 'POST' }),
}
