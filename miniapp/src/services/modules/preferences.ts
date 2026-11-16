import type { PreferenceFormRecord, PreferencePayload, PreferenceRecord } from '../../types/preference'
import { request } from '../request'

export type { PreferencePayload, PreferenceRecord } from '../../types/preference'

export const preferenceApi = {
  // Preserve the existing form's undefined empty selection without changing pages.
  getMine: async (tripId: string): Promise<PreferenceFormRecord | null> => {
    const record = await request<PreferenceRecord | null>(`/api/trips/${encodeURIComponent(tripId)}/preferences/me`)
    return record === null ? null : { ...record, pace: record.pace ?? undefined }
  },
  getMineRaw: (tripId: string) =>
    request<PreferenceRecord | null>(`/api/trips/${encodeURIComponent(tripId)}/preferences/me`),
  saveMine: (tripId: string, data: PreferencePayload) =>
    request<PreferenceRecord>(`/api/trips/${encodeURIComponent(tripId)}/preferences/me`, { method: 'PUT', data }),
}
