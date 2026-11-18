from datetime import date

import pytest

from app.schemas import Plan
from app.schemas.catalog import Poi
from app.schemas.preference import PreferencePayload
from app.schemas.trip import CityStop
from app.services.business_service import business_service
from app.services.itinerary_candidates import _anchors
from app.services.planning_preflight import PlanningRequirementsConflict
from test_b_provider import _provider, bundle, context, preference, trip
from test_business_api import TestPlanner, client, room, start


def test_group_pace_and_interests_consider_each_members_vote_once():
    provider = _provider(None, bind_run=False, planner=None)
    people = [
        preference(user_id="first", pace="relaxed", interests=["博物馆", "博物馆"]),
        preference(user_id="second", pace="packed", interests=["自然风景"]),
        preference(user_id="third", pace="balanced", interests=["自然风景"]),
    ]
    original = provider._constraints(context(preferences=people))
    assert original["pace"] == "balanced"
    assert original["interest_votes"] == {"博物馆": 1, "自然风景": 2}
    assert provider._constraints(context(preferences=people[::-1])) == original
    people[0].pace = "packed"
    people[2].interests = ["博物馆"]
    updated = provider._constraints(context(preferences=people))
    assert updated["pace"] == "packed"
    assert updated["interest_votes"] == {"博物馆": 2, "自然风景": 1}
    parks_and_museums = {
        category: Poi(id=category, name=label, city="广州", category=category,
                      longitude=longitude, latitude=23.0, coordinate_system="GCJ-02",
                      sources=[{"url": "https://example.test/poi", "checked_on": date(2026, 11, 18), "note": "测试"}])
        for category, label, longitude in (("park", "自然公园", 113.0), ("museum", "历史博物馆", 113.2))
    }
    assert _anchors([], parks_and_museums, 1, original["interest_votes"])[0].id == "park"
    assert _anchors([], parks_and_museums, 1, updated["interest_votes"])[0].id == "museum"


def test_specific_dietary_tags_survive_a_contradictory_legacy_record():
    assert PreferencePayload(dietary_restrictions=["无特殊要求"]).dietary_restrictions == ["无特殊要求"]
    prefs = preference(dietary_restrictions=[" 无特殊要求 ", "花生过敏", "花生过敏"])
    assert prefs.dietary_restrictions == ["花生过敏"]


def test_disjoint_group_hours_stop_generation_before_supply():
    class ForbiddenSupplier:
        def prepare(self, _):
            pytest.fail("Invalid group hours must not reach the data supplier")
    provider = _provider(None, bind_run=False, planner=None)
    provider.data_service = ForbiddenSupplier()
    ctx = context(preferences=[
        preference(available_until="2026-11-17 11:00"),
        preference(user_id="u2", available_from="2026-11-17 14:00"),
    ])
    with pytest.raises(PlanningRequirementsConflict, match="没有共同可参加的时段"):
        provider.generate(ctx)


def test_required_reviewed_ticket_gets_an_actionable_budget_conflict():
    stop = Poi(id="qa-paid", name="测试博物馆", city="广州", category="museum",
               aliases=["博物馆别名"], ticket_cny=120, ticket_checked_on=date(2026, 11, 18),
               sources=[{"url": "https://example.test/poi", "checked_on": date(2026, 11, 18), "note": "测试票价"}])
    data = bundle([stop])
    data.places[0].field_quality = {"ticket": "maintained"}
    provider = _provider(data, bind_run=False, planner=None, pois=[stop])
    ctx = context(preferences=[preference(must_visit=["博物馆别名"], budget=200),
                               preference(user_id="u2", budget=80)])
    with pytest.raises(PlanningRequirementsConflict, match=r"测试博物馆.*120.00.*80.00.*40.00"):
        provider.generate(ctx)


@pytest.mark.parametrize("cities, placeholder", [
    (("长白山", "延吉市"), True),
    (("长白山", "延吉市"), False),
    (("延吉市", "长白山"), True),
])
def test_changbaishan_coach_guidance_preserves_unverified_timing_and_cost(cities, placeholder):
    provider = _provider(None, bind_run=False, planner=None)
    ctx = context(trip=trip([CityStop(city=city, theme="联调") for city in cities]))
    transfer = {"id": "transfer", "type": "intercity_transport", "city": cities[1],
                "title": "跨城交通待选", "start_time": "08:00", "end_time": "09:00",
                "cost_status": "unknown", "description": "原交通提示"}
    days = []
    for day, city in enumerate(cities, start=1):
        nodes = [{"id": f"visit-{day}", "poi_id": f"poi-{day}", "type": "poi", "city": city,
                  "title": "可核对的景点", "start_time": "10:00", "end_time": "11:00", "description": ""}]
        if day == 2 and placeholder:
            nodes.insert(0, transfer)
        days.append({"day": day, "city": city, "theme": "联调", "nodes": nodes})
    plan = Plan(id="coach-test", trip_id=ctx.trip.id, version=1, name="接驳测试", score=80,
                estimated_cost_per_member=24, pace="balanced", summary="", days=days)

    provider._finish_draft(ctx, plan, None, None)
    provider._finish_draft(ctx, plan, None, None)

    if cities[0] == "长白山":
        assert len(plan.warnings) == 1
        assert "北景区游客集散中心和长白山站综合客运枢纽" in plan.warnings[0]
        assert "确认出行当日" in plan.warnings[0] and "https://cnq.changbaishan.gov.cn/" in plan.warnings[0]
        assert plan.budget_status == "undetermined"
    else:
        assert not plan.warnings
    assert plan.estimated_cost_per_member == 24
    if placeholder:
        node = plan.days[1].nodes[0]
        assert (node.start_time, node.end_time, node.estimated_cost, node.cost_status) == ("08:00", "09:00", 0, "unknown")
        assert ("旅游定制公交" in node.description) == (cities[0] == "长白山")


def test_trip_list_projects_published_and_failed_status_for_two_future_trips(monkeypatch):
    monkeypatch.setattr(business_service, "provider", TestPlanner())
    published, [(owner, _)] = room()
    failed = client.post("/api/trips", headers=owner, json={
        "title": "待修改的旅行", "start_date": "2099-01-01", "start_time": "09:00",
        "end_date": "2099-01-01", "end_time": "18:00", "cities": ["广州"],
    }).json()
    assert start(published, owner)["status"] == "completed"
    assert client.put(f"/api/trips/{failed['id']}/preferences/me", headers=owner, json={
        "budget": 500, "pace": "balanced", "submitted": True,
    }).status_code == 200

    class ConflictingPlanner(TestPlanner):
        def generate(self, _):
            raise PlanningRequirementsConflict("请调整可参加时间再生成")

    monkeypatch.setattr(business_service, "provider", ConflictingPlanner())
    assert start(failed, owner)["status"] == "failed"
    assert client.put(f"/api/trips/{failed['id']}/preferences/me", headers=owner, json={
        "budget": 600, "pace": "balanced", "submitted": True,
    }).status_code == 200
    response = client.get("/api/trips", headers=owner)
    assert response.status_code == 200
    entries = {trip["id"]: trip for trip in response.json()}
    assert entries[published["id"]]["published_version"] == 1
    assert entries[published["id"]]["latest_planning_status"] == "completed"
    assert entries[failed["id"]]["published_version"] is None
    assert entries[failed["id"]]["latest_planning_status"] == "failed"
