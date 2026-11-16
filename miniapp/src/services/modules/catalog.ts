import type {
  CatalogCoverage,
  OpeningAssessment,
  PlaceResolution,
  PlaceResolveQuery,
  Poi,
  PoiListQuery,
  Route,
  RouteListQuery,
} from '../../types/catalog'
import { request, withQuery } from '../request'

// Catalog reads do not trigger online map requests or expose map service keys.
export const catalogApi = {
  listPois: (params: PoiListQuery = {}) =>
    request<Poi[]>(withQuery('/api/catalog/pois', { ...params })),
  getPoi: (poiId: string) =>
    request<Poi>(`/api/catalog/pois/${encodeURIComponent(poiId)}`),
  resolve: (params: PlaceResolveQuery) =>
    request<PlaceResolution>(withQuery('/api/catalog/resolve', { ...params })),
  getVisit: (poiId: string, date: string) =>
    request<OpeningAssessment>(withQuery(`/api/catalog/pois/${encodeURIComponent(poiId)}/visit`, { date })),
  getRoutes: (params: RouteListQuery) =>
    request<Route[]>(withQuery('/api/catalog/routes', { ...params })),
  getCoverage: () => request<CatalogCoverage>('/api/catalog/coverage'),
}
