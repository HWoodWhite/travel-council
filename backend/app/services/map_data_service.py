"""Bounded, explicit acquisition for B/maintainers; reads can use local cache.

No public unauthenticated refresh endpoint and no all-country route matrix.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from ..repositories.catalog_repository import CatalogRepository
from ..schemas.catalog import CatalogImport
from .amap_catalog import AmapCatalogClient, MapDataError

CITY_QUERIES = {
    "attraction": "风景名胜", "museum": "博物馆", "park": "公园",
    "meal": "餐厅", "hotel": "酒店", "transport": "地铁站",
}


class MapDataService:
    def __init__(self, repository, client=None, *, ttl_seconds=3600):
        if ttl_seconds <= 0:
            raise ValueError("缓存期限须大于0")
        self.catalog = CatalogRepository(repository)
        self.client = client
        self.ttl_seconds = ttl_seconds

    def _client(self):
        if self.client is None:
            import os
            self.client = AmapCatalogClient(os.getenv("AMAP_WEB_SERVICE_KEY"))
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

    def _preserve_reviewed_fields(self, incoming):
        existing = self.catalog.get_poi(incoming.id)
        if existing is None:
            return incoming
        changes = incoming.model_dump(exclude_none=True)
        for field in ("ticket_cny", "suggested_minutes", "walking_minutes", "opening", "scenic_grade", "tags", "notes"):
            changes.pop(field, None)
        changes["sources"] = existing.sources + [s for s in incoming.sources if s not in existing.sources]
        return existing.model_copy(update=changes)

    def enrich_poi(self, poi_id, amap_id):
        """A maintainer supplies an explicit match; never silently picks first hit."""
        existing = self.catalog.get_poi(poi_id)
        if existing is None:
            raise MapDataError("待补全地点不存在")
        details = self._client().details(amap_id)
        if existing.province and details.province:
            expected = "新疆" if existing.province == "兵团" else existing.province
            if not details.province.startswith(expected):
                raise MapDataError("地点所属省区不一致，请人工核对匹配关系")
        if existing.city and details.city != existing.city:
            raise MapDataError("地点所属城市不一致，请人工核对匹配关系")
        changes = {field: getattr(details, field) for field in (
            "address", "longitude", "latitude", "coordinate_system", "provider", "provider_id", "adcode", "district", "opening_hours_text"
        ) if getattr(details, field) is not None}
        if not existing.city:
            changes["city"] = details.city
        if not existing.province:
            changes["province"] = details.province
        changes["sources"] = existing.sources + [s for s in details.sources if s not in existing.sources]
        enriched = existing.model_copy(update=changes)
        self.catalog.import_catalog(CatalogImport(pois=[enriched]))
        return enriched

    def route(self, origin_id, destination_id, *, mode="walking", service_date=None, departure_time=None, refresh=False):
        if mode not in {"walking", "driving", "transit"}:
            raise MapDataError("mode须为walking/driving/transit")
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        travel_date = datetime.strptime(service_date, "%Y-%m-%d").date() if service_date else now.date()
        for cached in self.catalog.get_routes(origin_id, destination_id, mode):
            age = (now - cached.observed_at).total_seconds() if cached.observed_at else None
            if (not refresh and cached.provider == "amap" and age is not None and 0 <= age <= self.ttl_seconds
                    and cached.service_date == travel_date and cached.departure_time == departure_time
                    and cached.valid_from <= now.date() <= cached.valid_until):
                return cached
        origin, destination = self.catalog.get_poi(origin_id), self.catalog.get_poi(destination_id)
        if origin is None or destination is None:
            raise MapDataError("起终点不存在")
        route = self._client().route(origin, destination, mode=mode,
                                     service_date=travel_date if service_date is not None else None, departure_time=departure_time)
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
