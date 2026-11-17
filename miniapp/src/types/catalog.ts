export type PoiCategory = 'attraction' | 'museum' | 'park' | 'meal' | 'hotel' | 'transport' | 'other'
export type TransportMode = 'walking' | 'transit' | 'driving' | 'rail'
export type CoordinateSystem = 'GCJ-02' | 'WGS84'
export type Coordinates = [longitude: number, latitude: number]
export type OpeningWindow = [start: string, end: string]
export type IsoWeekday = '1' | '2' | '3' | '4' | '5' | '6' | '7'

export interface CatalogEvidence {
  url: string
  checked_on: string
  note: string
}

export interface OpeningRule {
  valid_from: string
  valid_until: string
  // JSON weekday keys are strings; an absent key is unknown, [] means closed.
  weekly: Partial<Record<IsoWeekday, OpeningWindow[]>>
  exceptions: Record<string, OpeningWindow[]>
  last_entry: string | null
}

export interface DateOpeningReview {
  windows: OpeningWindow[]
  last_entry: string | null
  evidence: CatalogEvidence
}

export interface Poi {
  id: string
  name: string
  city: string | null
  province: string | null
  district: string | null
  category: PoiCategory
  address: string | null
  scenic_grade: '3A' | '4A' | '5A' | null
  adcode: string | null
  provider: string | null
  provider_id: string | null
  opening_hours_text: string | null
  observed_at: string | null
  details_observed_at: string | null
  aliases: string[]
  parent_poi_id: string | null
  entrance_location: Coordinates | null
  exit_location: Coordinates | null
  longitude: number | null
  latitude: number | null
  coordinate_system: CoordinateSystem | null
  timezone: string
  ticket_cny: number | null
  ticket_checked_on: string | null
  reference_cost_cny: number | null
  reference_cost_observed_at: string | null
  reference_cost_source: CatalogEvidence | null
  suggested_minutes: number | null
  walking_minutes: number | null
  walking_checked_on: string | null
  tags: string[]
  opening: OpeningRule | null
  date_reviews: Record<string, DateOpeningReview>
  sources: CatalogEvidence[]
  notes: string
}

export interface TravelSegment {
  kind: TransportMode | 'unknown'
  duration_seconds: number | null
  distance_meters: number | null
  instruction: string | null
  lines: Record<string, string | null>[]
}

export interface RouteOption {
  provider_index: number
  duration_minutes: number
  distance_meters: number | null
  walking_minutes: number | null
  max_continuous_walking_minutes: number | null
  cost_cny: number | null
  segments: TravelSegment[]
}

export interface Route {
  from_poi_id: string
  to_poi_id: string
  mode: TransportMode
  duration_minutes: number | null
  walking_minutes: number | null
  distance_meters: number | null
  cost_cny: number | null
  quality: 'verified' | 'estimated' | 'unknown'
  valid_from: string
  valid_until: string
  sources: CatalogEvidence[]
  notes: string
  provider: string | null
  observed_at: string | null
  service_date: string | null
  departure_time: string | null
  alternatives: RouteOption[]
  origin_location_used: Coordinates | null
  destination_location_used: Coordinates | null
  entrance_coordinates_used: boolean
}

export interface OpeningAssessment {
  visit_date: string
  status: 'known' | 'closed' | 'unknown'
  windows: OpeningWindow[] | null
  last_entry: string | null
  quality: 'reviewed' | 'provider_reported' | 'unknown'
  reason: string
  exception_review_required: boolean
}

export interface PlaceResolution {
  key: string
  query: string
  city: string
  status: 'resolved' | 'ambiguous' | 'not_found' | 'unavailable'
  candidates: Poi[]
  selected: Poi | null
  match_basis: string | null
  opening: OpeningAssessment | null
  field_quality: Record<string, string>
}

export interface CatalogCoverage {
  pois: number
  routes: number
  with_coordinates: number
  with_city: number
  provinces: Record<string, number>
  online_maps_configured: boolean
}

export interface PoiListQuery {
  city?: string | null
  province?: string | null
  category?: string | null
  keyword?: string | null
  /** 1–200; the server defaults to 100. */
  limit?: number | null
  offset?: number | null
}

export interface PlaceResolveQuery {
  city: string
  keyword: string
  category?: PoiCategory | null
}

export interface RouteListQuery {
  from_poi_id: string
  to_poi_id: string
  mode?: TransportMode | null
}
