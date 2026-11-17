from datetime import datetime

from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import CityStop, Trip
from app.schemas.catalog import CatalogImport, Poi
from app.schemas.preference import PreferenceRecord
from app.services.b_planning_provider import BPlanningProvider, DeterministicPlanner
from app.services.itinerary_candidates import daily_visit_capacity
from app.services.planning_data_service import PlanningDataService
from app.services.planning_port import PlanningInput


class CapturePlanner(DeterministicPlanner):
    def plan(self, spec):
        self.spec = spec
        return super().plan(spec)


def trip_input(pace, *, days=5, start="09:00", end="18:00", **preferences):
    trip = Trip(id="test", title="重庆分区测试", start_date="2026-11-18", start_time=start,
                end_date=f"2026-11-{17 + days}", end_time=end, days=days, status="planning",
                cities=[CityStop(city="重庆", theme="自然")], members=[])
    pref = PreferenceRecord(trip_id=trip.id, user_id="me", pace=pace, submitted=True,
                            updated_at=datetime(2026, 11, 17), **preferences)
    return PlanningInput(trip, 1, [pref], None, [], [])


def places_at(region, longitude, district):
    for category, count in (("park", 8), ("meal", 6)):
        for index in range(count):
            name = f"{region}{'公园' if category == 'park' else '餐馆'}{index}"
            yield Poi(id=f"{district}-{category}-{index}", name=name, city="重庆",
                      category=category, district=region,
                      longitude=longitude + index * 0.0004, latitude=29.0,
                      coordinate_system="GCJ-02", sources=[
                          {"url": "https://example.com/catalog", "checked_on": "2026-11-17", "note": "测试地点"},
                      ])


def test_capacity_uses_travel_window_and_shared_availability():
    relaxed = daily_visit_capacity(trip_input("relaxed"), "relaxed")
    packed = daily_visit_capacity(trip_input("packed"), "packed")
    short = daily_visit_capacity(trip_input("packed", days=1, start="14:00", end="18:00",
                                           available_until="2026-11-18 16:00"), "packed")
    assert [d["visit_slots"] for d in relaxed] == [2] * 5
    assert [d["visit_slots"] for d in packed] == [3] * 5
    assert (short[0]["available_minutes"], short[0]["visit_slots"]) == (120, 1)


def test_real_data_port_keeps_distinct_scenic_and_meal_candidates_in_each_area():
    repository = SQLiteRepository(":memory:")
    catalog = CatalogRepository(repository)
    stops = [place for region, longitude, code in (
        ("洪崖洞", 106.57, "core"), ("大坪", 106.49, "daping"), ("四面山", 106.39, "simianshan"),
    ) for place in places_at(region, longitude, code)]
    anchor = next(p for p in stops if p.id == "simianshan-park-0")
    anchor.name = "四面山国家级风景名胜区-四面山风光"
    stops.extend([
        anchor.model_copy(update={"id": "duplicate-park", "name": "四面山景区"}),
        anchor.model_copy(update={"id": "misclassified-meal", "name": "四面山美食餐厅"}),
    ])
    catalog.import_catalog(CatalogImport(pois=stops))
    planner = CapturePlanner()
    provider = BPlanningProvider(planner, bind_run=False, data_service=PlanningDataService(repository), catalog=catalog)
    req = trip_input("packed", must_visit=["core-park-0", "daping-park-0", "simianshan-park-0"])
    plan = provider.generate(req)
    regions = planner.spec["regions"]
    assert [r["anchor"] for r in regions] == ["洪崖洞公园0", "大坪公园0", anchor.name]
    assert all(len(region["meal_ids"]) == 4 and len(region["recommended_ids"]) >= 5 for region in regions)
    assert all(place.startswith("simianshan-") for place in regions[-1]["meal_ids"] + regions[-1]["recommended_ids"])
    ids = [node.poi_id for day in plan.days for node in day.nodes if node.type == "poi"]
    assert len(ids) == len(set(ids)) == 15
    assert set(req.preferences[0].must_visit) <= set(ids)
    assert not [node for day in plan.days for node in day.nodes if node.type == "hotel"]
