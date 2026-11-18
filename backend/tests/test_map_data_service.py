from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas.catalog import CatalogImport, Poi
from app.services.amap_catalog import AmapCatalogClient, MapDataError
from app.services.map_data_service import MapDataService


def poi_data(index=0):
    return {"id": f"B{index:05}", "name": f"地点{index}", "cityname": "广州市", "pname": "广东省",
            "adname": "天河区", "adcode": "440106", "address": "示例路1号", "location": "113.3,23.1", "typecode": "050100"}


@pytest.fixture
def repo(tmp_path):
    repository = SQLiteRepository(tmp_path / "maps.db")
    yield repository
    repository.connection.close()


def test_pagination_dedup_and_request_budget():
    pages = []
    def handler(request):
        page = int(request.url.params["page"])
        pages.append(page)
        return httpx.Response(200, json={"status": "1", "pois": [poi_data(i) for i in range(25)] if page == 1 else [poi_data(24), poi_data(25)]})
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler))
    pois = client.search_pois("广州", "餐厅")
    assert len(pois) == 26 and pages == [1, 2]
    assert pois[0].city == "广州" and pois[0].category == "meal"
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler), max_requests=1)
    with pytest.raises(MapDataError, match="预算"):
        client.search_pois("广州", "餐厅")


def test_refresh_city_is_atomic_on_later_provider_failure(repo):
    def handler(request):
        if request.url.params["keywords"] == "餐厅":
            return httpx.Response(200, json={"status": "0"})
        return httpx.Response(200, json={"status": "1", "pois": [poi_data()]})
    service = MapDataService(repo, AmapCatalogClient("test-key", transport=httpx.MockTransport(handler)))
    with pytest.raises(MapDataError):
        service.refresh_city("广州", categories=["attraction", "meal"])
    assert service.catalog.coverage()["pois"] == 0


def test_refresh_preserves_reviewed_ticket_and_hours(repo):
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"status": "1", "pois": [poi_data()]})))
    service = MapDataService(repo, client)
    service.refresh_city("广州", categories=["meal"])
    old = service.catalog.get_poi("amap:B00000").model_copy(update={"ticket_cny": 10, "suggested_minutes": 60})
    service.catalog.import_catalog(CatalogImport(pois=[old]))
    service.refresh_city("广州", categories=["meal"])
    assert service.catalog.get_poi(old.id).ticket_cny == 10


@pytest.mark.parametrize("mode", ["walking", "driving", "transit"])
def test_routing_units_fares_walks_and_cache(repo, mode):
    calls = []
    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("place/text"):
            return httpx.Response(200, json={"status": "1", "pois": [poi_data(0), poi_data(1)]})
        route = {"duration": "601", "distance": "1000", "cost": "3", "segments": [
            {"walking": {"duration": "61"}}, {"walking": []}]}
        return httpx.Response(200, json={"status": "1", "route": {"paths": [route], "transits": [route]}})
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler))
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=client.search_pois("广州", "地点")))
    service = MapDataService(repo, client)
    route = service.route("amap:B00000", "amap:B00001", mode=mode)
    assert route.duration_minutes == 11
    assert route.cost_cny == ({"walking": 0, "transit": 3, "driving": None}[mode])
    assert route.walking_minutes == ({"walking": 11, "transit": 2, "driving": None}[mode])
    count = len(calls)
    assert service.route("amap:B00000", "amap:B00001", mode=mode) == route
    assert len(calls) == count
    expired = route.model_copy(update={"observed_at": datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(hours=2)})
    catalog.import_catalog(CatalogImport(routes=[expired]))
    service.route("amap:B00000", "amap:B00001", mode=mode)
    assert len(calls) == count + 1
    if mode == "transit":
        timed = service.route("amap:B00000", "amap:B00001", mode=mode, departure_time="18:00")
        assert timed.departure_time == "18:00" and len(calls) == count + 2
        assert service.route("amap:B00000", "amap:B00001", mode=mode, departure_time="18:00") == timed
        assert len(calls) == count + 2


def test_route_budget_rejected_before_any_external_call(repo):
    service = MapDataService(repo)
    with pytest.raises(MapDataError, match="预算"):
        service.route_matrix([str(i) for i in range(10)], all_pairs=True, modes=["transit"])


def test_missing_transit_segments_do_not_become_zero_walking():
    def handler(request):
        if request.url.path.endswith("place/text"):
            return httpx.Response(200, json={"status": "1", "pois": [poi_data(0), poi_data(1)]})
        return httpx.Response(200, json={"status": "1", "route": {"transits": [{"duration": "600", "segments": []}]}})
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler))
    origin, destination = client.search_pois("广州", "地点")
    route = client.route(origin, destination, mode="transit")
    assert route.walking_minutes is None and route.cost_cny is None


def test_explicit_detail_enrichment_keeps_canonical_id_and_fee(repo):
    def handler(request):
        assert request.url.path == "/v5/place/detail"
        return httpx.Response(200, json={"status": "1", "pois": [{**poi_data(), "business": {
            "opentime_week": "周一至周日09:00-17:00", "opentime_today": "10:00-16:00", "cost": "100"}}]})
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler))
    catalog = CatalogRepository(repo)
    original = Poi(id="mct:canonical", name="人工核对过的地点", city="广州", ticket_cny=10,
                   sources=[{"url": "https://sjfw.mct.gov.cn/site/dataservice/base", "checked_on": "2026-11-12", "note": "名录"}])
    catalog.import_catalog(CatalogImport(pois=[original]))
    enriched = MapDataService(repo, client).enrich_poi(original.id, "amap:B00000")
    assert enriched.id == original.id and enriched.ticket_cny == 10
    assert enriched.longitude == 113.3
    assert enriched.province == "广东"
    assert enriched.opening is None and enriched.opening_hours_text
    assert enriched.opening_hours_today_text == "10:00-16:00"
    assert catalog.get_poi(original.id).opening_hours_today_text == "10:00-16:00"
    assert catalog.coverage()["pois"] == 1
    repeated = MapDataService(repo, client).enrich_poi(original.id, "amap:B00000")
    assert repeated == enriched


def test_city_collection_reports_own_requests_and_rejects_empty_categories(repo):
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"status": "1", "pois": [poi_data()]})))
    service = MapDataService(repo, client)
    for _ in range(2):
        result = service.refresh_city("广州", categories=["meal"], max_pages=1)
        assert result["requests"] == 1
    assert client.request_count == 2 and service.catalog.coverage()["pois"] == 1
    with pytest.raises(MapDataError, match="类别"):
        service.refresh_city("广州", categories=[])
    assert client.request_count == 2


def test_new_detail_without_hours_does_not_renew_old_opening(repo):
    from app.services.opening_service import opening_for_date
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    original = Poi(id="amap:B00000",name="地点",city="广州",opening_hours_text="周一至周日09:00-17:00",
                   opening_hours_today_text="09:00-17:00",
                   details_observed_at=now-timedelta(days=40),entrance_location=(113.3,23.1),coordinate_system="GCJ-02",
                   longitude=113.3,latitude=23.1,ticket_cny=10,
                   sources=[{"url":"https://example.com/source","checked_on":now.date(),"note":"测试来源"}])
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[original]))
    client = AmapCatalogClient("test",transport=httpx.MockTransport(
        lambda r:httpx.Response(200,json={"status":"1","pois":[poi_data()]})))
    updated = MapDataService(repo,client).enrich_poi(original.id,original.id)
    assert updated.opening_hours_text is None and updated.entrance_location is None
    assert updated.opening_hours_today_text is None
    assert opening_for_date(updated,now.date()).status == "unknown"
    assert updated.ticket_cny == 10


def test_route_cache_is_invalidated_when_navigation_point_changes(repo):
    calls = []
    def handler(request):
        calls.append(request)
        if request.url.path.endswith("place/text"):
            return httpx.Response(200,json={"status":"1","pois":[poi_data(0),poi_data(1)]})
        return httpx.Response(200,json={"status":"1","route":{"paths":[{"duration":"600","distance":"1000"}]}})
    client = AmapCatalogClient("test",transport=httpx.MockTransport(handler))
    service = MapDataService(repo,client)
    service.catalog.import_catalog(CatalogImport(pois=client.search_pois("广州","地点")))
    service.route("amap:B00000","amap:B00001")
    destination = service.catalog.get_poi("amap:B00001").model_copy(update={"entrance_location":(113.31,23.11)})
    service.catalog.import_catalog(CatalogImport(pois=[destination]))
    before = len(calls)
    assert service.cached_route("amap:B00000","amap:B00001") is None and len(calls) == before
    updated = service.route("amap:B00000","amap:B00001")
    assert len(calls) == before+1 and updated.destination_location_used == (113.31,23.11)


def test_enrichment_rejects_conflicting_reviewed_link_before_writing(repo):
    from app.repositories.planning_data_repository import PlanningDataRepository
    source = {"url":"https://example.com/review","checked_on":"2026-11-13","note":"测试来源"}
    places = [Poi(id=i,name=i,city="广州",address="保留地址",sources=[source]) for i in ("canonical:a","canonical:b")]
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=places))
    PlanningDataRepository(repo).link("amap:B00000",places[0].id)
    client = AmapCatalogClient("test",transport=httpx.MockTransport(
        lambda r:httpx.Response(200,json={"status":"1","pois":[poi_data()]})))
    with pytest.raises(MapDataError) as failure:
        MapDataService(repo,client).enrich_poi(places[1].id,"B00000")
    assert failure.value.code == "invalid_selection" and client.request_count == 0
    assert catalog.get_poi(places[1].id) == places[1]
