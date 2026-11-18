from types import SimpleNamespace

import pytest

from app.schemas import Plan, PlanDay, TimelineNode
from app.schemas.catalog import Poi, Route, RouteOption
from app.schemas.planning_data import DataIssue
from app.services import itinerary_logistics
from app.services.itinerary_logistics import add_logistics, preserve_manual_logistics
from app.validators import validate_plan


SOURCE = {"url": "https://example.com/map", "checked_on": "2026-11-17", "note": "测试地图查询"}


def poi(identifier, name, **kwargs):
    return Poi(id=identifier, name=name, city="广州", longitude=113.3, latitude=23.1,
               coordinate_system="GCJ-02", sources=[SOURCE], **kwargs)


def node(p, start, end, price=0):
    return TimelineNode(id=p.id, poi_id=p.id, city=p.city, type="poi", title=p.name,
                        start_time=start, end_time=end, estimated_cost=price, description="")


def context(days=1, end="18:00"):
    trip = SimpleNamespace(start_date="2026-11-18", start_time="09:00", end_date=f"2026-11-{17+days}", end_time=end, days=days,
                           members=["member-1", "member-2"])
    return SimpleNamespace(trip=trip, preferences=[], decisions=[])


def plan_with_days(*days):
    return Plan(id="plan", trip_id="trip", version=1, name="路线", score=80, summary="", pace="balanced",
                estimated_cost_per_member=10, days=[PlanDay(day=i+1, city="广州", theme="", nodes=nodes)
                                                    for i,nodes in enumerate(days)])


def routes(_, request):
    assert [leg.mode for leg in request.legs] == ["walking", "transit", "driving"]
    assert request.legs[1].departure_time is not None
    walking = SimpleNamespace(duration_minutes=32, walking_minutes=32, cost_cny=0, taxi_cost_per_vehicle_cny=None)
    transit = SimpleNamespace(duration_minutes=11, walking_minutes=8, cost_cny=4, taxi_cost_per_vehicle_cny=None)
    driving = SimpleNamespace(duration_minutes=7, walking_minutes=None, cost_cny=None, taxi_cost_per_vehicle_cny=58)
    return SimpleNamespace(legs=[SimpleNamespace(index=i, status="available", route=route)
                                 for i, route in enumerate([walking, transit, driving])], issues=[], external_requests=3)


@pytest.mark.parametrize("end,adjusts", [("18:00", True), ("10:32", False)])
def test_compares_options_shifts_for_transit_and_only_counts_selected_fare(end, adjusts):
    a, b = poi("poi:a","第一站"), poi("poi:b","第二站")
    plan = plan_with_days([node(a,"09:00","10:00",10), node(b,"10:02","10:32")])
    catalog = SimpleNamespace(get_poi={a.id:a,b.id:b}.get)
    result = add_logistics(context(end=end), plan, catalog, routes,
                           {"budget_per_member":20, "walking_limit_minutes":20}, True)
    leg = result.days[0].transfers[0]
    assert [o.reference_cost_per_member_cny for o in leg.options] == [0,4,29]
    assert leg.selected_mode == ("transit" if adjusts else None)
    assert leg.adjusted_minutes == (9 if adjusts else 0)
    assert leg.requires_review == (not adjusts)
    assert result.estimated_cost_per_member == (14 if adjusts else 10)
    assert result.days[0].nodes[1].start_time == ("10:11" if adjusts else "10:02")
    assert any(i.code == "insufficient_transfer_time" and i.severity == "error"
               for i in validate_plan(result)) == (not adjusts)
    if adjusts:
        edited = result.model_copy(deep=True)
        edited.days[0].nodes[0].end_time = "09:55"
        preserve_manual_logistics(result, edited)
        assert edited.transport_cost_per_member == 0 and edited.estimated_cost_per_member == 10
        assert any("人工修改" in line for line in edited.warnings)


@pytest.mark.parametrize("departure, fits", [("13:00", True), ("11:15", False)])
def test_long_scenic_walk_uses_slack_without_moving_fixed_transport(departure, fits):
    park, temple, path = (poi(f"poi:{i}", title) for i, title in enumerate(
        ["西山森林公园", "西山景区-太华寺", "西山风景区-太华古道"]))
    booked = TimelineNode(id="booked", city="广州", type="intercity_transport", title="已选跨城接驳",
                          start_time=departure, end_time="14:00", estimated_cost=25, description="")
    plan = plan_with_days([node(park, "09:00", "10:00"), node(temple, "10:20", "11:00"),
                           node(path, "11:05", "11:10"), booked])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (park, temple, path)}.get)
    context_for_day = context(end="14:00")
    context_for_day.preferences = [SimpleNamespace(submitted=True, available_from="2026-11-18 09:00",
                                                   available_until="2026-11-18 14:00"),
                                   SimpleNamespace(submitted=False, available_from=None,
                                                   available_until="2026-11-18 10:00")]

    def supply(_, request):
        origin = request.places[0].selected_poi_id
        duration = 59 if origin == park.id else 17
        route = SimpleNamespace(duration_minutes=duration, walking_minutes=duration, cost_cny=0,
                                taxi_cost_per_vehicle_cny=None)
        return SimpleNamespace(legs=[SimpleNamespace(index=0, status="available", route=route)],
                               issues=[], external_requests=1)

    add_logistics(context_for_day, plan, catalog, supply,
                  {"budget_per_member": 100, "walking_limit_minutes": 60}, True)
    day = plan.days[0]
    assert (day.nodes[-1].start_time, day.nodes[-1].end_time) == (departure, "14:00")
    assert [n.id for n in day.nodes] == [park.id, temple.id, path.id, booked.id]
    issues = [issue for issue in validate_plan(plan) if issue.code == "insufficient_transfer_time"]
    if fits:
        assert [(n.start_time, n.end_time) for n in day.nodes[1:3]] == [("10:59", "11:39"), ("11:56", "12:01")]
        assert day.transfers[0].selected_mode == "walking"
        assert day.transfers[0].adjusted_minutes == 39
        assert issues == []
    else:
        assert (day.nodes[1].start_time, day.nodes[1].end_time) == ("10:20", "11:00")
        assert day.transfers[0].selected_mode is None
        assert issues[0].node_id == temple.id
        assert "第 1 天「西山森林公园 → 西山景区-太华寺」只留了 20 分钟，已知路线需要 59 分钟" in issues[0].message


@pytest.mark.parametrize("last_entry, fits", [("13:20", True), ("13:19", False)])
def test_delay_can_wait_for_the_next_opening_window_before_last_entry(monkeypatch, last_entry, fits):
    a, b = poi("poi:a", "第一站"), poi("poi:b", "午间关闭的展馆")
    plan = plan_with_days([node(a, "09:00", "10:00"), node(b, "10:02", "10:32")])
    catalog = SimpleNamespace(get_poi={a.id: a, b.id: b}.get)
    opening = SimpleNamespace(status="known", windows=[("09:00", "10:35"), ("13:20", "15:30")],
                              last_entry=last_entry)
    monkeypatch.setattr(itinerary_logistics, "opening_for_date", lambda *_: opening)

    add_logistics(context(), plan, catalog, routes,
                  {"budget_per_member": 20, "walking_limit_minutes": 20}, True)
    stop = plan.days[0].nodes[1]
    leg = plan.days[0].transfers[0]
    assert (stop.start_time, stop.end_time) == (("13:20", "13:50") if fits else ("10:02", "10:32"))
    assert leg.selected_mode == ("transit" if fits else None)
    assert leg.adjusted_minutes == (198 if fits else 0)


def test_moves_existing_late_stop_earlier_when_the_known_opening_allows_it(monkeypatch):
    tower, hall = poi("poi:tower", "西山风景区-海会塔"), poi("poi:hall", "西山风景区-华亭寺云楼")
    plan = plan_with_days([node(tower, "15:15", "15:50"), node(hall, "16:20", "16:45")])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (tower, hall)}.get)
    opening = SimpleNamespace(status="known", windows=[("08:30", "16:30")], last_entry=None)
    monkeypatch.setattr(itinerary_logistics, "opening_for_date", lambda *_: opening)

    def supply(_, request):
        walk = SimpleNamespace(duration_minutes=1, walking_minutes=1, cost_cny=0, taxi_cost_per_vehicle_cny=None)
        return SimpleNamespace(legs=[SimpleNamespace(index=0, status="available", route=walk)], issues=[], external_requests=0)

    add_logistics(context(), plan, catalog, supply, {"budget_per_member": None, "walking_limit_minutes": 60}, True)
    stop = plan.days[0].nodes[1]
    assert (stop.start_time, stop.end_time) == ("16:05", "16:30")
    assert plan.days[0].transfers[0].selected_mode == "walking"


def test_checks_trip_boundary_even_when_a_route_fits_the_original_gap():
    waterfall, meal = poi("poi:waterfall", "叠水瀑布"), poi("poi:meal", "川味餐厅", category="meal")
    dinner = node(meal, "17:52", "18:22")
    dinner.type = "meal"
    plan = plan_with_days([node(waterfall, "16:00", "17:03"), dinner])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (waterfall, meal)}.get)

    def supply(_, request):
        timings = {"walking": (37, 37), "transit": (49, 41), "driving": (25, None)}
        return SimpleNamespace(legs=[SimpleNamespace(index=i, status="available", route=SimpleNamespace(
            duration_minutes=timings[leg.mode][0], walking_minutes=timings[leg.mode][1], cost_cny=None,
            taxi_cost_per_vehicle_cny=30 if leg.mode == "driving" else None)) for i, leg in enumerate(request.legs)],
            issues=[], external_requests=0)

    add_logistics(context(), plan, catalog, supply, {"budget_per_member": 100, "walking_limit_minutes": 60}, True)
    stop = plan.days[0].nodes[1]
    assert (stop.start_time, stop.end_time) == ("17:30", "18:00")
    assert plan.days[0].transfers[0].selected_mode == "driving"


@pytest.mark.parametrize("departure, fits", [("16:30", True), ("16:15", False)])
def test_repairs_overlapping_stops_without_inventing_missing_route_times(departure, fits):
    forest, tower = poi("poi:forest", "西山森林公园"), poi("poi:tower", "西山风景区-海会塔")
    fixed = TimelineNode(id="booked", city="广州", type="intercity_transport", title="已选跨城接驳",
                         start_time=departure, end_time="17:00", estimated_cost=25, description="")
    plan = plan_with_days([node(forest, "15:00", "16:00"), node(tower, "15:50", "16:10"), fixed])
    catalog = SimpleNamespace(get_poi={forest.id: forest}.get)

    def supply(_, request):
        pytest.fail("Missing coordinates must not trigger a route query")

    add_logistics(context(), plan, catalog, supply, {"budget_per_member": None, "walking_limit_minutes": 60}, True)
    day = plan.days[0]
    assert (day.nodes[-1].start_time, day.nodes[-1].end_time) == (departure, "17:00")
    issues = [issue for issue in validate_plan(plan) if issue.code == "schedule_overlap"]
    if fits:
        assert (day.nodes[1].start_time, day.nodes[1].end_time) == ("16:00", "16:20")
        assert not issues
        transfer = day.transfers[0]
        assert transfer.requires_review and transfer.selected_mode is None
        assert all(option.duration_minutes is None for option in transfer.options)
        assert "缺少路线端点坐标" in plan.warnings[0]
    else:
        assert (day.nodes[1].start_time, day.nodes[1].end_time) == ("15:50", "16:10")
        assert issues[0].node_id == tower.id
        assert "西山森林公园」结束于 16:00，与「西山风景区-海会塔」的开始时间 15:50 重叠" in issues[0].message


def test_manual_total_preserves_extra_costs_and_removes_stale_fare_once():
    a, b = poi("poi:a", "第一站"), poi("poi:b", "第二站")
    plan = plan_with_days([node(a, "09:00", "10:00", 10), node(b, "10:20", "11:00")])
    catalog = SimpleNamespace(get_poi={a.id: a, b.id: b}.get)
    current = add_logistics(context(), plan, catalog, routes,
                            {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    assert current.transport_cost_per_member == 4
    edited = current.model_copy(deep=True)
    edited.estimated_cost_per_member = 100  # Includes personal costs outside nodes.
    preserve_manual_logistics(current, edited)
    assert edited.estimated_cost_per_member == 100
    moved = edited.model_copy(deep=True)
    moved.days[0].nodes[0].end_time = "09:55"
    preserve_manual_logistics(edited, moved)
    assert moved.transport_cost_per_member == 0
    assert moved.estimated_cost_per_member == 96
    saved_again = moved.model_copy(deep=True)
    preserve_manual_logistics(moved, saved_again)
    assert saved_again.estimated_cost_per_member == 96


def test_local_transport_placeholder_queries_actual_endpoints_and_uses_reserved_time():
    a, b = poi("poi:a", "餐馆"), poi("poi:b", "陈家祠")
    travel = TimelineNode(id="travel", type="intercity_transport", city="广州", title="前往陈家祠",
                          start_time="12:30", end_time="13:15", estimated_cost=0, description="交通待核实")
    plan = plan_with_days([node(a, "11:15", "12:30", 10), travel, node(b, "13:15", "14:45")])
    calls = []

    def supply(ctx, request):
        calls.append([p.selected_poi_id for p in request.places])
        return routes(ctx, request)

    result = add_logistics(context(), plan, SimpleNamespace(get_poi={a.id: a, b.id: b}.get), supply,
                           {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    assert calls == [[a.id, b.id]]
    assert [n.id for n in result.days[0].nodes] == [a.id, b.id]
    transfer = result.days[0].transfers[0]
    assert (transfer.from_node_id, transfer.to_node_id) == (a.id, b.id)
    assert transfer.departure_time == "12:30"
    assert transfer.adjusted_minutes == 0
    assert result.days[0].nodes[1].start_time == "13:15"
    assert result.estimated_cost_per_member == 14  # Fare counted once.


@pytest.mark.parametrize("kind", ["paid", "cross_city", "identified", "offline"])
def test_explicit_transport_is_not_deleted(kind):
    a, b = poi("poi:a", "车站A"), poi("poi:b", "车站B")
    travel = TimelineNode(id="travel", type="intercity_transport", city="广州", title="交通安排",
                          start_time="10:00", end_time="11:00", estimated_cost=25 if kind == "paid" else 0,
                          poi_id="station" if kind == "identified" else None, description="保留")
    end = node(b, "11:00", "12:00")
    if kind == "cross_city":
        end.city = "佛山"
    plan = plan_with_days([node(a, "09:00", "10:00"), travel, end])
    result = add_logistics(context(), plan, SimpleNamespace(get_poi=lambda _: None), routes,
                           {"budget_per_member": 100, "walking_limit_minutes": 20}, kind != "offline")
    assert any(n.id == "travel" for n in result.days[0].nodes)


def test_multiday_transport_queries_only_same_day_stops():
    a, b, c, d = [poi(f"poi:{i}", f"游览地点{i}") for i in range(4)]
    plan = plan_with_days([node(a, "09:00", "10:00", 10), node(b, "10:20", "11:00")],
                          [node(c, "09:00", "10:00"), node(d, "10:20", "11:00")])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (a, b, c, d)}.get)
    calls = []

    def supply(ctx, request):
        assert request.revision == 2
        calls.append(tuple(p.selected_poi_id for p in request.places))
        return routes(ctx, request)

    result = add_logistics(context(days=2), plan, catalog, supply,
                           {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    assert [[n.poi_id for n in day.nodes] for day in result.days] == [[a.id, b.id], [c.id, d.id]]
    assert calls == [(a.id, b.id), (c.id, d.id)]
    assert result.transport_cost_per_member == 8 and result.estimated_cost_per_member == 18


def test_offline_routes_use_maintained_facts_without_assuming_missing_fare():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.repositories.catalog_repository import CatalogRepository
    from app.repositories.sqlite_repository import SQLiteRepository
    from app.schemas.catalog import CatalogImport
    from app.services.planning_data_service import PlanningDataService

    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    travel_day = today + timedelta(days=1)
    a, b = poi("poi:offline-a", "第一站"), poi("poi:offline-b", "第二站")
    stored_route = Route(from_poi_id=a.id, to_poi_id=b.id, mode="transit", quality="verified",
                         duration_minutes=14, walking_minutes=0, cost_cny=None, sources=[SOURCE],
                         valid_from=today, valid_until=travel_day, service_date=travel_day, departure_time="10:00")
    repository = SQLiteRepository(":memory:")
    try:
        catalog = CatalogRepository(repository)
        catalog.import_catalog(CatalogImport(pois=[a, b], routes=[stored_route]))
        evidence = PlanningDataService(repository)
        ctx = context()
        ctx.trip.start_date = ctx.trip.end_date = travel_day.isoformat()
        plan = plan_with_days([node(a, "09:00", "10:00", 10), node(b, "10:20", "11:00")])

        def offline_supply(_, request):
            assert not request.allow_online
            bundle = evidence.prepare(request)
            assert bundle.external_requests == 0
            return bundle

        result = add_logistics(ctx, plan, catalog, offline_supply,
                               {"budget_per_member": 50, "walking_limit_minutes": 10}, False)
        leg = result.days[0].transfers[0]
        assert leg.selected is not None and leg.selected.mode == "transit"
        assert leg.selected.duration_minutes == 14 and leg.selected.reference_cost_per_member_cny is None
        assert result.estimated_cost_per_member == 10 and result.budget_status == "undetermined"
    finally:
        repository.connection.close()


def test_walk_cap_applies_independently_to_two_transfers_in_one_day():
    a, b, c = [poi(f"poi:{index}", f"游览地点{index}") for index in range(3)]
    plan = plan_with_days([node(a, "09:00", "10:00"), node(b, "10:20", "11:00"), node(c, "11:20", "12:00")])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (a, b, c)}.get)

    def supply(_, request):
        walk = SimpleNamespace(duration_minutes=15, walking_minutes=15, cost_cny=0, taxi_cost_per_vehicle_cny=None)
        legs = [SimpleNamespace(index=i, status="available", route=walk) for i, leg in enumerate(request.legs)
                if leg.mode == "walking"]
        return SimpleNamespace(legs=legs, issues=[], external_requests=0)

    add_logistics(context(), plan, catalog, supply, {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    assert [leg.selected_mode for leg in plan.days[0].transfers] == ["walking", "walking"]


def test_transit_route_preserves_the_longest_walk_from_its_primary_option():
    a, b = [poi(f"poi:{index}", f"游览地点{index}") for index in range(2)]
    plan = plan_with_days([node(a, "09:00", "10:00"), node(b, "11:00", "12:00")])
    catalog = SimpleNamespace(get_poi={p.id: p for p in (a, b)}.get)
    primary = RouteOption(provider_index=0, duration_minutes=55, walking_minutes=30, max_continuous_walking_minutes=15)
    route = Route(from_poi_id=a.id, to_poi_id=b.id, mode="transit", duration_minutes=55, walking_minutes=30,
                  cost_cny=4, quality="estimated", valid_from="2026-11-18", valid_until="2026-11-18", sources=[SOURCE],
                  alternatives=[RouteOption(provider_index=1, duration_minutes=45, walking_minutes=35,
                                            max_continuous_walking_minutes=35), primary])

    def supply(_, request):
        legs = [SimpleNamespace(index=i, status="available", route=route) for i, leg in enumerate(request.legs)
                if leg.mode == "transit"]
        return SimpleNamespace(legs=legs, issues=[], external_requests=0)

    add_logistics(context(), plan, catalog, supply, {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    selected = plan.days[0].transfers[0].selected
    assert (selected.mode, selected.walking_minutes, selected.max_continuous_walking_minutes) == ("transit", 30, 15)


@pytest.mark.parametrize("available,cached_last,expected_online,expected_resolved", [
    (200, False, 36, [5, 4, 6, 6, 3]),
    (5, True, 5, [1, 1, 1, 1, 2]),
    (0, True, 0, [0, 0, 0, 0, 1]),
])
def test_five_day_route_budget_reaches_later_days_and_reuses_cache(
    available, cached_last, expected_online, expected_resolved,
):
    pair_counts = [5, 4, 6, 6, 3]
    days, places = [], {}
    for day, count in enumerate(pair_counts, start=1):
        stops = []
        for index in range(count + 1):
            p = poi(f"poi:{day}-{index}", f"第{day}天地点{index}")
            places[p.id] = p
            stops.append(node(p, f"{9 + index:02d}:00", f"{9 + index:02d}:20"))
        days.append(stops)
    cached_endpoint = days[-1][-1].poi_id
    attempts = []
    walk = SimpleNamespace(duration_minutes=10, walking_minutes=10, cost_cny=0, taxi_cost_per_vehicle_cny=None)

    def supply(_, request):
        results, issues = [], []
        used = 0
        for index, leg in enumerate(request.legs):
            cached = cached_last and request.places[-1].selected_poi_id == cached_endpoint and leg.mode == "walking"
            if cached or (request.allow_online and used < request.max_requests):
                if not cached:
                    attempts.append(request.visit_date.day)
                    used += 1
                results.append(SimpleNamespace(index=index, status="available", route=walk))
            else:
                code = "request_budget" if request.allow_online else "offline_route_missing"
                issues.append(DataIssue(code=code, message="路线未取得", leg_index=index))
        return SimpleNamespace(legs=results, issues=issues, external_requests=used)

    result = add_logistics(context(days=5), plan_with_days(*days), SimpleNamespace(get_poi=places.get), supply,
                           {"budget_per_member": 100, "walking_limit_minutes": None}, True,
                           map_requests_available=available)
    assert [len(day.transfers) for day in result.days] == pair_counts
    assert [sum(leg.selected_mode is not None for leg in day.transfers) for day in result.days] == expected_resolved
    assert len(attempts) == expected_online
    if attempts:
        assert attempts[:5] == [18, 19, 20, 21, 22]
    if available <= 5:
        pending = [leg for day in result.days for leg in day.transfers if leg.requires_review]
        assert pending and all("项目高德路线查询额度已用完" in leg.options[0].note for leg in pending)


def test_later_transit_uses_shifted_departure_even_after_interleaving_days():
    a, b, c, d, e = [poi(f"poi:{i}", f"地点{i}") for i in range(5)]
    plan = plan_with_days(
        [node(a, "09:00", "10:00"), node(b, "10:02", "10:32"), node(c, "10:50", "11:50")],
        [node(d, "09:00", "10:00"), node(e, "10:20", "11:00")],
    )
    catalog = SimpleNamespace(get_poi={place.id: place for place in (a, b, c, d, e)}.get)
    departures = []

    def supply(ctx, request):
        departures.append((request.visit_date.day, request.legs[1].departure_time))
        return routes(ctx, request)

    add_logistics(context(days=2), plan, catalog, supply,
                  {"budget_per_member": 100, "walking_limit_minutes": 20}, True)
    assert departures == [(18, "10:00"), (19, "10:00"), (18, "10:41")]


def test_leading_missing_coordinates_do_not_delay_a_days_first_online_route():
    a, b, c, d, e, f, g = [poi(f"poi:{i}", f"地点{i}") for i in range(7)]
    plan = plan_with_days(
        [node(a, "09:00", "09:30"), node(b, "10:00", "10:30"), node(c, "11:00", "11:30")],
        [node(d, "09:00", "09:30"), node(e, "10:00", "10:30"),
         node(f, "11:00", "11:30"), node(g, "12:00", "12:30")],
    )
    catalog = SimpleNamespace(get_poi={place.id: place for place in (a, b, c, f, g)}.get)
    attempts = []
    walk = SimpleNamespace(duration_minutes=10, walking_minutes=10, cost_cny=0, taxi_cost_per_vehicle_cny=None)

    def supply(_, request):
        if request.allow_online:
            attempts.append((request.visit_date.day, request.places[0].selected_poi_id))
            return SimpleNamespace(legs=[SimpleNamespace(index=0, status="available", route=walk)],
                                   issues=[], external_requests=1)
        return SimpleNamespace(legs=[], issues=[], external_requests=0)

    add_logistics(context(days=2), plan, catalog, supply,
                  {"budget_per_member": None, "walking_limit_minutes": None}, True, map_requests_available=2)
    assert attempts == [(18, a.id), (19, f.id)]
    assert [(leg.from_node_id, leg.selected_mode) for leg in plan.days[0].transfers] == [
        (a.id, "walking"), (b.id, None),
    ]
    assert [(leg.from_node_id, leg.selected_mode) for leg in plan.days[1].transfers] == [
        (d.id, None), (e.id, None), (f.id, "walking"),
    ]
    assert all("缺少路线端点坐标" in leg.options[0].note for leg in plan.days[1].transfers[:2])


def test_expired_online_budget_uses_cache_and_only_walks_within_known_site(monkeypatch):
    a = poi("poi:a", "景区")
    b = poi("poi:b", "园内展馆", parent_poi_id=a.id)
    c = poi("poi:c", "其他地点")
    catalog = SimpleNamespace(get_poi={place.id: place for place in (a, b, c)}.get)
    plan = plan_with_days([node(a, "09:00", "10:00"), node(b, "10:20", "11:00"), node(c, "11:20", "12:00")])
    ctx = context()
    ctx.evidence_deadline = 100
    monkeypatch.setattr(itinerary_logistics, "monotonic", lambda: 100)
    modes_by_pair = []

    def supply(_, request):
        assert not request.allow_online
        modes_by_pair.append([leg.mode for leg in request.legs])
        if request.places[-1].selected_poi_id == b.id:
            route = SimpleNamespace(duration_minutes=8, walking_minutes=8, cost_cny=0, taxi_cost_per_vehicle_cny=None)
            return SimpleNamespace(legs=[SimpleNamespace(index=0, status="available", route=route)], issues=[], external_requests=0)
        issues = [DataIssue(code="offline_route_missing", message="路线未取得", leg_index=i)
                  for i in range(len(request.legs))]
        return SimpleNamespace(legs=[], issues=issues, external_requests=0)

    add_logistics(ctx, plan, catalog, supply, {"budget_per_member": None, "walking_limit_minutes": None}, True)
    assert modes_by_pair == [["walking"], ["walking", "transit", "driving"]]
    cached, pending = plan.days[0].transfers
    assert cached.selected_mode == "walking"
    assert pending.requires_review and "时间预算已用完" in pending.options[0].note
    assert any("时间预算已用完" in warning for warning in plan.warnings)


def test_reading_legacy_plan_preserves_sightseeing_and_the_remaining_fare():
    a, b = [poi(f"poi:{i}", f"游览地点{i}") for i in range(2)]
    raw = plan_with_days([node(a, "09:00", "10:00", 10), node(b, "10:20", "11:00")]).model_dump()
    visit, second_visit = raw["days"][0]["nodes"]
    raw["days"][0]["nodes"].append({**second_visit, "id": "legacy-stay", "type": "hotel", "title": "旧酒店",
                                    "start_time": "19:00", "end_time": "19:30", "estimated_cost": 100})
    def fare(start, end, price):
        return {"from_node_id": start["id"], "to_node_id": end["id"], "from_title": start["title"],
                "to_title": end["title"], "departure_time": start["end_time"], "selected_mode": "transit",
                "options": [{"mode": "transit", "reference_cost_per_member_cny": price}]}

    raw["days"][0]["transfers"] = [fare(visit, second_visit, 4), fare(second_visit, raw["days"][0]["nodes"][-1], 8)]
    raw["warnings"] = ["待核实｜住宿：房价待核实", "待核实｜行程交通：「游览地点1 → 旧酒店」", "景点营业待核实"]
    raw["summary"] = "白天安排景点，晚上保留入住时间。出发前确认景点开放。"
    raw["estimated_cost_per_member"] = 122
    restored = Plan.model_validate(raw)
    assert restored.days[0].nodes == [TimelineNode.model_validate(visit), TimelineNode.model_validate(second_visit)]
    assert restored.transport_cost_per_member == 4 and restored.estimated_cost_per_member == 14
    assert restored.warnings == ["景点营业待核实"]
    assert restored.summary == "白天安排景点，出发前确认景点开放。"
