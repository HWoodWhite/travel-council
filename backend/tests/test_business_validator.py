import pytest
from pydantic import ValidationError

from app.schemas import CityStop, Member, Plan, PlanDay, PreferencePayload, TimelineNode, Trip
from app.schemas.validation import LegFacts, PlaceFacts, ValidationFacts
from app.schemas.plan import PlanTransfer, TransferOption
from app.validators import validate_plan


@pytest.fixture
def sample():
    trip = Trip(id="t", title="测试", start_date="2099-01-01", end_date="2099-01-01",
                start_time="09:00", end_time="18:00", days=1, status="reviewing",
                cities=[CityStop(city="广州", theme="文化")], members=[Member(id="m", nickname="成员")])
    plan = Plan(id="p", trip_id="t", version=1, name="测试", score=80, estimated_cost_per_member=100,
                pace="balanced", summary="测试", days=[PlanDay(day=1, city="广州", theme="文化", nodes=[
                    TimelineNode(id="a", poi_id="museum", type="poi", city="广州", title="博物馆", start_time="10:00", end_time="11:00", estimated_cost=50, description="参观"),
                    TimelineNode(id="b", poi_id="park", type="poi", city="广州", title="公园", start_time="12:00", end_time="13:00", estimated_cost=50, description="参观"),
                ])])
    prefs = [PreferencePayload(budget=100, pace="balanced", must_visit=["museum"], walking_limit_minutes=30,
                               available_from="2099-01-01 09:00", available_until="2099-01-01 18:00", submitted=True)]
    facts = ValidationFacts(places={p: PlaceFacts(opening_hours={"2099-01-01": [("09:00", "17:00")]}) for p in ["museum", "park"]},
                            legs={"a->b": LegFacts(duration_minutes=30, walking_minutes=20)},
                            node_walking_minutes={"a": 5, "b": 5})
    return trip, plan, prefs, facts


def codes(sample):
    trip, plan, prefs, facts = sample
    return {i.code for i in validate_plan(plan, trip, prefs, facts)}


def test_valid_full_context(sample):
    assert codes(sample) == set()


@pytest.mark.parametrize("selected,durations,blocked", [
    (None, [70, 80, 90], True),
    (None, [None, None, None], False),
    (None, [30, 80, 90], False),
    ("walking", [70, 30, 20], True),
    ("transit", [70, 30, 90], False),
])
def test_online_transfer_estimates_constrain_schedule(sample, selected, durations, blocked):
    trip, plan, prefs, facts = sample
    facts.legs.clear()  # Online estimates are not verified catalog leg facts.
    plan.days[0].transfers = [PlanTransfer(
        from_node_id="a", to_node_id="b", from_title="博物馆", to_title="公园",
        departure_time="10:00", selected_mode=selected,  # Cannot override the node end.
        options=[TransferOption(mode=mode, duration_minutes=duration)
                 for mode, duration in zip(("walking", "transit", "driving"), durations)],
    )]
    issues = validate_plan(plan, trip, prefs, facts)
    assert any(i.code == "insufficient_transfer_time" and i.severity == "error"
               for i in issues) == blocked


def test_online_transfer_cannot_use_time_reserved_for_rest(sample):
    trip, plan, prefs, facts = sample
    facts.legs.clear()
    plan.days[0].nodes.insert(1, TimelineNode(
        id="rest", type="rest", city="广州", title="休息", start_time="11:00",
        end_time="11:50", estimated_cost=0, description="休息"))
    plan.days[0].transfers = [PlanTransfer(
        from_node_id="a", to_node_id="b", from_title="博物馆", to_title="公园",
        departure_time="11:00", selected_mode="transit",
        options=[TransferOption(mode="transit", duration_minutes=20)],
    )]
    assert "insufficient_transfer_time" in codes(sample)


def test_available_online_duration_and_walking_do_not_claim_missing_transport(sample):
    trip, plan, prefs, facts = sample
    facts.legs.clear()
    plan.days[0].transfers = [PlanTransfer(
        from_node_id="a", to_node_id="b", from_title="博物馆", to_title="公园",
        departure_time="11:00", selected_mode="walking",
        options=[TransferOption(mode="walking", duration_minutes=4, walking_minutes=4,
                                reference_cost_per_member_cny=0)],
    )]
    assert "transport_unverified" not in codes(sample)
    plan.days[0].transfers[0].options[0].walking_minutes = 40
    assert "walking_limit_exceeded" in codes(sample)


def test_separate_walking_legs_are_not_added_together(sample):
    _, plan, prefs, facts = sample
    prefs[0].walking_limit_minutes = 20
    plan.days[0].nodes.append(plan.days[0].nodes[1].model_copy(update={
        "id": "c", "title": "第三站", "poi_id": "third", "start_time": "14:00", "end_time": "15:00",
        "estimated_cost": 0,
    }))
    facts.legs = {edge: LegFacts(duration_minutes=15, walking_minutes=15, max_continuous_walking_minutes=15)
                  for edge in ("a->b", "b->c")}
    assert "walking_limit_exceeded" not in codes(sample)


def test_walking_after_rest_cannot_bypass_the_limit(sample):
    trip, plan, prefs, facts = sample
    prefs[0].walking_limit_minutes = 20
    facts.legs.clear()
    plan.days[0].nodes.insert(1, TimelineNode(
        id="rest", type="rest", city="广州", title="休息", start_time="11:00", end_time="11:15", description="休息"))
    plan.days[0].transfers = [PlanTransfer(
        from_node_id="a", to_node_id="b", from_title="博物馆", to_title="公园",
        departure_time="11:15", selected_mode="walking", options=[TransferOption(mode="walking", duration_minutes=35)],
    )]
    issues = validate_plan(plan, trip, prefs, facts)
    assert any(i.code == "walking_limit_exceeded" and i.node_id == "b" for i in issues)


@pytest.mark.parametrize("longest,expected", [(15, set()), (21, {"walking_limit_exceeded"}), (None, {"walking_unverified"})])
def test_public_transit_uses_continuous_walking_not_the_total(sample, longest, expected):
    _, plan, prefs, facts = sample
    prefs[0].walking_limit_minutes = 20
    facts.legs.clear()
    plan.days[0].transfers = [PlanTransfer(
        from_node_id="a", to_node_id="b", from_title="博物馆", to_title="公园",
        departure_time="11:00", selected_mode="transit", options=[TransferOption(
            mode="transit", duration_minutes=50, walking_minutes=30, max_continuous_walking_minutes=longest)],
    )]
    assert codes(sample) == expected


@pytest.mark.parametrize("warning", ["待核实｜费用待核实：2 个节点无价格依据",
                                     "门票价格未知", "缺少可靠的交通费用", "cost_unverified"])
def test_unverified_costs_never_become_a_verified_budget(sample, warning):
    trip, plan, prefs, facts = sample
    plan.warnings = [warning, warning, "营业时间尚未核实"]
    before = plan.estimated_cost_per_member
    data = plan.model_dump()
    assert data["cost_status"] == "unverified"
    assert data["budget_status"] == "undetermined"
    assert data["cost_warnings"] == [warning]
    issues = validate_plan(plan, trip, prefs, facts)
    assert any(i.code == "cost_unverified" and i.severity == "warning" for i in issues)
    assert plan.estimated_cost_per_member == before
    # A warning cannot erase an existing budget error.
    prefs[0].budget = 99
    assert {"cost_unverified", "budget_exceeded"} <= codes(sample)


def test_zero_or_missing_warning_does_not_prove_cost_completeness(sample):
    plan = sample[1]
    plan.estimated_cost_per_member = 0
    plan.warnings = ["营业时间尚未核实", "门票免费"]
    assert plan.cost_status == "not_assessed"
    assert plan.budget_status == "not_assessed"
    assert plan.cost_warnings == []


def test_cost_status_is_recomputed_on_load_and_cannot_be_spoofed(sample):
    plan = sample[1]
    plan.warnings = ["部分费用待核实"]
    raw = plan.model_dump()
    raw.update(cost_status="verified", budget_status="within_budget", cost_warnings=[])
    loaded = Plan.model_validate(raw)
    assert loaded.cost_status == "unverified"
    assert loaded.budget_status == "undetermined"
    assert Plan.model_validate_json(loaded.model_dump_json()).cost_warnings == ["部分费用待核实"]
    loaded.warnings = []
    assert loaded.cost_status == "not_assessed"


@pytest.mark.parametrize("time", ["oops", "24:00", "12:60", "9:00", "12:00:00"])
def test_bad_time_returns_issue_not_exception(sample, time):
    sample[1].days[0].nodes[0].start_time = time
    assert "invalid_time_format" in codes(sample)


def test_budget_must_visit_avoid_and_availability(sample):
    prefs = sample[2][0]
    prefs.budget, prefs.must_visit, prefs.avoid = 99, ["missing-place"], ["museum"]
    prefs.available_until = "2099-01-01 12:30"
    assert {"budget_exceeded", "missing_required_place", "avoided_place", "outside_member_window"} <= codes(sample)


def test_verified_opening_hours_transfer_and_walking(sample):
    sample[3].places["museum"].opening_hours["2099-01-01"] = []
    sample[3].legs["a->b"] = LegFacts(duration_minutes=90, walking_minutes=40, max_continuous_walking_minutes=40)
    assert {"outside_opening_hours", "insufficient_transfer_time", "walking_limit_exceeded"} <= codes(sample)


def test_missing_facts_are_warnings(sample):
    trip, plan, prefs, _ = sample
    issues = validate_plan(plan, trip, prefs)
    assert {i.code for i in issues} == {"opening_hours_unverified", "transport_unverified", "walking_unverified"}
    assert all(i.severity == "warning" for i in issues)


def test_day_overlap_cost_and_trip_window(sample):
    trip, plan, _, _ = sample
    plan.days[0].day = 2
    plan.days[0].nodes[1].start_time = "10:30"
    plan.days[0].nodes[1].id = "a"
    plan.days[0].nodes[0].estimated_cost = -1
    assert {"invalid_days", "trip_days_mismatch", "schedule_overlap", "duplicate_node_id", "negative_cost", "outside_trip_window"} <= codes(sample)


def test_nonfinite_cost_and_invalid_member_time_rejected():
    with pytest.raises(ValidationError):
        PreferencePayload(budget=float("inf"))
    with pytest.raises(ValidationError):
        PreferencePayload(available_from="2099-01-01 19:00", available_until="2099-01-01 18:00")
    with pytest.raises(ValidationError):
        PreferencePayload(available_from="2099-01-01T09:00+08:00")


def test_total_must_cover_node_costs_and_cities_must_match(sample):
    sample[1].estimated_cost_per_member = 50
    sample[1].days[0].nodes[0].city = "深圳"
    assert {"underestimated_cost", "city_outside_trip"} <= codes(sample)
