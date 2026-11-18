from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.repositories.sqlite_repository import SQLiteRepository
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.planning_data_repository import PlanningDataRepository
from app.schemas import Plan, PlanDay, TimelineNode
from app.schemas.catalog import (
    CatalogImport, CHANGBAISHAN_CORE_MCT_ID, OpeningRule, Poi, Route,
    YANJI_MUSEUM_AMAP_ID, YANJI_MUSEUM_MCT_ID,
)
from app.schemas.planning_data import PlaceQuery, PlanningDataRequest, LegQuery
from app.services.amap_catalog import AmapCatalogClient, MapDataError
from app.services.b_planning_provider import BPlanningProvider
from app.services.itinerary_logistics import add_logistics
from app.services.map_data_service import MapDataService
from app.services.map_usage import MapUsage, MapUsageLimit
from app.services.opening_service import opening_for_date
from app.services.planning_data_service import PlanningDataService
from app.services.planning_port import PlanningInput
from test_business_persistence import make_service, create_trip
from app.schemas.business import RunRequest


NOW = datetime.now(ZoneInfo("Asia/Shanghai"))


@pytest.fixture
def repo(tmp_path):
    result = SQLiteRepository(tmp_path / "data.db")
    yield result
    result.connection.close()


def poi(name="故宫博物院", identifier="amap:B00001", **kw):
    return Poi(id=identifier, name=name, city="北京", category="museum", longitude=116.397, latitude=39.917,
               coordinate_system="GCJ-02", provider="amap", provider_id=identifier.removeprefix("amap:"),
               observed_at=NOW, details_observed_at=NOW, sources=[{"url": "https://example.com/public-evidence", "checked_on": NOW.date(), "note": "测试证据"}], **kw)


@pytest.mark.parametrize("text,windows", [
    ("09:00-17:00", [("09:00", "17:00")]),
    ("9:00–12:00 14:00-17:00", [("09:00", "12:00"), ("14:00", "17:00")]),
])
def test_plain_provider_weekly_windows_are_usable(text, windows):
    p = poi(opening_hours_text=text)
    result = opening_for_date(p, NOW.date() + timedelta(days=1), today=NOW.date())
    assert result.status == "known" and result.windows == windows
    assert result.quality == "provider_reported"


def test_provider_today_hours_override_weekly_only_for_the_observed_day():
    p = poi(opening_hours_text="09:00-17:00", opening_hours_today_text="10:00-16:00")
    today = NOW.date()
    assert opening_for_date(p, today, today=today).windows == [("10:00", "16:00")]
    assert opening_for_date(p, today + timedelta(days=1), today=today).windows == [("09:00", "17:00")]
    p.opening_hours_text = None
    assert opening_for_date(p, today + timedelta(days=1), today=today).status == "unknown"
    # Yesterday's "today" value must never renew itself at midnight.
    assert opening_for_date(p, today + timedelta(days=1), today=today + timedelta(days=1)).status == "unknown"


@pytest.mark.parametrize("day,expected", [("2026-11-16", "known"), ("2026-11-17", "closed"),
                                         ("2026-11-18", "known")])
def test_provider_weekday_list_and_prefixed_last_entry(day, expected):
    target = date.fromisoformat(day)
    p = poi(opening_hours_text="周一, 周三至周日 09:00-18:00，最晚进入17:00；周二全天关闭")
    p.details_observed_at = datetime.combine(target, datetime.min.time(), ZoneInfo("Asia/Shanghai"))
    result = opening_for_date(p, target, today=target)
    assert result.status == expected
    if expected == "known":
        assert result.windows == [("09:00", "18:00")] and result.last_entry == "17:00"


def test_last_entry_only_uses_applicable_weekday_and_keeps_holiday_exception():
    target = date(2026, 11, 18)
    p = poi(opening_hours_text="周一09:00-18:00，17:00停止入场；周三09:00-17:00，最晚进入16:00")
    p.details_observed_at = datetime(2026, 11, 18, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert opening_for_date(p, target, today=target).last_entry == "16:00"
    p.opening_hours_text += "（法定节假日除外）"
    result = opening_for_date(p, target, today=target)
    assert result.status == "unknown" and result.exception_review_required


@pytest.mark.parametrize("text,status", [("暂停营业", "closed"), ("临时开放09:00-17:00，以公告为准", "unknown"),
                                       ("09:00-25:00", "unknown"), ("22:00-02:00", "unknown")])
def test_today_hours_preserve_closures_exceptions_and_invalid_times(text, status):
    p = poi(opening_hours_text="09:00-17:00", opening_hours_today_text=text)
    assert opening_for_date(p, NOW.date(), today=NOW.date()).status == status


def raw(name="故宫博物院", identifier="B00001", **kw):
    return {"id": identifier, "name": name, "cityname": "北京市", "pname": "北京市", "adname": "东城区",
            "address": "测试地址", "location": "116.397,39.917", "type": "科教文化服务;博物馆", "typecode": "140100", **kw}


def request(**kw):
    return PlanningDataRequest(visit_date=NOW.date(), places=[PlaceQuery(key="palace", city="北京", query="故宫博物院", required_fields=["coordinates"])], **kw)


def test_unique_place_search_details_cache_and_unknown_fields(repo):
    calls = []
    def handler(r):
        calls.append(r.url.path)
        if r.url.path.endswith("place/text"):
            return httpx.Response(200, json={"status": "1", "pois": [raw(), raw("故宫博物院-午门", "B00002")]})
        return httpx.Response(200, json={"status": "1", "pois": [raw(business={"opentime_week": "周一至周日09:00-17:00", "cost": "100"}, navi={"entr_location": "116.398,39.916"})]})
    service = PlanningDataService(repo, AmapCatalogClient("never-print", transport=httpx.MockTransport(handler)))
    result = service.prepare(request(allow_online=True))
    assert result.status == "ready" and result.external_requests == 2
    selected = result.places[0].selected
    assert selected.ticket_cny is None and selected.entrance_location == (116.398,39.916)
    assert result.places[0].opening.status == "known"
    assert any(i.field == "ticket" and not i.blocking for i in result.issues)
    repeated = service.prepare(request(allow_online=True))
    assert repeated.external_requests == 0 and len(calls) == 2


def test_ambiguous_short_name_and_unrelated_company_are_not_resolved(repo):
    def handler(r):
        pois = [raw("长隆欢乐世界", "B001", type="体育休闲服务;游乐场", typecode="080501"), raw("长隆野生动物世界", "B002")]
        if "不存在" in r.url.params["keywords"]:
            pois = [raw("智游公司", "B003", type="公司企业", typecode="170000")]
        return httpx.Response(200, json={"status": "1", "pois": pois})
    client = AmapCatalogClient("test", transport=httpx.MockTransport(handler))
    service = PlanningDataService(repo, client)
    ambiguous = service.resolve(PlaceQuery(key="x", city="北京", query="长隆"), allow_online=True)
    assert ambiguous.status == "ambiguous" and ambiguous.selected is None
    assert ambiguous.candidates[0].category != "other"
    missing = service.resolve(PlaceQuery(key="x", city="北京", query="智游不存在"), allow_online=True)
    assert missing.status == "not_found" and not missing.candidates


def test_local_museum_requires_confirmation_of_attraction_instead_of_same_name_hotspot(repo):
    from app.services.b_planning_provider import BPlanningProvider
    local = Poi(id="local:chen", name="陈家祠", city="广州", category="museum",
                address="中山七路", sources=poi().sources)
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[local]))
    def handler(r):
        records = [raw("陈家祠", "HOTSPOT", type="地名地址信息;热点地名", typecode="190700"),
                   raw("陈家祠堂", "ATTRACTION", type="风景名胜;风景名胜", typecode="110000")]
        for record in records:
            record.update(cityname="广州市", pname="广东省", adname="荔湾区",
                          address="中山七路恩龙里34号", location="113.245158,23.126692")
        return httpx.Response(200, json={"status": "1", "pois": records})
    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    result = service.resolve(PlaceQuery(key="p0", query="陈家祠", city="广州", categories=["museum"],
                                        selected_poi_id=local.id), allow_online=True)
    assert result.status == "ambiguous" and result.selected is None
    assert [p.id for p in result.candidates] == ["amap:ATTRACTION"]
    assert service.catalog.get_poi(local.id).longitude is None
    assert service.data.canonical_id("amap:ATTRACTION") == "amap:ATTRACTION"
    assert service.catalog.get_poi("amap:HOTSPOT").provider_typecode == "190700"
    questions = BPlanningProvider._questions(type("Bundle", (), {"places": [result]})())
    assert questions[0].option_effects[0].replace_must_visit == {"陈家祠": "amap:ATTRACTION"}
    assert "中山七路恩龙里34号" in questions[0].options[0]
    # Explicitly selecting the actual attraction resolves it on the next call.
    confirmed = service.resolve(PlaceQuery(key="p0", query="陈家祠堂", city="广州", categories=["attraction"],
                                           selected_poi_id="amap:ATTRACTION"), allow_online=True)
    assert confirmed.status == "resolved" and confirmed.selected.name == "陈家祠堂"


def test_provider_classification_survives_official_catalog_refresh(repo):
    catalog = CatalogRepository(repo)
    observed = poi(provider_typecode="140100", opening_hours_today_text="09:00-17:00").model_copy(update={"id": "mct:1"})
    catalog.import_catalog(CatalogImport(pois=[observed]))
    imported = observed.model_copy(update={"provider": "mct", "provider_id": None,
                                           "provider_typecode": None, "opening_hours_today_text": None})
    catalog.import_catalog(CatalogImport(pois=[imported]), preserve_enrichment=True)
    refreshed = catalog.get_poi(observed.id)
    assert refreshed.provider_typecode == "140100"
    assert refreshed.opening_hours_today_text == "09:00-17:00"


def test_name_only_duplicate_requires_review_and_alias_is_explicit(repo):
    catalog = CatalogRepository(repo)
    mapped = poi()
    official = Poi(id="mct:1", name=mapped.name, city="北京", sources=mapped.sources)
    catalog.import_catalog(CatalogImport(pois=[mapped, official]))
    service = PlanningDataService(repo)
    query = PlaceQuery(key="x", city="北京", query=mapped.name)
    assert service.resolve(query).status == "ambiguous"
    service.data.link(official.id, mapped.id, review_note="核对官方名称及地址")
    assert service.resolve(query).selected.id == mapped.id
    assert catalog.get_poi(official.id).id == mapped.id
    with pytest.raises(ValueError, match="循环"):
        service.data.link(mapped.id, official.id)


def test_missing_key_is_structured_and_offline_never_uses_it(repo, monkeypatch):
    monkeypatch.delenv("AMAP_WEB_SERVICE_KEY", raising=False)
    service = PlanningDataService(repo)
    result = service.prepare(request(allow_online=True))
    assert result.status == "unavailable" and result.issues[0].code == "missing_key"
    assert result.external_requests == 0
    result = service.prepare(request())
    assert result.status == "unavailable" and result.places[0].status == "not_found"


@pytest.mark.parametrize("text,day,status", [
    ("周一至周日09:00-17:00", "2026-11-16", "known"),
    ("周一全天关闭", "2026-11-16", "closed"),
    ("周一闭馆，周二至周日09:00-17:00", "2026-11-16", "closed"),
    ("周一闭馆，法定节假日除外", "2026-11-16", "unknown"),
    ("周一至周日22:00-02:00", "2026-11-16", "unknown"),
    ("1月-6月周二09:00-17:00", "2026-11-16", "unknown"),
    ("周一至周日09:00-17:00", "2027-01-16", "unknown"),
])
def test_opening_parser_is_conservative(text, day, status):
    p = poi(opening_hours_text=text).model_copy(update={"observed_at": datetime(2026,11,13,tzinfo=ZoneInfo("Asia/Shanghai")), "details_observed_at": datetime(2026,11,13,tzinfo=ZoneInfo("Asia/Shanghai"))})
    result = opening_for_date(p, date.fromisoformat(day), today=date(2026,11,13))
    assert result.status == status


def test_reviewed_date_exception_overrides_raw_words_and_stale_text():
    day = NOW.date()
    p = poi(opening_hours_text="周一至周日00:00-23:00", opening=OpeningRule(valid_from=day, valid_until=day+timedelta(days=3), exceptions={day: []}))
    assert opening_for_date(p, day).status == "closed"
    p.opening = None
    p.details_observed_at = NOW-timedelta(days=3)
    assert opening_for_date(p, day).status == "unknown"


def test_required_fields_block_readiness_and_unknown_selection_rejected(repo):
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[poi()]))
    service = PlanningDataService(repo)
    req = request()
    req.places[0].required_fields = ["ticket", "opening", "accessibility", "reservation"]
    result = service.prepare(req)
    assert result.status == "needs_data"
    assert {i.field for i in result.issues if i.blocking} >= {"ticket", "opening", "accessibility", "reservation"}
    req.places[0].selected_poi_id = "not-known"
    result = service.prepare(req)
    assert result.status == "unavailable" and result.issues[0].code == "invalid_selection"


def test_routing_keeps_alternatives_stops_and_continuous_walks(repo):
    points = [poi(), poi("天安门广场", "amap:B00002")]
    CatalogRepository(repo).import_catalog(CatalogImport(pois=points))
    def handler(r):
        path = {"duration": "2400", "distance": "8000", "cost": "4", "segments": [
            {"walking": {"duration": "600"}, "bus": {"buslines": [{"name": "地铁测试线", "duration": "1200", "departure_stop": {"name": "甲站"}, "arrival_stop": {"name": "乙站"}, "start_time": []}]}},
            {"walking": {"duration": "240"}},
        ]}
        return httpx.Response(200, json={"status": "1", "route": {"transits": [path, {**path, "duration": "2700"}]}})
    client = AmapCatalogClient("test", transport=httpx.MockTransport(handler))
    route = MapDataService(repo, client).route(points[0].id, points[1].id, mode="transit")
    assert len(route.alternatives) == 2
    first = route.alternatives[0]
    assert first.walking_minutes == 14 and first.max_continuous_walking_minutes == 10
    assert first.segments[1].lines[0]["departure_stop"] == "甲站"
    assert first.segments[1].lines[0]["start_time"] is None


def test_no_route_permission_and_transient_failure_are_distinct():
    points = [poi(), poi("另一地点", "amap:B00002")]
    empty = AmapCatalogClient("secret", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "1", "route": {"paths": []}})))
    with pytest.raises(MapDataError) as error:
        empty.route(*points)
    assert error.value.code == "no_route"
    calls = []
    def retry(r):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, json={"status": "1", "pois": [raw()]})
    client = AmapCatalogClient("secret", transport=httpx.MockTransport(retry))
    assert client.search_pois("北京", "故宫", max_pages=1) and client.request_count == 2
    forbidden = AmapCatalogClient("secret", transport=httpx.MockTransport(lambda r: httpx.Response(200,json={"status": "0","infocode":"10003","info":"secret"})))
    with pytest.raises(MapDataError) as error:
        forbidden.search_pois("北京", "故宫", max_pages=1)
    assert error.value.code == "quota_exceeded" and "secret" not in str(error.value) and forbidden.request_count == 1


def test_usage_budget_is_shared_across_connections_and_month_rolls(tmp_path):
    path = tmp_path / "usage.db"
    repos = [SQLiteRepository(path), SQLiteRepository(path)]
    now = [datetime(2026,11,13,tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()]
    usages = [MapUsage(r, clock=lambda: now[0], limits={"search": (2,3), "lbs": (2,3)}) for r in repos]
    try:
        assert usages[0].remaining("search") == 2
        with ThreadPoolExecutor(max_workers=2) as pool:
            reserved = list(pool.map(lambda u: u.reserve("v3/place/text"), usages))
        waits = sorted(wait for _, wait in reserved)
        assert waits[0] == 0 and abs(waits[1] - .55) < 1e-5
        assert usages[1].remaining("search") == 0
        assert usages[1].remaining("lbs") == 2
        with pytest.raises(MapUsageLimit):
            usages[0].reserve("v5/place/detail")
        now[0] += 86400
        assert usages[0].remaining("search") == 1
        usages[0].reserve("v3/place/text")
        with pytest.raises(MapUsageLimit):
            usages[1].reserve("v5/place/detail")
        now[0] += 31*86400
        assert usages[1].remaining("search") == 2
        usages[1].reserve("v3/place/text")
        assert usages[0].summary()["counts"][0]["attempts"] == 1
    finally:
        for r in repos:
            r.connection.close()


def test_run_bundle_is_scoped_idempotent_and_immutable(tmp_path, monkeypatch):
    service = make_service(monkeypatch, tmp_path / "runs.db")
    trip, user = create_trip(service)
    try:
        run = service.start_run(trip.id, user, RunRequest(request_id="a-data-test", force=True,
                                                        expected_member_submissions={user.id: False}))
        p = poi().model_copy(update={"city": "广州"})
        CatalogRepository(service.repo).import_catalog(CatalogImport(pois=[p]))
        port = PlanningDataService(service.repo)
        req = PlanningDataRequest(visit_date="2099-01-01", places=[PlaceQuery(key="p", city="广州", query=p.name, required_fields=["coordinates"])])
        result = port.prepare_for_run(trip.id, run.id, req)
        CatalogRepository(service.repo).import_catalog(CatalogImport(pois=[p.model_copy(update={"ticket_cny": 999})]))
        repeated = port.prepare_for_run(trip.id, run.id, req)
        assert repeated == result and repeated.places[0].selected.ticket_cny is None
        with pytest.raises(ValueError, match="快照"):
            port.prepare_for_run("other-trip", run.id, req)
        service.repo.connection.close()
        reopened = SQLiteRepository(tmp_path / "runs.db")
        try:
            saved = PlanningDataRepository(reopened).find_bundle(trip.id, run.id, result.request_hash)
            assert saved["bundle_id"] == result.bundle_id
        finally:
            reopened.connection.close()
    finally:
        service.repo.connection.close()


def test_route_repair_reuses_frozen_bundles_without_charging_their_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("AMAP_ROUTE_DAILY_LIMIT", "4")
    service = make_service(monkeypatch, tmp_path / "route-repair.db")
    trip, user = create_trip(service)
    repo = service.repo
    try:
        run = service.start_run(trip.id, user, RunRequest(request_id="route-repair", force=True,
                                                        expected_member_submissions={user.id: False}))
        ctx = PlanningInput(trip=trip, target_version=1, preferences=[], previous_plan=None, feedback=[],
                            decisions=[], run_id=run.id)
        catalog = CatalogRepository(repo)
        places = [poi(f"第{i+1}站", f"amap:B0000{i+1}").model_copy(update={"city": "广州"}) for i in range(4)]
        catalog.import_catalog(CatalogImport(pois=places))
        usage = MapUsage(repo)
        attempts = []

        def route_response(request):
            attempts.append(request.url.path)
            path = {"duration": "600", "distance": "500"}
            group = "transits" if request.url.path.endswith("transit/integrated") else "paths"
            return httpx.Response(200, json={"status": "1", "route": {group: [path]}})

        client = AmapCatalogClient("test", transport=httpx.MockTransport(route_response), usage=usage)
        data = PlanningDataService(repo, client)
        provider = BPlanningProvider(repository=repo, catalog=catalog, data_service=data)
        nodes = [TimelineNode(id=poi.id, poi_id=poi.id, type="poi", city=poi.city, title=poi.name,
                              start_time=f"{9 + i:02}:00", end_time=f"{9 + i:02}:30", description="")
                 for i, poi in enumerate(places)]
        candidate = Plan(id="plan", trip_id=trip.id, version=1, name="路线", score=80, summary="",
                         pace="balanced", estimated_cost_per_member=0,
                         days=[PlanDay(day=1, city="广州", theme="", nodes=nodes[:3])])
        add_logistics(ctx, candidate, catalog, provider._supply, provider._constraints(ctx), True,
                      map_requests_available=2)
        assert len(attempts) == 2 and usage.remaining("lbs") == 2
        frozen = [json.loads(row[0]) for row in repo.connection.execute("SELECT payload FROM planning_data_bundles")]
        assert [bundle["external_requests"] for bundle in frozen] == [1, 1]

        repaired = candidate.model_copy(deep=True)
        repaired.days[0].nodes.append(nodes[-1])
        planning_request = provider._build_request(ctx).model_copy(update={"allow_online": True})
        provider._check_transfers(ctx, repaired, planning_request)
        assert len(attempts) == 4 and usage.remaining("lbs") == 0
        assert [leg.selected_mode for leg in repaired.days[0].transfers] == ["walking", "walking", "walking"]
        for bundle in frozen:
            repeated = data.prepare_for_run(trip.id, run.id, bundle["request"])
            assert repeated.model_dump(mode="json") == bundle
    finally:
        repo.connection.close()


def test_nearby_is_bounded_cached_and_does_not_claim_dietary_safety(repo):
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[poi()]))
    calls = []
    def handler(r):
        calls.append(r)
        assert r.url.path.endswith("place/around") and r.url.params["radius"] == "500"
        return httpx.Response(200,json={"status":"1","pois":[raw("餐厅", "B009",type="餐饮服务",typecode="050100")]})
    service = MapDataService(repo, AmapCatalogClient("test",transport=httpx.MockTransport(handler)))
    result = service.nearby("amap:B00001",allow_online=True)
    assert result["items"] and result["distance_kind"] == "straight_line_not_walking_route"
    assert "饮食/过敏证据" in result["missing"]
    service.nearby("amap:B00001",allow_online=True)
    assert len(calls) == 1


@pytest.mark.parametrize("use_town_fallback", [False, True])
def test_changbaishan_north_meals_use_reviewed_town_hub_and_distance(repo, use_town_fallback):
    core = Poi(id=CHANGBAISHAN_CORE_MCT_ID, name="长白山景区", province="吉林", provider="mct", sources=poi().sources)
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[core]))
    calls = []

    def map_place(name, identifier, *, location="128.101,42.201", district="安图县", meal=False):
        return raw(name, identifier, cityname="延边朝鲜族自治州", pname="吉林省", adname=district,
                   location=location, type="餐饮服务" if meal else "生活服务",
                   typecode="050100" if meal else "071500")

    def handler(request):
        calls.append(request.url.path)
        assert request.url.params["city"] == "延边朝鲜族自治州"
        if request.url.path.endswith("place/text"):
            keyword = request.url.params["keywords"]
            if keyword == "长白山北景区游客集散中心":
                places = [map_place("长白山北景区游客中心", "MOUNTAIN-GATE")]
                if not use_town_fallback:
                    places.append(map_place(keyword, "NORTH-HUB"))
            else:
                assert use_town_fallback and keyword == "长白山传奇小镇"
                places = [map_place(keyword, "NORTH-TOWN")]
            return httpx.Response(200, json={"status": "1", "pois": places})
        assert request.url.path.endswith("place/around")
        assert request.url.params["radius"] == "1800" and request.url.params["location"] == "128.101000,42.201000"
        return httpx.Response(200, json={"status": "1", "pois": [
            map_place("山下测试餐馆", "NORTH-MEAL", meal=True),
            map_place("其他县测试餐馆", "OUT-COUNTY", meal=True, district="和龙市"),
            map_place("距离过远的测试餐馆", "OUT-DISTANCE", meal=True, location="128.245,42.245"),
        ]})

    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    queries = [PlaceQuery(key="visit", query=core.name, city="长白山", selected_poi_id=core.id, required_fields=[]),
               PlaceQuery(key="meal", query="餐厅", city="长白山", categories=["meal"], required_fields=[], nearby_place_keys=["visit"])]
    request = PlanningDataRequest(visit_date=NOW.date(), places=queries, allow_online=True, max_requests=3)
    result = service.prepare(request)
    assert result.places[0].selected.longitude is None and result.places[0].selected.entrance_location is None
    meal, = result.places[1].candidates
    assert (meal.id, meal.city, meal.reference_cost_cny) == ("amap:NORTH-MEAL", "长白山", None)
    assert any("山" in source.note and "集散中心" in source.note for source in meal.sources)
    assert service.catalog.get_poi(meal.id).city == "延边朝鲜族自治州"
    assert service.catalog.list_pois("延吉市", category="meal") == []
    offline = service.prepare(request.model_copy(update={"allow_online": False}))
    assert [p.id for p in offline.places[1].candidates] == [meal.id]
    repeated = service.prepare(request)
    assert repeated.external_requests == 0 and len(calls) == 2 + use_town_fallback


@pytest.mark.parametrize("district", ["延吉市", "龙井市"])
def test_yanji_museum_enrichment_requires_reviewed_provider_identity(repo, district):
    official = Poi(id=YANJI_MUSEUM_MCT_ID, name="吉林省延边朝鲜族自治州延吉市延边博物馆景区",
                   city="延边朝鲜族自治州", province="吉林", provider="mct", sources=poi().sources)
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[official]))

    def handler(request):
        assert request.url.path.endswith("place/detail") and request.url.params["id"] == YANJI_MUSEUM_AMAP_ID
        details = raw("延边博物馆", YANJI_MUSEUM_AMAP_ID, cityname="延边朝鲜族自治州", pname="吉林省",
                      adname=district, type="科教文化服务;博物馆", typecode="140100", location="129.423483,42.89038")
        return httpx.Response(200, json={"status": "1", "pois": [details]})

    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    query = PlaceQuery(key="visit", query=official.name, city="延吉市", selected_poi_id=official.id, required_fields=[])
    request = PlanningDataRequest(visit_date=NOW.date(), places=[query], allow_online=True)
    result = service.prepare(request)
    if district == "延吉市":
        selected = result.places[0].selected
        assert selected is not None and selected.name == official.name and selected.city == "延吉"
        assert (selected.longitude, selected.latitude) == (129.423483, 42.89038)
        assert service.data.canonical_id(f"amap:{YANJI_MUSEUM_AMAP_ID}") == official.id
        assert service.prepare(request).external_requests == 0
    else:
        assert result.places[0].status == "unavailable"
        assert service.catalog.get_poi(official.id).longitude is None
        assert service.data.canonical_id(f"amap:{YANJI_MUSEUM_AMAP_ID}") == f"amap:{YANJI_MUSEUM_AMAP_ID}"


def test_c_task_context_can_bind_a_evidence_and_publish_mock_plan(tmp_path, monkeypatch):
    from test_business_api import TestPlanner
    service = make_service(monkeypatch, tmp_path / "integration.db")
    trip, user = create_trip(service)
    p = poi("博物馆").model_copy(update={"city": "广州"})
    CatalogRepository(service.repo).import_catalog(CatalogImport(pois=[p]))
    port, seen = PlanningDataService(service.repo), []
    class Grounded(TestPlanner):
        def generate(self, context):
            req = PlanningDataRequest(visit_date=context.trip.start_date,
                                      places=[PlaceQuery(key="p", city="广州", query=p.name, required_fields=["coordinates"])])
            bundle = port.prepare_for_run(context.trip.id, context.run_id, req)
            seen.append(bundle)
            plan = super().generate(context)
            plan.days[0].nodes[0].poi_id = p.id
            return plan
    service.provider = Grounded()
    try:
        run = service.start_run(trip.id, user, RunRequest(request_id="integration-data", force=True,
                                                        expected_member_submissions={user.id: False}))
        service.execute_run(trip.id, run.id)
        assert seen[0].run_id == run.id and seen[0].status == "ready"
        assert service.get_plan(trip.id,user).plan.days[0].nodes[0].poi_id == p.id
        assert service.store.get_input_snapshot(trip.id,run.id)["run_id"] == run.id
    finally:
        service.repo.connection.close()


def test_readonly_resolve_and_date_http_require_auth(repo, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services.catalog_service import catalog_service
    from test_business_api import login
    client = TestClient(app)
    monkeypatch.setattr(catalog_service,"catalog",CatalogRepository(repo))
    p = poi(opening_hours_text="周一至周日09:00-17:00")
    catalog_service.catalog.import_catalog(CatalogImport(pois=[p]))
    assert client.get('/api/catalog/resolve',params={'city':'北京','keyword':p.name}).status_code == 401
    headers, _ = login()
    result = client.get('/api/catalog/resolve',params={'city':'北京','keyword':p.name},headers=headers)
    assert result.status_code == 200 and result.json()['status'] == 'resolved'
    result = client.get(f'/api/catalog/pois/{p.id}/visit',params={'date':NOW.date().isoformat()},headers=headers)
    assert result.status_code == 200 and result.json()['status'] == 'known'
    assert client.get(f'/api/catalog/pois/{p.id}/visit',params={'date':'2026-99-99'},headers=headers).status_code == 422


def test_maintenance_cli_reviews_one_date_without_renewing_other_days(repo, tmp_path):
    from pathlib import Path
    import subprocess, sys
    root = Path(__file__).resolve().parents[2]
    p = poi(opening=OpeningRule(valid_from=NOW.date()-timedelta(days=60),valid_until=NOW.date()-timedelta(days=30),weekly={1:[('09:00','17:00')]}))
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[p]))
    path = repo.connection.execute('PRAGMA database_list').fetchone()[2]
    command = [sys.executable,str(root/'scripts/prepare_data.py'),'--database',path,'review-opening','--poi-id',p.id,
               '--date',NOW.date().isoformat(),'--windows','closed','--source','https://example.com/dated-notice','--note','仅复核该日期']
    result = subprocess.run(command,cwd=root,capture_output=True,text=True,timeout=15)
    assert result.returncode == 0,result.stderr
    updated = CatalogRepository(repo).get_poi(p.id)
    assert updated.opening == p.opening
    assert opening_for_date(updated,NOW.date()).status == 'closed'
    assert opening_for_date(updated,NOW.date()+timedelta(days=1)).status == 'unknown'
    request_file, output = tmp_path/'request.json',tmp_path/'bundle.json'
    request_file.write_text(request(allow_online=True).model_dump_json())
    result = subprocess.run([sys.executable,str(root/'scripts/prepare_data.py'),'--database',path,'prepare',str(request_file),'--output',str(output)],cwd=root,capture_output=True,text=True,timeout=15)
    assert result.returncode == 0,result.stderr
    bundle = json.loads(output.read_text())
    assert not bundle['request']['allow_online'] and bundle['external_requests'] == 0


def test_search_refresh_does_not_refresh_old_opening_or_price_evidence(repo):
    old = NOW - timedelta(days=40)
    p = poi(opening_hours_text="周一至周日09:00-17:00", ticket_cny=10, ticket_checked_on=old.date())
    p.details_observed_at = old
    p.aliases = ["紫禁城"]
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[p]))
    client = AmapCatalogClient('test',transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'status':'1','pois':[raw()]})))
    MapDataService(repo,client).search('北京','故宫博物院')
    current = CatalogRepository(repo).get_poi(p.id)
    assert current.details_observed_at == old
    assert opening_for_date(current,NOW.date()).status == 'unknown'
    req = request()
    req.places[0].required_fields = ['coordinates','ticket']
    result = PlanningDataService(repo).prepare(req)
    assert result.status == 'needs_data' and result.places[0].field_quality['ticket'] == 'unknown'
    # Reviewed alias lookup and city normalization use the same contract.
    alias = PlaceQuery(key='alias',city='北京市',query='紫禁城')
    assert PlanningDataService(repo).resolve(alias).selected.id == p.id


def test_reviewed_entity_links_preserve_route_reads_and_future_acquisition(repo):
    catalog = CatalogRepository(repo)
    mapped, target, other = poi(), poi(identifier="curated:palace"), poi("广场", "curated:square")
    catalog.import_catalog(CatalogImport(pois=[mapped,target,other],routes=[Route(
        from_poi_id=mapped.id,to_poi_id=other.id,mode="walking",duration_minutes=10,
        quality="estimated",valid_from=NOW.date(),valid_until=NOW.date(),sources=mapped.sources)]))
    PlanningDataRepository(repo).link(mapped.id,target.id)
    assert catalog.get_routes(target.id,other.id)[0].from_poi_id == target.id
    client = AmapCatalogClient('test',transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'status':'1','pois':[raw()]})))
    assert MapDataService(repo,client).search('北京',mapped.name)[0].id == target.id
    route = catalog.get_routes(mapped.id,other.id)[0]
    catalog.import_catalog(CatalogImport(routes=[route.model_copy(update={'from_poi_id':mapped.id,'duration_minutes':11})]))
    assert catalog.get_routes(mapped.id,other.id)[0].duration_minutes == 11
    with pytest.raises(ValueError,match="重复"):
        catalog.import_catalog(CatalogImport(routes=[route,route.model_copy(update={'from_poi_id':mapped.id})]))
    assert catalog.get_routes(target.id,other.id)[0].duration_minutes == 11
    with pytest.raises(ValueError):
        catalog.import_catalog(CatalogImport(routes=[route.model_copy(update={'from_poi_id':mapped.id,'to_poi_id':target.id})]))


def test_empty_provider_railway_placeholder_is_not_a_train_segment():
    path = {'duration':'600','distance':'500','segments':[{
        'walking':{'duration':'600','distance':'500'},'bus':{'buslines':[]},
        'railway':{'id':[],'name':[],'departure_stop':{},'arrival_stop':{}}}]}
    option = AmapCatalogClient._route_option(path,'transit',0)
    assert [s.kind for s in option.segments] == ['walking']
    assert option.max_continuous_walking_minutes == 10
    path['segments'][0]['bus']['buslines'] = ['malformed-line']
    client = AmapCatalogClient('test',transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'status':'1','route':{'transits':[path]}})))
    with pytest.raises(MapDataError) as failure:
        client.route(poi(),poi(identifier='another'),mode='transit')
    assert failure.value.code == 'invalid_route'


def test_opening_keeps_all_daily_windows_and_rejects_partial_area_rules():
    p = poi(opening_hours_text="周一至周日：09:00-12:00，14:00-17:00；16:00停止入场")
    result = opening_for_date(p,NOW.date())
    assert result.windows == [('09:00','12:00'),('14:00','17:00')] and result.last_entry == '16:00'
    p.opening_hours_text = "周一至周日09:00-17:00(部分区域延时服务17:00-19:00)"
    assert opening_for_date(p,NOW.date()).status == 'unknown'


@pytest.mark.parametrize('value,age,required,usable', [
    (0,0,True,True), (30,0,True,True), (None,None,True,False),
    (None,None,False,False), (0,40,True,False),
])
def test_planning_price_zero_unknown_and_expired_are_distinct(repo,value,age,required,usable):
    checked = NOW.date()-timedelta(days=age) if age is not None else None
    p = poi(ticket_cny=value,ticket_checked_on=checked)
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=[p]))
    req = request()
    req.places[0].required_fields = ['coordinates','ticket'] if required else ['coordinates']
    bundle = PlanningDataService(repo).prepare(req)
    selected = bundle.places[0]
    assert selected.selected.ticket_cny == (value if usable else None)
    assert selected.field_quality['ticket'] == ('maintained' if usable else 'unknown')
    assert selected.candidates == [selected.selected]
    price_issues = [i for i in bundle.issues if i.field == 'ticket']
    if usable:
        assert price_issues == []
    else:
        assert len(price_issues) == 1 and price_issues[0].blocking == required
    assert bundle.status == ('needs_data' if required and not usable else 'ready')
    assert catalog.get_poi(p.id).ticket_cny == value  # Historical catalog is unchanged.


@pytest.mark.parametrize('closed,required',[(False,True),(False,False),(True,True),(True,False)])
def test_opening_unknown_and_closed_have_distinct_blocking_rules(repo,closed,required):
    rule = OpeningRule(valid_from=NOW.date(),valid_until=NOW.date()+timedelta(days=2),
                       weekly={NOW.isoweekday():[]}) if closed else None
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[poi(opening=rule)]))
    req = request()
    req.places[0].required_fields = ['coordinates','opening'] if required else ['coordinates']
    bundle = PlanningDataService(repo).prepare(req)
    assessment = bundle.places[0].opening
    assert assessment.status == ('closed' if closed else 'unknown')
    assert assessment.windows == ([] if closed else None)
    issue = next(i for i in bundle.issues if i.field == 'opening')
    assert issue.code == ('place_closed' if closed else 'missing_field')
    assert issue.blocking == (closed or required)


@pytest.mark.parametrize('failure,expected_code',[
    ('missing_duration','route_duration_missing'), ('empty_routes','no_route'), ('network','network_error')])
def test_transport_missing_duration_no_result_and_network_failure_are_distinct(repo,failure,expected_code):
    points = [poi(),poi('天安门广场','amap:B00002')]
    CatalogRepository(repo).import_catalog(CatalogImport(pois=points))
    def handler(r):
        if r.url.path.endswith('place/detail'):
            ident = r.url.params['id']
            return httpx.Response(200,json={'status':'1','pois':[raw(identifier=ident)]})
        if failure == 'network':
            raise httpx.ConnectError('test-network',request=r)
        paths = [] if failure == 'empty_routes' else [{'distance':'1000'}]
        return httpx.Response(200,json={'status':'1','route':{'paths':paths}})
    port = PlanningDataService(repo,AmapCatalogClient('test',transport=httpx.MockTransport(handler)))
    req = request(allow_online=True)
    req.places.append(PlaceQuery(key='square',city='北京',query='天安门广场',required_fields=['coordinates']))
    req.legs = [LegQuery(from_key='palace',to_key='square',mode='driving')]
    bundle = port.prepare(req)
    assert bundle.status == 'needs_data' and bundle.legs[0].status == 'unavailable'
    issue = next(i for i in bundle.issues if i.leg_index == 0)
    assert issue.code == expected_code and issue.blocking
    assert issue.retryable == (failure == 'network')
    if failure == 'missing_duration':
        assert issue.field == 'duration_minutes'


@pytest.mark.parametrize('duration',[None,10])
def test_cached_route_missing_duration_blocks_but_unknown_fare_is_advisory(repo,duration):
    a,b = poi(),poi('天安门广场','amap:B00002')
    route = Route(from_poi_id=a.id,to_poi_id=b.id,mode='driving',duration_minutes=duration,quality='estimated',
                  valid_from=NOW.date(),valid_until=NOW.date(),provider='amap',observed_at=NOW,
                  service_date=NOW.date(),origin_location_used=(a.longitude,a.latitude),
                  destination_location_used=(b.longitude,b.latitude),sources=a.sources)
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[a,b],routes=[route]))
    req = request()
    req.places.append(PlaceQuery(key='square',city='北京',query=b.name,required_fields=['coordinates']))
    req.legs = [LegQuery(from_key='palace',to_key='square',mode='driving')]
    bundle = PlanningDataService(repo).prepare(req)
    issue = next(i for i in bundle.issues if i.leg_index == 0)
    if duration is None:
        assert bundle.status == 'needs_data' and issue.code == 'route_duration_missing' and issue.blocking
    else:
        assert bundle.status == 'ready' and issue.code == 'missing_field' and issue.field == 'cost_cny' and not issue.blocking
        assert bundle.legs[0].route.cost_cny is None
