from types import SimpleNamespace

import pytest

from app.schemas import Plan, PlanDay, TimelineNode
from app.schemas.catalog import Poi
from app.services.itinerary_logistics import add_logistics, preserve_manual_logistics


SOURCE = {"url": "https://example.com/map", "checked_on": "2026-11-17", "note": "测试地图查询"}


def poi(identifier, name, **kwargs):
    return Poi(id=identifier, name=name, city="广州", longitude=113.3, latitude=23.1,
               coordinate_system="GCJ-02", sources=[SOURCE], **kwargs)


def node(p, start, end, price=0):
    return TimelineNode(id=p.id, poi_id=p.id, city=p.city, type="poi", title=p.name,
                        start_time=start, end_time=end, estimated_cost=price, description="")


def context(days=1, end="18:00"):
    trip = SimpleNamespace(start_date="2026-11-18", end_date=f"2026-11-{17+days}", end_time=end, days=days,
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
    if adjusts:
        edited = result.model_copy(deep=True)
        edited.days[0].nodes[0].end_time = "09:55"
        preserve_manual_logistics(result, edited)
        assert edited.transport_cost_per_member == 0 and edited.estimated_cost_per_member == 10
        assert any("人工修改" in line for line in edited.warnings)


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
