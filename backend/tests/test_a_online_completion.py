"""Regression of the local-ID acquisition path and the A/B meal-price contract."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.repositories.catalog_repository import CatalogRepository
from app.repositories.planning_data_repository import PlanningDataRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas.catalog import CatalogImport, Poi
from app.schemas.planning_data import PlaceQuery, PlanningDataRequest, LegQuery
from app.services.amap_catalog import AmapCatalogClient
from app.services.map_data_service import MapDataService
from app.services.planning_data_service import PlanningDataService


NOW = datetime.now(ZoneInfo("Asia/Shanghai"))
SOURCE = {"url": "https://example.com/review", "checked_on": NOW.date(), "note": "本地核实来源"}


@pytest.fixture
def repo(tmp_path):
    repository = SQLiteRepository(tmp_path / "online.db")
    yield repository
    repository.connection.close()


def local(identifier, name, **kwargs):
    return Poi(id=identifier, name=name, city="广州", category="museum", sources=[SOURCE], **kwargs)


def mapped(identifier="B001", name="广东省博物馆", **kwargs):
    return {"id": identifier, "name": name, "cityname": "广州市", "pname": "广东省", "adname": "天河区",
            "location": "113.32,23.11", "address": "珠江东路2号", "typecode": "140100",
            "type": "科教文化服务;博物馆", **kwargs}


@pytest.mark.parametrize("explicit_id", [True, False])
def test_local_places_complete_then_route_and_reuse_cache(repo, explicit_id):
    catalog = CatalogRepository(repo)
    originals = [local("local:museum", "广东省博物馆", ticket_cny=0, ticket_checked_on=NOW.date()),
                 local("local:other", "另一博物馆")]
    catalog.import_catalog(CatalogImport(pois=originals))
    records = {"B001": mapped(), "B002": mapped("B002", "另一博物馆", location="113.34,23.12")}
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("place/text"):
            pois = [p for p in records.values() if p["name"] == request.url.params["keywords"]]
            return httpx.Response(200, json={"status": "1", "pois": pois})
        if request.url.path.endswith("place/detail"):
            return httpx.Response(200, json={"status": "1", "pois": [records[request.url.params["id"]]]})
        assert request.url.path.endswith("direction/walking")
        assert request.url.params["origin"] == "113.320000,23.110000"
        assert request.url.params["destination"] == "113.340000,23.120000"
        return httpx.Response(200, json={"status": "1", "route": {"paths": [{"duration": "900", "distance": "1000"}]}})

    client = AmapCatalogClient("test", transport=httpx.MockTransport(handler))
    service = PlanningDataService(repo, client)
    request = PlanningDataRequest(visit_date=NOW.date(), allow_online=True,
        places=[PlaceQuery(key=f"p{i}", city="广州", query=p.name, selected_poi_id=p.id if explicit_id else None,
                           categories=["museum"], required_fields=["coordinates"]) for i, p in enumerate(originals)],
        legs=[LegQuery(from_key="p0", to_key="p1", mode="walking")])
    result = service.prepare(request)
    assert result.status == "ready" and result.external_requests == 5
    assert [p.selected.id for p in result.places] == [p.id for p in originals]
    assert result.places[0].selected.ticket_cny == 0  # Reviewed free admission survives enrichment.
    assert result.legs[0].status == "available" and result.legs[0].route.duration_minutes == 15
    assert service.data.canonical_id("amap:B001") == originals[0].id
    with repo.lock:
        note = repo.connection.execute("SELECT review_note FROM poi_aliases WHERE alias_id='amap:B001'").fetchone()[0]
    assert "unique_exact" in note
    repeated = service.prepare(request)
    assert repeated.external_requests == 0 and len(calls) == 5 and repeated.legs[0].cache_hit


def test_same_name_multiple_branches_require_selection(repo):
    place = local("local:museum", "广东省博物馆")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [mapped(), mapped("B002", address="另一地址")]
              if r.url.path.endswith("place/text") else [mapped()]})))
    result = PlanningDataService(repo, client).prepare(PlanningDataRequest(visit_date=NOW.date(), allow_online=True,
        places=[PlaceQuery(key="p", city="广州", query=place.name, selected_poi_id=place.id)]))
    assert result.status == "needs_clarification" and result.external_requests == 1
    assert result.places[0].selected is None and len(result.places[0].candidates) == 2
    assert CatalogRepository(repo).get_poi(place.id).longitude is None
    assert PlanningDataRepository(repo).canonical_id("amap:B001") == "amap:B001"
    chosen = result.request.model_copy(deep=True)
    chosen.places[0].selected_poi_id = "amap:B001"
    # Explicit candidate choice uses its ID, not the provider result order.
    resolved = PlanningDataService(repo, client).prepare(chosen)
    assert resolved.places[0].selected.id == "amap:B001"


@pytest.mark.parametrize("mismatch", [{"cityname": "佛山市"}, {"adname": "越秀区"},
                                      {"address": "完全不同的地址"}, {"name": "广东省博物馆停车场"}])
def test_incompatible_identity_is_not_auto_linked(repo, mismatch):
    place = local("local:museum", "广东省博物馆", district="天河区", address="珠江东路2号")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [mapped(**mismatch)]})))
    resolution = PlanningDataService(repo, client).resolve(PlaceQuery(key="p", city="广州", query=place.name,
        selected_poi_id=place.id), allow_online=True)
    assert resolution.status in {"ambiguous", "not_found"} and resolution.selected is None
    assert CatalogRepository(repo).get_poi(place.id).longitude is None
    assert client.request_count == 1


def test_detail_identity_change_is_rejected_before_local_update(repo):
    place = local("local:museum", "广东省博物馆")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    def handler(request):
        record = mapped() if request.url.path.endswith("place/text") else mapped(name="另一家博物馆")
        return httpx.Response(200, json={"status": "1", "pois": [record]})
    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    result = service.prepare(PlanningDataRequest(visit_date=NOW.date(), allow_online=True,
        places=[PlaceQuery(key="p", city="广州", query=place.name, selected_poi_id=place.id)]))
    assert result.issues[0].code == "invalid_selection"
    assert CatalogRepository(repo).get_poi(place.id).longitude is None
    assert service.data.canonical_id("amap:B001") == "amap:B001"


def test_address_navigation_hint_does_not_hide_same_postal_address(repo):
    place = local("local:museum", "广东省博物馆", address="广州市天河区珠江新城珠江东路2号")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [mapped(address="珠江东路2号(大剧院地铁站B口步行180米)")]})))
    result = PlanningDataService(repo, client).resolve(PlaceQuery(key="p", city="广州", query=place.name,
        selected_poi_id=place.id), allow_online=True)
    assert result.status == "resolved" and result.selected.id == place.id
    assert result.selected.longitude is not None and client.request_count == 2


def test_reviewed_site_alias_resolves_cross_category_with_same_street_number(repo):
    place = local("local:chen", "陈家祠", district="荔湾区", address="广州市荔湾区中山七路恩龙里34号", aliases=["陈家祠堂"])
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    valid = mapped("B001", "陈家祠堂", adname="荔湾区", address="中山七路恩龙里34号(地铁站旁)", typecode="110200", type="风景名胜")
    other = mapped("B002", "陈家祠堂", adname="荔湾区", address="中山七路恩龙里35号", typecode="110200", type="风景名胜")
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [other, valid] if r.url.path.endswith("place/text") else [valid]})))
    result = PlanningDataService(repo, client).resolve(PlaceQuery(key="p", city="广州", query=place.name,
        selected_poi_id=place.id, categories=["museum"]), allow_online=True)
    assert result.selected.id == place.id and result.selected.provider_id == "B001"
    assert PlanningDataRepository(repo).canonical_id("amap:B002") == "amap:B002"


def test_meal_discovery_uses_nearby_cuisine_candidates_without_forcing_choice(repo):
    place = local("local:museum", "广东省博物馆", longitude=113.32, latitude=23.11, coordinate_system="GCJ-02")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    def handler(request):
        assert request.url.path.endswith("place/around")
        assert request.url.params["radius"] == "1800"
        return httpx.Response(200, json={"status": "1", "pois": [mapped("B005", "附近餐馆", typecode="050100", type="餐饮服务")]})

    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    result = service.prepare(PlanningDataRequest(visit_date=NOW.date(), allow_online=True, places=[
        PlaceQuery(key="visit", city="广州", query=place.name, selected_poi_id=place.id, required_fields=[]),
        PlaceQuery(key="meal", city="广州", query="餐厅", categories=["meal"], nearby_place_keys=["visit"]),
    ]))
    assert result.external_requests == 1 and result.status == "ready"
    assert [p.name for p in result.places[1].candidates] == ["附近餐馆"]
    assert not any(i.blocking for i in result.issues)


def test_offline_selected_local_place_never_searches(repo):
    place = local("local:museum", "广东省博物馆")
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    def handler(request):
        pytest.fail("Offline resolution must not call a map provider")
    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    result = service.prepare(PlanningDataRequest(visit_date=NOW.date(), places=[
        PlaceQuery(key="p", city="广州", query=place.name, selected_poi_id=place.id)]))
    assert result.external_requests == 0 and result.status == "needs_data"
    assert result.places[0].selected.id == place.id


@pytest.mark.parametrize("field", ["business", "biz_ext"])
@pytest.mark.parametrize("value,expected", [("80.5", 80.5), (None, None), ([], None), ("", None),
    ("0", None), ("-1", None), ("NaN", None), ("inf", None), (True, None), ("面议", None)])
def test_reference_consumption_is_optional_and_never_ticket(field, value, expected):
    record = mapped(typecode="050100", type="餐饮服务", **{field: {"cost": value}})
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [record]})))
    place = client.search_pois("广州", "餐厅", max_pages=1)[0]
    assert place.reference_cost_cny == expected and place.ticket_cny is None
    assert bool(place.reference_cost_source) == (expected is not None)
    assert bool(place.reference_cost_observed_at) == (expected is not None)


def test_meal_candidates_keep_reference_price_and_expire_without_becoming_free(repo):
    place = Poi.model_validate({**local("meal:1", "测试餐厅").model_dump(), "category": "meal", "ticket_cny": 999,
        "reference_cost_cny": 80, "reference_cost_observed_at": NOW, "reference_cost_source": SOURCE})
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[place]))
    service = PlanningDataService(repo)
    query = PlaceQuery(key="meal", city="广州", query="餐厅", categories=["meal"], required_fields=[])
    request = PlanningDataRequest(visit_date=NOW.date(), places=[query])
    # Generic lookup returns candidates, not a falsely resolved specific restaurant.
    candidate = service.prepare(request).places[0].candidates[0]
    assert candidate.reference_cost_cny == 80 and candidate.ticket_cny is None
    old = CatalogRepository(repo).get_poi(place.id).model_copy(update={"reference_cost_observed_at": NOW-timedelta(days=2)})
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[old]))
    expired = service.prepare(request).places[0].candidates[0]
    assert expired.reference_cost_cny is None and expired.ticket_cny is None
    assert CatalogRepository(repo).get_poi(place.id).reference_cost_cny == 80  # Historical value remains.


def test_missing_reference_in_new_details_clears_old_quote(repo):
    record = mapped(typecode="050100", type="餐饮服务", business={"cost": "80"})
    client = AmapCatalogClient("test", transport=httpx.MockTransport(lambda r: httpx.Response(200,
        json={"status": "1", "pois": [record] if r.url.path.endswith("place/text") else
              [mapped(typecode="050100", type="餐饮服务")]})))
    service = MapDataService(repo, client)
    place = service.search("广州", "餐厅")[0]
    assert place.reference_cost_cny == 80
    updated = service.enrich_poi(place.id, place.id)
    assert updated.reference_cost_cny is None and updated.reference_cost_observed_at is None


def test_selected_restaurant_uses_new_detail_reference_in_same_request(repo):
    def handler(request):
        amount = "80" if request.url.path.endswith("place/text") else "88"
        return httpx.Response(200, json={"status": "1", "pois": [mapped(name="测试餐厅", typecode="050100",
            type="餐饮服务", business={"cost": amount})]})
    service = PlanningDataService(repo, AmapCatalogClient("test", transport=httpx.MockTransport(handler)))
    result = service.prepare(PlanningDataRequest(visit_date=NOW.date(), allow_online=True, places=[
        PlaceQuery(key="meal", city="广州", query="测试餐厅", categories=["meal"], required_fields=["reference_cost"])]))
    assert result.status == "ready" and result.external_requests == 2
    assert result.places[0].selected.reference_cost_cny == 88
    assert result.places[0].field_quality["reference_cost"] == "provider_reported"


@pytest.mark.parametrize("has_reference", [True, False])
def test_b_generate_and_repair_use_separate_reference_cost(has_reference):
    from test_b_provider import _provider, bundle, context, poi, FakeCatalog
    meal = poi("meal:1", "测试餐馆", category="meal", ticket=999)
    meal.reference_cost_cny = 80 if has_reference else None
    meal.reference_cost_source = SOURCE
    meal.reference_cost_observed_at = NOW
    provider = _provider(bundle([meal]), bind_run=False, planner=None, catalog=FakeCatalog([meal]), pois=[meal])
    plan = provider.generate(context())
    for result in (plan, provider.repair(context(), plan, [])):
        nodes = [n for d in result.days for n in d.nodes if n.poi_id]
        assert nodes and all(n.type == "meal" for n in nodes)
        assert all(n.estimated_cost == (80 if has_reference else 0) for n in nodes)
        assert all(n.cost_status == ("estimated" if has_reference else "unknown") for n in nodes)
        assert all(n.estimated_cost != 999 and "999.00 元" not in n.description for d in result.days for n in d.nodes)
        if has_reference:
            assert all("https://example.com/review" in n.description and "非确定账单" in n.description for n in nodes)
        else:
            assert any("费用待核实，未计入当前合计" in w for w in result.warnings)


def test_meal_legacy_ticket_never_becomes_verified_cost_in_c(repo):
    from app.services.catalog_service import CatalogService
    from app.validators.business_validator import normalize_plan_costs
    from test_b_provider import _provider, bundle, context, poi, FakeCatalog
    meal = poi("meal:1", "测试餐馆", category="meal", ticket=999)
    meal.reference_cost_cny = 80
    provider = _provider(bundle([meal]), bind_run=False, planner=None, catalog=FakeCatalog([meal]), pois=[meal])
    plan = provider.generate(context())
    stored = Poi.model_validate({**local("meal:1", "测试餐馆").model_dump(), "category": "meal",
        "ticket_cny": 999, "ticket_checked_on": NOW.date()})
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[stored]))
    trip = context().trip.model_copy(update={"start_date": NOW.date().isoformat()})
    facts = CatalogService(repo).facts_for_plan(trip, plan)
    assert not facts.node_ticket_cny
    normalize_plan_costs(plan, facts)
    assert all(n.cost_status != "verified" and n.estimated_cost != 999 for d in plan.days for n in d.nodes)


@pytest.mark.parametrize("new_reference", [100, None])
def test_repair_replaces_previous_reference_note(new_reference):
    from test_b_provider import _provider, bundle, context, poi, FakeCatalog
    from app.services.b_planning_provider import DeterministicPlanner
    meal = poi("meal:1", "测试餐馆", category="meal")
    meal.reference_cost_cny, meal.reference_cost_source, meal.reference_cost_observed_at = 80, SOURCE, NOW
    provider = _provider(bundle([meal]), bind_run=False, planner=None, catalog=FakeCatalog([meal]), pois=[meal])
    plan = provider.generate(context())
    meal.reference_cost_cny = new_reference
    class ReuseDescriptionPlanner(DeterministicPlanner):
        def repair(self, spec, previous, issues):
            return previous
    provider.planner = ReuseDescriptionPlanner()
    repaired = provider.repair(context(), plan, [])
    for node in [n for d in repaired.days for n in d.nodes if n.poi_id]:
        assert "参考人均约 80.00" not in node.description
        assert node.estimated_cost == (new_reference or 0)
        assert node.cost_status == ("estimated" if new_reference else "unknown")
