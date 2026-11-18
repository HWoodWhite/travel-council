"""Bounded, explicit acquisition for B/maintainers; reads can use local cache.

No public unauthenticated refresh endpoint and no all-country route matrix.
"""
from datetime import datetime
import re
import unicodedata
from zoneinfo import ZoneInfo

from ..repositories.catalog_repository import CatalogRepository
from ..repositories.planning_data_repository import PlanningDataRepository
from ..schemas.catalog import CatalogImport, YANJI_MUSEUM_AMAP_ID, YANJI_MUSEUM_MCT_ID, normalize_city
from .amap_catalog import AmapCatalogClient, MapDataError

CITY_QUERIES = {
    "attraction": "风景名胜", "museum": "博物馆", "park": "公园",
    "meal": "餐厅", "hotel": "酒店", "transport": "地铁站",
}


def matching_identity(local, mapped):
    """Unique exact name/known alias plus compatible geography; never fuzzy rank."""
    if local.id == YANJI_MUSEUM_MCT_ID and mapped.provider_id == YANJI_MUSEUM_AMAP_ID:
        # Official attraction-directory label and the mapped museum refer to the
        # same museum in Yanji's sports precinct (吉林省文旅厅延边博物馆目录).
        return (local.name == "吉林省延边朝鲜族自治州延吉市延边博物馆景区"
                and local.province == mapped.province == "吉林" and mapped.provider == "amap"
                and normalize_city(mapped.city or "") == "延边朝鲜族自治州" and mapped.district == "延吉市"
                and mapped.category == "museum" and mapped.name == "延边博物馆")

    def normalized(value):
        return re.sub(r"[\s·•()（）,，\-—_]+", "", unicodedata.normalize("NFKC", value or "")).casefold()
    names = {normalized(n) for n in [local.name, *local.aliases]}
    alternatives = {normalized(n) for n in [mapped.name, *mapped.aliases]}
    names_match = names.intersection(alternatives) - {""}
    reviewed_category_overlap = ({local.category, mapped.category} == {"museum", "attraction"}
                                 and bool(local.address and mapped.address)
                                 and bool({normalized(n) for n in local.aliases}.intersection(alternatives) - {""}))
    if (not names_match or normalize_city(local.city or "") != normalize_city(mapped.city or "")
            or local.category != mapped.category and not reviewed_category_overlap):
        return False
    for field in ("province", "district"):
        left, right = getattr(local, field), getattr(mapped, field)
        if left and right and normalized(left) != normalized(right):
            return False
    if local.address and mapped.address:
        def address(poi):
            # Navigation hints are not part of the postal address. Preserve
            # other qualifiers (e.g. floor/branch) and the original source text.
            value = normalized(re.sub(r"[（(][^）)]*(?:地铁|步行|导航|附近)[^）)]*[）)]", "", poi.address))
            if poi.city:
                value = re.sub(r"^" + re.escape(normalized(poi.city)) + r"市?", "", value)
            if poi.district:
                value = value.removeprefix(normalized(poi.district))
            return value
        left, right = address(local), address(mapped)
        if not left or not right or (left not in right and right not in left):
            return False
        if reviewed_category_overlap and not (re.search(r"\d+号", left) and re.search(r"\d+号", right)):
            return False
    return True


class MapDataService:
    def __init__(self, repository, client=None, *, ttl_seconds=3600):
        if ttl_seconds <= 0:
            raise ValueError("缓存期限须大于0")
        self.catalog = CatalogRepository(repository)
        self.client = client
        self.ttl_seconds = ttl_seconds
        self.data = PlanningDataRepository(repository)

    def _client(self):
        if self.client is None:
            import os
            from .map_usage import MapUsage
            self.client = AmapCatalogClient(os.getenv("AMAP_WEB_SERVICE_KEY"), usage=MapUsage(self.catalog.repository))
        return self.client

    def refresh_city(self, city, *, categories=None, max_pages=8):
        categories = list(CITY_QUERIES) if categories is None else categories
        if not categories or any(c not in CITY_QUERIES for c in categories):
            raise MapDataError("类别不支持；可用 attraction/museum/park/meal/hotel/transport")
        request_start = self._client().request_count
        pois = {}
        for category in dict.fromkeys(categories):
            for poi in self._client().search_pois(city, CITY_QUERIES[category], max_pages=max_pages, category=category):
                pois[poi.id] = self._preserve_reviewed_fields(poi)
        result = self.catalog.import_catalog(CatalogImport(pois=list(pois.values())))
        return {**result, "city": city, "categories": categories,
                "requests": self._client().request_count - request_start, "exhaustive": False,
                "note": "每类最多200条，达到接口结果上限时应按区县或关键词细分，不能声称已采全集"}

    def search_and_store(self, city, keyword, *, max_pages=8):
        pois = self._client().search_pois(city, keyword, max_pages=max_pages)
        return self.catalog.import_catalog(CatalogImport(pois=[self._preserve_reviewed_fields(p) for p in pois]))

    def search(self, city, keyword, *, max_pages=1, refresh=False):
        from ..schemas.catalog import Poi
        key = self.data.request_hash({"kind": "search-v3", "city": city, "keyword": keyword, "max_pages": max_pages})
        cached = self.data.cache_get(key) if not refresh else None
        if cached is not None:
            return [Poi.model_validate(p) for p in cached]
        pois = self._client().search_pois(city, keyword, max_pages=max_pages)
        pois = [self._preserve_reviewed_fields(p) for p in pois]
        self.catalog.import_catalog(CatalogImport(pois=pois))
        self.data.cache_put(key, [p.model_dump(mode="json") for p in pois], 3600 if pois else 300)
        return pois

    def nearby(self, poi_id, *, category="meal", radius=500, allow_online=False):
        from math import radians, sin, cos, asin, sqrt
        from ..schemas.catalog import Poi
        origin = self.catalog.get_poi(self.data.canonical_id(poi_id))
        if origin is None or origin.coordinate_system != "GCJ-02":
            raise MapDataError("周边查询需要已确认的GCJ-02地点", code="invalid_input")
        if category not in CITY_QUERIES or not 1 <= radius <= 5000:
            raise MapDataError("周边类别或半径无效", code="invalid_input")
        key = self.data.request_hash({"kind": "nearby-v3", "location": [origin.longitude, origin.latitude], "category": category, "radius": radius})
        cached = self.data.cache_get(key)
        if cached is not None:
            pois, scope = [Poi.model_validate(p) for p in cached], "provider_cached"
        elif allow_online:
            pois = self._client().nearby(origin.city, (origin.longitude, origin.latitude), keyword=CITY_QUERIES[category], radius=radius)
            self.catalog.import_catalog(CatalogImport(pois=[self._preserve_reviewed_fields(p) for p in pois]))
            self.data.cache_put(key, [p.model_dump(mode="json") for p in pois], 3600)
            scope = "provider_bounded_query"
        else:
            pois, offset = [], 0
            while True:
                batch = self.catalog.list_pois(origin.city, category=category, limit=200, offset=offset)
                pois.extend(batch)
                if len(batch) < 200:
                    break
                offset += 200
            scope = "local_catalog_only"
        found = []
        for poi in pois:
            if poi.category != category or poi.longitude is None or poi.coordinate_system != "GCJ-02":
                continue
            a, b = radians(poi.latitude-origin.latitude), radians(poi.longitude-origin.longitude)
            distance = round(6371000 * 2 * asin(min(1, sqrt(sin(a/2)**2 + cos(radians(origin.latitude))*cos(radians(poi.latitude))*sin(b/2)**2))))
            if distance <= radius:
                found.append({"poi": poi.model_dump(mode="json"), "distance_meters": distance})
        return {"scope": scope, "exhaustive": False, "radius_meters": radius, "distance_kind": "straight_line_not_walking_route",
                "items": sorted(found, key=lambda x: x["distance_meters"]),
                "missing": ["饮食/过敏证据", "实时价格/余位", "无障碍可达性"]}

    def _preserve_reviewed_fields(self, incoming):
        existing = self.catalog.get_poi(incoming.id)
        if existing is None:
            return incoming
        changes = incoming.model_dump(exclude_none=True)
        for field in ("reference_cost_cny", "reference_cost_observed_at", "reference_cost_source"):
            changes[field] = getattr(incoming, field)
        for field in ("ticket_cny", "ticket_checked_on", "suggested_minutes", "walking_minutes", "walking_checked_on", "opening", "date_reviews", "aliases", "scenic_grade", "tags", "notes"):
            changes.pop(field, None)
        changes["id"] = existing.id
        if incoming.id != existing.id:
            changes["name"] = existing.name
            changes["aliases"] = list(dict.fromkeys(existing.aliases + incoming.aliases +
                                                   ([incoming.name] if incoming.name != existing.name else [])))
        changes["sources"] = existing.sources + [s for s in incoming.sources if s not in existing.sources]
        return existing.model_copy(update=changes)

    def enrich_poi(self, poi_id, amap_id, *, match_basis=None):
        """Enrich an explicit ID; automated identity matches are rechecked on details."""
        existing = self.catalog.get_poi(poi_id)
        if existing is None:
            raise MapDataError("待补全地点不存在")
        provider_id = "amap:" + amap_id.removeprefix("amap:")
        linked = self.data.canonical_id(provider_id)
        if linked != provider_id and linked != existing.id:
            raise MapDataError("该地图ID已关联其他地点，请先人工复核；未覆盖当前地点", code="invalid_selection")
        from ..schemas.catalog import Poi
        key = self.data.request_hash({"kind": "details-v4", "id": provider_id})
        cached = self.data.cache_get(key)
        details = Poi.model_validate(cached) if cached else self._client().details(amap_id)
        if not cached:
            self.data.cache_put(key, details.model_dump(mode="json"), 86400)
        if existing.province and details.province:
            expected = "新疆" if existing.province == "兵团" else existing.province
            if not details.province.startswith(expected):
                raise MapDataError("地点所属省区不一致，请人工核对匹配关系")
        if existing.city and normalize_city(details.city or "") != normalize_city(existing.city):
            raise MapDataError("地点所属城市不一致，请人工核对匹配关系")
        if match_basis and not matching_identity(existing, details):
            raise MapDataError("地点详情与候选身份不一致，请重新核对；未补全或建立关联", code="invalid_selection")
        changes = {field: getattr(details, field) for field in (
            "address", "longitude", "latitude", "coordinate_system", "provider", "provider_id", "provider_typecode", "adcode", "district", "opening_hours_text",
            "observed_at", "details_observed_at", "parent_poi_id", "entrance_location", "exit_location"
        ) if getattr(details, field) is not None}
        changes["aliases"] = list(dict.fromkeys(existing.aliases + details.aliases))
        # Missing fields in a new detail response must not renew old observations.
        for field in ("opening_hours_text", "opening_hours_today_text", "entrance_location", "exit_location", "parent_poi_id"):
            changes[field] = getattr(details, field)
        for field in ("reference_cost_cny", "reference_cost_observed_at", "reference_cost_source"):
            changes[field] = getattr(details, field)
        if not existing.city:
            changes["city"] = details.city
        if not existing.province:
            changes["province"] = details.province
        changes["sources"] = existing.sources + [s for s in details.sources if s not in existing.sources]
        enriched = existing.model_copy(update=changes)
        self.catalog.import_catalog(CatalogImport(pois=[enriched]))
        self.data.link(provider_id, poi_id, review_note=match_basis or "维护人员显式核对地点ID，或相同供应商ID")
        return enriched

    def cached_route(self, origin_id, destination_id, *, mode="walking", service_date=None, departure_time=None):
        """Read only; coordinates must still match the cached acquisition."""
        if mode not in {"walking", "driving", "transit"}:
            raise MapDataError("mode须为walking/driving/transit")
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        travel_date = datetime.strptime(service_date, "%Y-%m-%d").date() if service_date else now.date()
        origin, destination = self.catalog.get_poi(origin_id), self.catalog.get_poi(destination_id)
        if origin is None or destination is None:
            raise MapDataError("起终点不存在")
        origin_point = origin.exit_location or origin.entrance_location or (origin.longitude, origin.latitude)
        destination_point = destination.entrance_location or (destination.longitude, destination.latitude)
        for cached in self.catalog.get_routes(origin_id, destination_id, mode):
            age = (now - cached.observed_at).total_seconds() if cached.observed_at else None
            if (cached.provider == "amap" and age is not None and 0 <= age <= self.ttl_seconds
                    and cached.service_date == travel_date and cached.departure_time == departure_time
                    and cached.origin_location_used == origin_point and cached.destination_location_used == destination_point
                    and cached.valid_from <= now.date() <= cached.valid_until):
                return cached
        return None

    def route(self, origin_id, destination_id, *, mode="walking", service_date=None, departure_time=None, refresh=False, quick=False):
        if not refresh:
            cached = self.cached_route(origin_id, destination_id, mode=mode, service_date=service_date, departure_time=departure_time)
            if cached is not None:
                return cached
        origin, destination = self.catalog.get_poi(origin_id), self.catalog.get_poi(destination_id)
        if origin is None or destination is None:
            raise MapDataError("起终点不存在")
        options = {"quick": True} if quick else {}
        route = self._client().route(origin, destination, mode=mode,
                                     service_date=service_date, departure_time=departure_time, **options)
        self.catalog.import_catalog(CatalogImport(routes=[route]))
        return route

    def route_matrix(self, ids, *, modes=None, all_pairs=False, max_requests=50):
        ids = list(dict.fromkeys(ids))
        modes = list(dict.fromkeys(modes or ["transit"]))
        if not 2 <= len(ids) <= 10 or any(mode not in {"walking", "driving", "transit"} for mode in modes):
            raise MapDataError("每批2–10个不同地点；交通方式须有效")
        pairs = [(a, b) for a in ids for b in ids if a != b] if all_pairs else list(zip(ids, ids[1:]))
        if len(pairs) * len(modes) > max_requests:
            raise MapDataError("矩阵超过请求预算；请改用相邻节点或减少地点/交通方式")
        return [self.route(a, b, mode=mode) for a, b in pairs for mode in modes]
