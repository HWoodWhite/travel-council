export interface PreferencePayload {
  budget?: number | null
  pace?: 'relaxed' | 'balanced' | 'packed' | null
  interests?: string[]
  must_visit?: string[]
  avoid?: string[]
  available_from?: string | null
  available_until?: string | null
  walking_limit_minutes?: number | null
  dietary_restrictions?: string[]
  dietary_note?: string | null
  accessibility_needs?: string | null
  note?: string | null
  submitted?: boolean
}

// Responses include all payload fields, with server defaults and explicit nulls.
export interface PreferenceRecord extends Required<PreferencePayload> {
  trip_id: string
  user_id: string
  updated_at: string
}

/** Compatibility shape used only by the existing preference form. */
export type PreferenceFormRecord = Omit<PreferenceRecord, 'pace'> & {
  pace: NonNullable<PreferenceRecord['pace']> | undefined
}
