"""A's deterministic data preparation port. B handles language/model planning.

No external calls inside business transactions; no business state publication.
"""
from datetime import datetime, date
import time
import unicodedata
import re
from zoneinfo import ZoneInfo

from ..repositories.catalog_repository import CatalogRepository
from ..repositories.planning_data_repository import PlanningDataRepository
from ..schemas.catalog import (
    CatalogImport, Evidence, Poi, YANJI_MUSEUM_AMAP_ID, YANJI_MUSEUM_MCT_ID,
    is_changbaishan_north_map_poi, normalize_city, project_poi_city,
)
from ..schemas.planning_data import (
    PlanningDataRequest, PlanningDataBundle, PlaceResolution, DataIssue, LegResult,
)
from .amap_catalog import MapDataError
from .map_data_service import MapDataService, matching_identity
from .opening_service import opening_for_date


def normalized_name(value):
    return re.sub(r"[\s·•()（）,，\-—_]+", "", unicodedata.normalize("NFKC", value)).casefold()


SIGHTSEEING_CATEGORIES = ("attraction", "museum", "park")
CHANGBAISHAN_NORTH_HUB = "长白山北景区游客集散中心"
_NORTH_HUB_NAMES = {
    normalized_name(name) for name in (
        CHANGBAISHAN_NORTH_HUB, "长白山北景区游客集散中心（传奇小镇）",
        "北景区游客集散中心", "北景区游客集散中心（传奇小镇）",
        "池北区交通集散中心", "池北区交通集散中心（传奇小镇）",
    )
}
_NORTH_TOWN_NAME = "长白山传奇小镇"
_NORTH_TOWN_NAMES = {normalized_name(_NORTH_TOWN_NAME), "传奇小镇"}
_NORTH_HUB_EVIDENCE = "https://www.changbaishan.gov.cn/zbsly/lyfw/jt/202607/t20260728_271246.html"
VISITOR_FACILITY = re.compile(
    r"停车场|管理局|售票|游客中心|员工通道|休息亭|休息区|餐厅|餐馆|酒店|宾馆|民宿"
    r"|(?:收票|验票|检票|取票)(?:处|口|点|窗口|柜台|机)"
    r"|(?:景区|公园|古镇)(?:[-· ]*)(?:[东南西北]门|[0-9一二三四]号门)"
)


def is_visitor_facility(name):
    return bool(VISITOR_FACILITY.search(name))


def is_sightseeing_candidate(poi):
    return (poi.category in SIGHTSEEING_CATEGORIES
            and not str(getattr(poi, "provider_typecode", None) or "").startswith("19")
            and not is_visitor_facility(poi.name))


def is_required_visit_candidate(poi):
    """A name/address result is not evidence of a visitable attraction.

    Old AMap 'other' rows have lost the original classification; require a
    refreshed classified record instead of silently reusing an exact name.
    Reviewed local 'other' entries (e.g. libraries) remain supported.
    """
    code = getattr(poi, "provider_typecode", None) or ""
    if (code.startswith("19") or poi.category in {"hotel", "transport"}
            or (poi.category != "meal" and is_visitor_facility(poi.name))):
        return False
    if poi.category == "other" and getattr(poi, "provider", None) == "amap" and not code:
        return False
    return poi.category not in SIGHTSEEING_CATEGORIES or is_sightseeing_candidate(poi)


class PlanningDataService:
    def __init__(self, repository, client=None):
        self.repository = repository
        self.catalog = CatalogRepository(repository)
        self.data = PlanningDataRepository(repository)
        self.maps = MapDataService(repository, client)

    def _canonical_poi(self, poi):
        return self.catalog.get_poi(self.data.canonical_id(poi.id)) or poi

    @staticmethod
    def _has_map_coordinates(poi):
        return poi.longitude is not None and poi.latitude is not None and poi.coordinate_system == "GCJ-02"

    def _complete_selected(self, query, selected):
        stored = self.catalog.get_poi(selected.id)
        if selected.id == YANJI_MUSEUM_MCT_ID and query.city == "延吉":
            enriched = self.maps.enrich_poi(selected.id, YANJI_MUSEUM_AMAP_ID,
                                            match_basis="reviewed_yanji_museum_identity")
            scoped = project_poi_city(enriched, query.city)
            if scoped is None:
                raise MapDataError("延边博物馆地图详情未匹配延吉市，请重新核对", code="invalid_selection")
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   selected=scoped, candidates=[scoped], match_basis="reviewed_yanji_museum_identity")
        if stored is not None and normalize_city(stored.city or "") != query.city:
            # A trusted directory scope locates the record for planning. It
            # does not assert identity with an arbitrary external map result.
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   selected=selected, candidates=[selected], match_basis="catalog_destination_scope")
        if selected.provider == "amap" and selected.provider_id:
            enriched = project_poi_city(self.maps.enrich_poi(selected.id, selected.provider_id), query.city)
            if enriched is None:
                raise MapDataError("补查结果不属于所选目的地", code="invalid_selection")
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   selected=enriched, candidates=[enriched], match_basis="existing_provider_id")
        found = self.maps.search(query.city, selected.name, max_pages=1)
        suggestions = {}
        for result in found:
            scoped = project_poi_city(self._canonical_poi(result), query.city)
            if scoped is None or not self._has_map_coordinates(scoped):
                continue
            mapped = scoped
            compatible_visit = selected.category in SIGHTSEEING_CATEGORIES and is_sightseeing_candidate(mapped)
            if mapped.category in query.categories or compatible_visit or matching_identity(selected, mapped):
                suggestions[mapped.id] = mapped
        matches = [p for p in suggestions.values() if p.provider == "amap" and p.provider_id and matching_identity(selected, p)
                   and self.data.canonical_id("amap:" + p.provider_id) in {selected.id, "amap:" + p.provider_id}]
        if len(matches) == 1:
            basis = "unique_exact_name_or_alias_and_compatible_geography"
            enriched = project_poi_city(self.maps.enrich_poi(selected.id, matches[0].provider_id, match_basis=basis), query.city)
            if enriched is None:
                raise MapDataError("补查结果不属于所选目的地", code="invalid_selection")
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   selected=enriched, candidates=[enriched], match_basis=basis)
        return PlaceResolution(key=query.key, query=query.query, city=query.city,
                               status="ambiguous" if suggestions else "not_found",
                               candidates=list(suggestions.values())[:8],
                               match_basis="local_selection_requires_provider_identity_confirmation")

    @staticmethod
    def _planning_view(poi, today, target_day):
        def fresh_review(day):
            return day is not None and 0 <= (today.date() - day).days <= 30 and 0 <= (target_day - today.date()).days <= 30
        reference_fresh = (poi.reference_cost_cny is not None and poi.reference_cost_source is not None
                           and poi.reference_cost_observed_at is not None
                           and 0 <= (today - poi.reference_cost_observed_at).total_seconds() <= 86400)
        return poi.model_copy(update={
            "ticket_cny": poi.ticket_cny if poi.category != "meal" and fresh_review(poi.ticket_checked_on) else None,
            "reference_cost_cny": poi.reference_cost_cny if poi.category == "meal" and reference_fresh else None,
        })

    def resolve(self, query, *, allow_online=False):
        """Exact names or explicit selection only; fuzzy hits remain suggestions."""
        if (query.city == "长白山" and query.query == "餐厅" and query.categories == ["meal"]
                and not query.selected_poi_id):
            return self._changbaishan_north_meals(query, allow_online)
        candidates = self.catalog.list_pois(query.city, keyword=query.query, limit=200)
        if query.selected_poi_id:
            selected = self.catalog.get_poi(self.data.canonical_id(query.selected_poi_id))
            if selected is None and allow_online and query.selected_poi_id.startswith("amap:"):
                # A selection may only refer to a previously returned candidate.
                raise MapDataError("选定地点不在目录，请先查询候选", code="invalid_selection")
            selected = project_poi_city(selected, query.city) if selected is not None else None
            if selected is None or selected.category not in query.categories:
                raise MapDataError("选定地点的城市或类别与本次请求不符", code="invalid_selection")
            if allow_online and not self._has_map_coordinates(selected):
                return self._complete_selected(query, selected)
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   selected=selected, candidates=[selected], match_basis="explicit_selection")
        canonical = {p.id: p for candidate in candidates if candidate.category in query.categories
                     and (p := project_poi_city(self._canonical_poi(candidate), query.city)) is not None}
        exact = [p for p in canonical.values() if normalized_name(query.query) in {normalized_name(p.name), *map(normalized_name, p.aliases)}]
        if allow_online and len(exact) == 1 and not self._has_map_coordinates(exact[0]):
            return self._complete_selected(query, exact[0])
        if allow_online and (len(exact) != 1 or not self._has_map_coordinates(exact[0])):
            found = self.maps.search(query.city, query.query, max_pages=1)
            for poi in found:
                if poi.category in query.categories and (p := project_poi_city(self._canonical_poi(poi), query.city)) is not None:
                    canonical[p.id] = p
            exact = [p for p in canonical.values() if normalized_name(query.query) in {normalized_name(p.name), *map(normalized_name, p.aliases)}]
            local_missing = [p for p in exact if p.provider != "amap" and not self._has_map_coordinates(p)]
            if len(local_missing) == 1:
                return self._complete_selected(query, local_missing[0])
        viable = [p for p in exact if p.longitude is not None and p.latitude is not None]
        # A name-only MCT duplicate is not silently merged with a mapped entity.
        if len(exact) == 1 and len(viable) == 1:
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="resolved",
                                   candidates=exact, selected=exact[0], match_basis="unique_exact_name_or_reviewed_alias")
        suggestions = sorted(canonical.values(), key=lambda p: (p not in exact, p.longitude is None, p.name, p.id))[:8]
        return PlaceResolution(key=query.key, query=query.query, city=query.city,
                               status="ambiguous" if suggestions else "not_found", candidates=suggestions,
                               match_basis="bounded_search_not_proof_of_nonexistence")

    def _changbaishan_north_meals(self, query, allow_online):
        # The scenic area spans several slopes. Search around the identified
        # north-slope visitor hub in the town, never around a mountain centroid.
        if not allow_online:
            candidates = self.catalog.list_pois(query.city, category="meal", limit=4)
            return PlaceResolution(key=query.key, query=query.query, city=query.city,
                                   status="ambiguous" if candidates else "not_found", candidates=candidates,
                                   match_basis="near_known_stops" if candidates else "no_nearby_candidate")

        def hubs(pois, names):
            return {poi.id: poi for poi in pois if is_changbaishan_north_map_poi(poi)
                    and poi.category != "meal" and self._has_map_coordinates(poi)
                    and normalized_name(poi.name) in names}

        region = "延边朝鲜族自治州"
        found = hubs(self.catalog.list_pois(region, province="吉林", keyword="集散中心", limit=200), _NORTH_HUB_NAMES)
        if not found:
            found = hubs(self.maps.search(region, CHANGBAISHAN_NORTH_HUB, max_pages=1), _NORTH_HUB_NAMES)
        if len(found) != 1:
            # The district's station guide locates the same hub in 传奇小镇.
            found = hubs(self.maps.search(region, _NORTH_TOWN_NAME, max_pages=1), _NORTH_TOWN_NAMES)
        candidates = []
        if len(found) == 1:
            origin, = found.values()
            result = self.maps.nearby(origin.id, category="meal", radius=1800, allow_online=allow_online)
            evidence = Evidence(url=_NORTH_HUB_EVIDENCE, checked_on=date(2026, 7, 28),
                                note="官方公交站点说明确认北坡集散中心。餐馆为高德周边候选，需下山到镇内用餐。")
            for item in result["items"]:
                poi = self._canonical_poi(Poi.model_validate(item["poi"]))
                if poi.category != "meal" or not is_changbaishan_north_map_poi(poi):
                    continue
                candidates.append(poi.model_copy(update={
                    "destination_scope": "长白山", "sources": poi.sources if evidence in poi.sources else [*poi.sources, evidence],
                }))
                if len(candidates) == 4:
                    break
            if candidates:
                self.catalog.import_catalog(CatalogImport(pois=candidates))
        return PlaceResolution(key=query.key, query=query.query, city=query.city,
                               status="ambiguous" if candidates else "not_found",
                               candidates=[project_poi_city(poi, query.city) for poi in candidates],
                               match_basis="near_known_stops" if candidates else "no_nearby_candidate")

    def _resolve_nearby_candidates(self, query, chosen, allow_online, report_error):
        from math import hypot

        groups, anchors = [], []
        category = query.categories[0]
        sightseeing = category != "meal"
        for key in query.nearby_place_keys:
            origin = chosen.get(key)
            if not origin or not self._has_map_coordinates(origin):
                continue
            if any(hypot(origin.longitude - p.longitude, origin.latitude - p.latitude) <= 0.004 for p in anchors):
                continue
            anchors.append(origin)
            for kind in query.categories:
                radius = 4000 if sightseeing else 1800
                try:
                    result = self.maps.nearby(origin.id, category=kind, radius=radius, allow_online=allow_online)
                except MapDataError as error:
                    report_error(error)
                    if not allow_online:
                        continue
                    result = self.maps.nearby(origin.id, category=kind, radius=radius, allow_online=False)
                eligible = [p for item in result["items"] if item["poi"]["id"] != origin.id
                            and (p := project_poi_city(Poi.model_validate(item["poi"]), query.city)) is not None]
                groups.append([poi for poi in eligible if not sightseeing or is_sightseeing_candidate(poi)][:4])
        # First candidates from every center survive before the second pass.
        candidates = {}
        for index in range(max(map(len, groups), default=0)):
            for group in groups:
                if index < len(group):
                    candidates.setdefault(group[index].id, group[index])
        if candidates:
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="ambiguous",
                                   candidates=list(candidates.values())[:8], match_basis="near_known_stops")
        if sightseeing or query.local_area_only:
            return PlaceResolution(key=query.key, query=query.query, city=query.city, status="not_found",
                                   match_basis="no_nearby_candidate")
        return self.resolve(query, allow_online=allow_online)

    def _request_hash(self, request):
        payload = request.model_dump(mode="json")
        for place in payload["places"]:
            if not place["nearby_place_keys"]:
                del place["nearby_place_keys"]  # Preserve hashes of existing frozen requests.
            if not place["local_area_only"]:
                del place["local_area_only"]
            if place["enrich_details"]:
                del place["enrich_details"]
        return self.data.request_hash(payload)

    def prepare(self, request):
        request = PlanningDataRequest.model_validate(request.model_dump() if isinstance(request, PlanningDataRequest) else request)
        start_count = self.maps.client.request_count if self.maps.client else 0
        if request.allow_online:
            try:
                client = self.maps._client()
            except MapDataError as error:
                return PlanningDataBundle(request_hash=self._request_hash(request), request=request,
                                          created_at=datetime.now(ZoneInfo("Asia/Shanghai")), status="unavailable", places=[], legs=[],
                                          issues=[DataIssue(code=error.code, message=str(error), retryable=error.retryable)])
            start_count = client.request_count
            # Budget applies to retries too and does not reset a reused client's cap.
            client._max_requests = min(client._initial_max_requests, start_count + request.max_requests)
        deadline = time.monotonic() + 75
        resolutions, results, issues, chosen = [], [], [], {}
        def issue(code, message, *, place=None, leg=None, field=None, blocking=True, retryable=False):
            issues.append(DataIssue(code=code, message=message, place_key=place, leg_index=leg,
                                    field=field, blocking=blocking, retryable=retryable))
        for query in request.places:
            try:
                if time.monotonic() > deadline:
                    raise MapDataError("本次供数时间预算已用完", code="time_budget", retryable=True)
                resolution = (self._resolve_nearby_candidates(query, chosen, request.allow_online,
                              lambda error: issue(error.code, str(error), place=query.key,
                                                  blocking=False, retryable=error.retryable))
                              if query.nearby_place_keys else self.resolve(query, allow_online=request.allow_online))
                now = datetime.now(ZoneInfo("Asia/Shanghai"))
                target_day = query.visit_date or request.visit_date
                resolution.candidates = [self._planning_view(p, now, target_day) for p in resolution.candidates]
                if resolution.status == "resolved":
                    poi = resolution.selected
                    if request.allow_online and query.enrich_details and poi.provider == "amap" and poi.provider_id:
                        try:
                            enriched = self.maps.enrich_poi(poi.id, "amap:" + poi.provider_id)
                            poi = project_poi_city(enriched, query.city) or poi
                        except MapDataError as error:
                            issue(error.code, str(error), place=query.key, field="details", blocking=False, retryable=error.retryable)
                    assessment = opening_for_date(poi, query.visit_date or request.visit_date)
                    resolution.opening = assessment
                    # Details may have been observed after resolve() finished.
                    now = datetime.now(ZoneInfo("Asia/Shanghai"))
                    def fresh_review(day):
                        return day is not None and 0 <= (now.date() - day).days <= 30 and 0 <= (target_day - now.date()).days <= 30
                    view = self._planning_view(poi, now, target_day)
                    qualities = {"coordinates": "provider_reported" if poi.longitude is not None else "unknown",
                                 "opening": assessment.quality,
                                 "ticket": "not_applicable" if poi.category == "meal" else "maintained" if view.ticket_cny is not None else "unknown",
                                 "reference_cost": "provider_reported" if view.reference_cost_cny is not None else "unknown" if poi.category == "meal" else "not_applicable",
                                 "suggested_minutes": "project_suggestion" if poi.suggested_minutes is not None else "unknown",
                                 "indoor_walking": "maintained" if poi.walking_minutes is not None and fresh_review(poi.walking_checked_on) else "unknown",
                                 "accessibility": "unknown", "dietary": "unknown", "reservation": "unknown"}
                    resolution.field_quality = qualities
                    # The planning view must not expose an expired price as current.
                    # Keep the historical value in the catalog, not as an actionable quote.
                    resolution.selected = view
                    resolution.candidates = [resolution.selected]
                    for field, quality in qualities.items():
                        if quality == "unknown":
                            issue("missing_field", assessment.reason if field == "opening" else "缺少可靠数据，未填写0或由模型推断",
                                  place=query.key, field=field, blocking=field in query.required_fields)
                    if assessment.status == "closed":
                        issue("place_closed", "该日期的现有开放规则为闭馆/关闭", place=query.key, field="opening")
                    if poi.entrance_location is None:
                        issue("entrance_unverified", "尚无入口坐标；路线可能使用地点中心坐标", place=query.key, field="entrance", blocking=False)
                    else:
                        issue("entrance_access_unverified", "供应商导航入口尚不能证明该门可供游客入场或具备无障碍通行条件", place=query.key, field="entrance", blocking=False)
                    chosen[query.key] = poi
                elif resolution.match_basis != "near_known_stops":
                    issue("ambiguous_place" if resolution.status == "ambiguous" else "no_reliable_match",
                          "需要选择候选或补充地点名称/地址；不自动选择搜索第一项", place=query.key)
            except MapDataError as error:
                resolution = PlaceResolution(key=query.key, query=query.query, city=query.city, status="unavailable")
                issue(error.code, str(error), place=query.key, retryable=error.retryable)
            resolutions.append(resolution)
        quick_comparison = request.revision == 2 and all(not q.enrich_details for q in request.places)
        for index, leg in enumerate(request.legs):
            if leg.from_key not in chosen or leg.to_key not in chosen:
                results.append(LegResult(index=index, status="unresolved"))
                issue("unresolved_endpoint", "先明确起终点再查询交通", leg=index)
                continue
            if leg.mode == "rail":
                results.append(LegResult(index=index, status="unsupported"))
                issue("unsupported_mode", "未接入独立铁路车次/余票服务", leg=index)
                continue
            try:
                if time.monotonic() > deadline:
                    raise MapDataError("本次供数时间预算已用完", code="time_budget", retryable=True)
                before = self.maps.client.request_count if self.maps.client else 0
                origin, destination = chosen[leg.from_key].id, chosen[leg.to_key].id
                route = self._local_route(origin, destination, leg, request.visit_date)
                if route is None and request.allow_online:
                    options = {"quick": True} if quick_comparison else {}
                    route = self.maps.route(origin, destination, mode=leg.mode,
                                            service_date=(leg.service_date or request.visit_date).isoformat(), departure_time=leg.departure_time,
                                            **options)
                if route is None:
                    raise MapDataError("离线目录中没有当前条件的有效路线", code="offline_route_missing")
                after = self.maps.client.request_count if self.maps.client else 0
                if route.duration_minutes is None:
                    results.append(LegResult(index=index, status="unavailable", route=route, cache_hit=after == before))
                    issue("route_duration_missing", "缺少交通耗时，无法验证该路段时序；不表示已确认不可达", leg=index, field="duration_minutes")
                    continue
                results.append(LegResult(index=index, status="available", route=route, cache_hit=after == before))
                if route.cost_cny is None:
                    issue("missing_field", "该路段费用未知，不能按0计入预算", leg=index, field="cost_cny", blocking=False)
                if route.quality != "verified":
                    issue("transport_estimate", "地图提供路网预测，不保证未来实际耗时/票价", leg=index, blocking=False)
            except MapDataError as error:
                results.append(LegResult(index=index, status="unavailable"))
                issue(error.code, str(error), leg=index,
                      field="duration_minutes" if error.code == "route_duration_missing" else None, retryable=error.retryable)
        if any(i.code == "ambiguous_place" for i in issues):
            status = "needs_clarification"
        elif not chosen:
            status = "unavailable"
        elif any(i.blocking for i in issues):
            status = "needs_data"
        else:
            status = "ready"
        return PlanningDataBundle(request_hash=self._request_hash(request), request=request,
                                  created_at=datetime.now(ZoneInfo("Asia/Shanghai")), status=status, places=resolutions,
                                  legs=results, issues=issues,
                                  external_requests=(self.maps.client.request_count if self.maps.client else 0) - start_count)

    def _local_route(self, origin, destination, leg, default_date):
        day = leg.service_date or default_date
        cached = self.maps.cached_route(origin, destination, mode=leg.mode,
                                       service_date=day.isoformat(), departure_time=leg.departure_time)
        if cached is not None:
            return cached
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        return next((route for route in self.catalog.get_routes(origin, destination, leg.mode)
                     if route.provider != "amap" and route.quality == "verified"
                     and route.valid_from <= day <= route.valid_until
                     and route.valid_from <= today <= route.valid_until
                     and (route.service_date is None or route.service_date == day)
                     and (leg.mode != "transit" or route.service_date == day and route.departure_time == leg.departure_time)), None)

    def prepare_for_run(self, trip_id, run_id, request, *, current_attempts_only=False):
        """Return frozen evidence, optionally reporting only attempts made by this call."""
        import json
        request = PlanningDataRequest.model_validate(request.model_dump() if isinstance(request, PlanningDataRequest) else request)
        with self.repository.lock:
            row = self.repository.connection.execute("SELECT payload FROM planning_input_snapshots WHERE trip_id=? AND run_id=?", (trip_id, run_id)).fetchone()
        if not row:
            raise ValueError("任务快照不存在；必须由C先创建合法规划任务")
        snapshot = json.loads(row[0])
        trip = snapshot["trip"]
        start = date.fromisoformat(trip["start_date"])
        end = date.fromisoformat(trip["end_date"]) if trip.get("end_date") else start
        cities = {normalize_city(city["city"]) for city in trip["cities"]}
        if not start <= request.visit_date <= end or any(q.city not in cities or not start <= (q.visit_date or request.visit_date) <= end for q in request.places):
            raise ValueError("供数日期或城市超出冻结旅行范围")
        if any(not start <= (leg.service_date or request.visit_date) <= end for leg in request.legs):
            raise ValueError("交通日期超出冻结旅行范围")
        digest = self._request_hash(request)
        stored = self.data.find_bundle(trip_id, run_id, digest)
        attempts = 0
        if stored is None:
            bundle = self.prepare(request)
            attempts = bundle.external_requests
            stored = self.data.save_bundle(trip_id, run_id, digest, bundle.model_dump(mode="json"))
        evidence = PlanningDataBundle.model_validate(stored)
        if current_attempts_only:
            return evidence.model_copy(update={"external_requests": attempts})
        return evidence
