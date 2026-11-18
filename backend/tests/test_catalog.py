from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from app.main import app
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import PlanDay, TimelineNode
from app.schemas.catalog import CatalogImport, OpeningRule, Poi, Route
from app.services.amap_catalog import AmapCatalogClient, MapDataError
from app.services.catalog_service import CatalogService
from test_business_api import TestPlanner, login, room


SEED = Path(__file__).resolve().parents[1] / "data/catalog/guangfo_seed.json"


def sample():
    return CatalogImport.model_validate_json(SEED.read_text())


@pytest.fixture
def repo(tmp_path):
    repository = SQLiteRepository(tmp_path / "catalog.db")
    yield repository
    repository.connection.close()


def test_seed_repeat_update_and_reopen(repo):
    catalog = CatalogRepository(repo)
    data = sample()
    assert catalog.import_catalog(data) == {"pois": 7, "routes": 3}
    catalog.import_catalog(data)
    assert len(catalog.list_pois()) == 7
    assert len(catalog.list_pois("顺德")) == 3
    changed = data.pois[0].model_copy(update={"ticket_cny": 12})
    catalog.import_catalog(CatalogImport(pois=[changed]))
    path = repo.connection.execute("PRAGMA database_list").fetchone()[2]
    reopened = SQLiteRepository(path)
    try:
        assert CatalogRepository(reopened).get_poi(changed.id).ticket_cny == 12
        assert len(CatalogRepository(reopened).list_pois()) == 7
        assert len(catalog.get_routes("sd-daliang-station", "sd-qinghui-garden")) == 1
    finally:
        reopened.connection.close()


def test_official_destination_scopes_select_only_trusted_localities(repo):
    import gzip

    from app.schemas.catalog import CHANGBAISHAN_CORE_MCT_ID
    from app.schemas.planning_data import PlaceQuery
    from app.services.planning_data_service import PlanningDataService

    with gzip.open(SEED.with_name("official_mct.json.gz"), "rt", encoding="utf-8") as source:
        official = CatalogImport.model_validate_json(source.read())
    relevant = [poi for poi in official.pois if poi.province in {"吉林", "云南"}]
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=relevant))
    mountain = catalog.list_pois("长白山")
    assert [(p.id, p.city) for p in mountain] == [(CHANGBAISHAN_CORE_MCT_ID, "长白山")]
    assert catalog.get_poi(CHANGBAISHAN_CORE_MCT_ID).city is None
    yanji = catalog.list_pois("延吉市")
    assert yanji and all(p.city == "延吉" and "延吉市" in p.name for p in yanji)
    assert set(p.id for p in yanji) < set(p.id for p in catalog.list_pois("延边朝鲜族自治州"))
    bian = catalog.list_pois("西双版纳")
    assert bian and {p.id for p in bian} == {p.id for p in catalog.list_pois("西双版纳傣族自治州")}
    assert not {p.id for p in bian} & {p.id for p in catalog.list_pois("景洪")}
    selection = PlanningDataService(repo).resolve(
        PlaceQuery(key="mountain", city="长白山", query=mountain[0].name,
                   selected_poi_id=mountain[0].id, categories=[mountain[0].category]),
        allow_online=False)
    assert selection.selected is not None and selection.selected.city == "长白山"


def test_bad_route_rolls_back_prior_poi_update(repo):
    catalog = CatalogRepository(repo)
    data = sample()
    catalog.import_catalog(data)
    changed = data.pois[0].model_copy(update={"name": "不应保存"})
    invalid = data.routes[0].model_copy(update={"to_poi_id": "missing"})
    with pytest.raises(ValueError, match="不存在"):
        catalog.import_catalog(CatalogImport(pois=[changed], routes=[invalid]))
    assert catalog.get_poi(changed.id).name == data.pois[0].name


def test_province_aliases_unify_official_and_map_filters(repo):
    data = sample()
    official = data.pois[0].model_copy(update={"province": "广东", "id": "mct:sample"})
    mapped = data.pois[0].model_copy(update={"province": "广东省", "id": "amap:sample"})
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=[official, mapped]))
    assert len(catalog.list_pois(province="广东")) == 2
    assert catalog.list_pois(province="广东省") == catalog.list_pois(province="广东")
    assert catalog.coverage()["provinces"] == {"广东": 2}


def test_upgrade_normalizes_existing_map_province_without_changing_identity(repo):
    data = sample().pois[0].model_dump(mode="json")
    data.update(id="amap:old", province="广东省", longitude=113.3, latitude=23.1, coordinate_system="GCJ-02")
    with repo.connection:
        repo.connection.execute("INSERT INTO catalog_pois (id, city, payload, updated_at, province, category) VALUES (?, ?, ?, ?, ?, ?)",
                                (data["id"], data["city"], json.dumps(data), "2026-11-12", "广东省", data["category"]))
        repo.connection.execute("DELETE FROM schema_migrations WHERE version=4")
    path = repo.connection.execute("PRAGMA database_list").fetchone()[2]
    upgraded = SQLiteRepository(path)
    try:
        catalog = CatalogRepository(upgraded)
        places = catalog.list_pois(province="广东")
        assert len(places) == 1 and places[0].id == "amap:old" and places[0].longitude == 113.3
        assert catalog.coverage()["provinces"] == {"广东": 1}
        stored = json.loads(upgraded.connection.execute("SELECT payload FROM catalog_pois").fetchone()[0])
        assert stored == {**data, "province": "广东"}
    finally:
        upgraded.connection.close()


@pytest.mark.parametrize("update", [{"duration_minutes": -1}, {"cost_cny": float("nan")},
                                  {"walking_minutes": 9}, {"quality": "verified", "duration_minutes": None}])
def test_invalid_routes_rejected(update):
    with pytest.raises(ValidationError):
        Route.model_validate({**sample().routes[0].model_dump(), **update})


def test_duplicate_keys_windows_and_coordinates():
    data = sample()
    with pytest.raises(ValidationError):
        CatalogImport(pois=[data.pois[0], data.pois[0]])
    with pytest.raises(ValidationError):
        Poi.model_validate({**data.pois[0].model_dump(), "longitude": 113})
    with pytest.raises(ValidationError):
        OpeningRule(valid_from=date.today(), valid_until=date.today(), weekly={1: [("17:00", "09:00")]})
    with pytest.raises(ValidationError):
        OpeningRule(valid_from=date.today(), valid_until=date.today(), weekly={8: []})


def test_sql_parameters_and_pagination(repo):
    catalog = CatalogRepository(repo)
    catalog.import_catalog(sample())
    assert catalog.list_pois("广州' OR 1=1 --") == []
    assert len(catalog.list_pois(limit=2, offset=2)) == 2
    with pytest.raises(ValueError):
        catalog.list_pois(limit=10000)


def test_fact_dates_closed_unknown_and_estimated_transport(repo):
    catalog = CatalogRepository(repo)
    data = sample()
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    # Deterministic near-term windows independent of the checked-in seed's age.
    for poi in data.pois:
        if poi.opening:
            poi.opening.valid_from = today - timedelta(days=7)
            poi.opening.valid_until = today + timedelta(days=7)
    museum = data.pois[0]
    museum.opening.weekly = {today.isoweekday(): []}
    catalog.import_catalog(data)
    trip, _ = room()  # Plan itself is independent of the global catalog.
    from app.schemas import Trip
    trip = Trip.model_validate(trip).model_copy(update={"start_date": today.isoformat()})
    plan = TestPlanner().generate(type("Context", (), {"trip": trip, "target_version": 1})())
    plan.days[0].nodes[0].poi_id = museum.id
    facts = CatalogService(repo).facts_for_plan(trip, plan)
    assert facts.places[museum.id].opening_hours[today.isoformat()] == []
    assert facts.node_walking_minutes == {}  # Missing never becomes zero.
    trip.start_date = "2099-01-01"
    assert CatalogService(repo).facts_for_plan(trip, plan).places == {}
    trip.start_date = today.isoformat()
    origin = TimelineNode(id="station", type="rest", poi_id="sd-daliang-station", city="顺德", title="地铁站",
                          start_time="10:00", end_time="10:05", description="出站")
    destination = origin.model_copy(update={"id": "garden", "poi_id": "sd-qinghui-garden"})
    plan.days = [PlanDay(day=1, city="顺德", theme="园林", nodes=[origin, destination])]
    assert CatalogService(repo).facts_for_plan(trip, plan).legs == {}
    verified = data.routes[0].model_copy(update={"quality": "verified", "valid_from": today, "valid_until": today})
    catalog.import_catalog(CatalogImport(routes=[verified]))
    assert CatalogService(repo).facts_for_plan(trip, plan).legs["station->garden"].duration_minutes == 8
    station = catalog.get_poi("sd-daliang-station")
    catalog.import_catalog(CatalogImport(pois=[station.model_copy(update={"timezone": "Europe/London"})]))
    assert CatalogService(repo).facts_for_plan(trip, plan).legs == {}
    catalog.import_catalog(CatalogImport(pois=[station]))
    # With two possible modes the current Plan cannot specify which is used.
    other = verified.model_copy(update={"mode": "transit"})
    catalog.import_catalog(CatalogImport(routes=[other]))
    assert CatalogService(repo).facts_for_plan(trip, plan).legs == {}


def test_expired_evidence_and_wrong_city_never_validate(repo):
    catalog = CatalogRepository(repo)
    data = sample()
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    museum = data.pois[0]
    museum.opening.valid_from = today - timedelta(days=10)
    museum.opening.valid_until = today - timedelta(days=1)
    catalog.import_catalog(data)
    from app.schemas import Trip
    trip_data, _ = room()
    trip = Trip.model_validate(trip_data).model_copy(update={"start_date": (today - timedelta(days=2)).isoformat()})
    plan = TestPlanner().generate(type("Context", (), {"trip": trip, "target_version": 1})())
    plan.days[0].nodes[0].poi_id = museum.id
    assert CatalogService(repo).facts_for_plan(trip, plan).places == {}
    museum.opening.valid_until = today + timedelta(days=2)
    catalog.import_catalog(CatalogImport(pois=[museum]))
    plan.days[0].nodes[0].city = "佛山"
    assert CatalogService(repo).facts_for_plan(trip, plan).places == {}


def test_import_cli_uses_explicit_database(tmp_path):
    root = Path(__file__).resolve().parents[2]
    database = tmp_path / "cli.db"
    command = [sys.executable, str(root / "scripts/catalog.py"), "--database", str(database), "import", str(SEED)]
    result = subprocess.run(command, check=True, capture_output=True, text=True, cwd=root)
    assert json.loads(result.stdout) == {"pois": 7, "routes": 3}
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM catalog_pois").fetchone()[0] == 7


def test_catalog_api_authentication_filters_and_no_write_api(repo, monkeypatch):
    from app.services.catalog_service import catalog_service
    catalog = CatalogRepository(repo)
    catalog.import_catalog(sample())
    monkeypatch.setattr(catalog_service, "catalog", catalog)
    client = TestClient(app)
    assert client.get("/api/catalog/pois").status_code == 401
    headers, _ = login()
    result = client.get("/api/catalog/pois?city=顺德", headers=headers)
    assert result.status_code == 200 and len(result.json()) == 3
    assert client.get("/api/catalog/pois/absent", headers=headers).status_code == 404
    assert client.get("/api/catalog/pois?limit=999", headers=headers).status_code == 422
    assert client.get("/api/catalog/routes?from_poi_id=sd-daliang-station&to_poi_id=sd-qinghui-garden", headers=headers).json()[0]["quality"] == "estimated"
    assert client.post("/api/catalog/pois", headers=headers, json={}).status_code == 405


def test_amap_success_units_and_missing_fields():
    def handler(request):
        assert request.url.params["key"] == "test-key"
        if request.url.path.endswith("place/text"):
            return httpx.Response(200, json={"status": "1", "pois": [
                {"id": "B0001", "name": "测试地点", "cityname": "广州市", "address": "测试路1号", "location": "113.3,23.1"}]})
        return httpx.Response(200, json={"status": "1", "route": {"paths": [{"duration": "61", "distance": "100"}]}})
    client = AmapCatalogClient("test-key", transport=httpx.MockTransport(handler))
    poi = client.search_pois("广州", "博物馆")[0]
    assert poi.coordinate_system == "GCJ-02" and poi.ticket_cny is None and poi.opening is None
    route = client.walking_route(poi, poi.model_copy(update={"id": "amap:other"}))
    assert route.duration_minutes == route.walking_minutes == 2
    assert route.quality == "estimated"
    assert "test-key" not in route.model_dump_json()


@pytest.mark.parametrize("response", [httpx.Response(403, text="secret-key"),
                                     httpx.Response(200, json={"status": "0", "info": "secret-key"}),
                                     httpx.Response(200, text="not json"),
                                     httpx.Response(200, json={"status": "1", "pois": [{"location": []}]})])
def test_amap_errors_are_sanitized(response):
    client = AmapCatalogClient("secret-key", transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(MapDataError) as error:
        client.search_pois("广州", "博物馆")
    assert "secret-key" not in str(error.value)


def test_amap_timeout_and_no_key():
    with pytest.raises(MapDataError):
        AmapCatalogClient("")
    def timeout(request):
        raise httpx.ReadTimeout("secret-key", request=request)
    client = AmapCatalogClient("secret-key", transport=httpx.MockTransport(timeout))
    with pytest.raises(MapDataError, match="请求失败") as error:
        client.search_pois("广州", "博物馆")
    assert "secret-key" not in str(error.value)
