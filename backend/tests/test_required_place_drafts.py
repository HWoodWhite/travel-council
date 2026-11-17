"""Missing required places remain honest drafts, never invented catalog facts.

All repositories are in-memory; online acquisition is stubbed at the A port.
"""
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.repositories.catalog_repository import CatalogRepository
from app.repositories.business_store import BusinessStore
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import CityStop, Member, Plan, Trip
from app.schemas.business import ConfirmDecision, ConfirmPlan, ConsensusRequest, DecisionQuestion, DecisionRecord, ManualPlanUpdate, RunRequest
from app.schemas.catalog import CatalogImport, Evidence, Poi
from app.schemas.preference import PreferencePayload, PreferenceRecord
from app.services.amap_catalog import MapDataError
from app.services.b_llm_client import PlannerError
from app.services.b_planning_provider import BPlanningProvider, DeterministicPlanner
from app.services.catalog_service import CatalogService
from app.services.business_service import BusinessService
from app.services.decision_constraints import effective_preferences
from app.services.map_data_service import MapDataService
from app.services.planning_port import PlanningInput
from app.schemas.validation import ValidationFacts
from app.validators.business_validator import normalize_plan_costs, validate_plan


def place(name="东方明珠广播电视塔", poi_id="mct:oriental-pearl", **changes):
    return Poi(id=poi_id, name=name, city="上海", sources=[Evidence(
        url="https://example.com/test-fixture", checked_on=date(2026, 11, 17),
        note="Isolated test fixture; not evidence about the real place")], **changes)


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.delenv("AMAP_WEB_SERVICE_KEY", raising=False)
    monkeypatch.delenv("B_PLANNER_ALLOW_ONLINE", raising=False)
    repo = SQLiteRepository(":memory:")
    catalog = CatalogRepository(repo)
    catalog.import_catalog(CatalogImport(pois=[place()]))
    trip = Trip(id="shanghai-regression", title="上海之旅", start_date="2026-12-20",
                start_time="09:00", end_date="2026-12-22", end_time="18:00", days=3,
                status="planning", cities=[CityStop(city="上海", theme="")],
                members=[Member(id="u1", nickname="甲", submitted=True)])
    pref = PreferenceRecord(trip_id=trip.id, user_id="u1", updated_at=datetime(2026, 11, 17),
        budget=3000, pace="balanced", walking_limit_minutes=120,
        must_visit=["东方明珠", "上海迪士尼"], submitted=True)
    context = PlanningInput(trip=trip, target_version=1, preferences=[pref],
                            previous_plan=None, feedback=[], decisions=[])
    provider = BPlanningProvider(repository=repo, bind_run=False)
    yield provider, context, catalog
    repo.connection.close()


def confirm(question, selected=0, status="confirmed"):
    return DecisionRecord(id="test-decision", **question.model_dump(), status=status,
                          selected_option_index=selected, revision=1)


def assert_no_errors(provider, context, plan):
    effective = effective_preferences(context.preferences, context.decisions, context.target_version)
    facts = CatalogService(provider.repository).facts_for_plan(context.trip, plan)
    issues = validate_plan(plan, context.trip, effective, facts)
    assert not [issue for issue in issues if issue.severity == "error"]
    return {issue.code for issue in issues}


def test_shanghai_single_candidate_confirm_then_preserves_disney_as_draft(setup):
    provider, context, catalog = setup
    original = context.preferences[0].model_dump()
    questions = provider.generate(context)
    assert len(questions) == 1 and len(questions[0].options) == 1
    assert "东方明珠广播电视塔" in questions[0].options[0]
    context.decisions = [confirm(questions[0])]
    plan = provider.generate(context)
    assert isinstance(plan, Plan)
    nodes = [n for d in plan.days for n in d.nodes]
    assert any(n.poi_id == "mct:oriental-pearl" for n in nodes)
    disney = next(n for n in nodes if n.title == "上海迪士尼")
    assert disney.poi_id is None and disney.location_status == "unverified"
    assert "待核实" in disney.description and "草稿" in disney.description
    assert disney.estimated_cost == 0 and plan.cost_status == "unverified"
    codes = assert_no_errors(provider, context, plan)
    assert {"location_unverified", "cost_unverified", "walking_unverified",
            "opening_hours_unverified", "transport_unverified"} <= codes
    assert context.preferences[0].model_dump() == original
    assert not catalog.list_pois("上海", keyword="迪士尼")
    repaired = provider.repair(context, plan, [])
    assert any(n.title == "上海迪士尼" and not n.poi_id for d in repaired.days for n in d.nodes)
    assert_no_errors(provider, context, repaired)


def test_single_candidate_is_not_chosen_before_explicit_confirmation(setup):
    provider, context, _ = setup
    question = provider.generate(context)[0]
    context.decisions = [confirm(question, status="interpreted")]
    assert isinstance(provider.generate(context), list)


def test_shanghai_task_publishes_v1_after_real_decision_interpretation_and_confirmation(setup):
    provider, context, _ = setup
    repo = provider.repository
    user = repo.create_user("u1", "isolated:shanghai-test")
    trip = context.trip.model_copy(update={"organizer_id": user.id, "status": "collecting"})
    repo.save_trip(trip)
    repo.add_membership(trip.id, user.id, "organizer")
    repo.save_preference(trip.id, user.id, PreferencePayload.model_validate(
        context.preferences[0].model_dump()))
    provider.bind_run = True
    service = BusinessService(BusinessStore(repo), provider,
                              CatalogService(repo).facts_for_plan)
    first = service.start_run(trip.id, user, RunRequest(request_id="shanghai-first", expected_version=0))
    service.execute_run(trip.id, first.id)
    assert service.get_run(trip.id, first.id, user).status == "waiting_for_organizer"
    question = service.get_decisions(trip.id, user)[0]
    assert len(question.options) == 1
    interpretation = service.submit_consensus(trip.id, question.id, user, ConsensusRequest(
        request_id="shanghai-consensus", expected_revision=question.revision,
        content="确认东方明珠广播电视塔", selected_option_index=0))
    service.execute_run(trip.id, interpretation.id)
    question = service.get_decisions(trip.id, user)[0]
    assert question.status == "interpreted"
    service.confirm_decision(trip.id, question.id, user, ConfirmDecision(
        expected_revision=question.revision, acknowledged=True))
    second = service.start_run(trip.id, user, RunRequest(request_id="shanghai-second", expected_version=0))
    service.execute_run(trip.id, second.id)
    run = service.get_run(trip.id, second.id, user)
    assert run.status == "completed" and run.retry_count == 0
    plan = service.get_plan(trip.id, user).plan
    assert any(n.title == "上海迪士尼" and n.location_status == "unverified"
               for day in plan.days for n in day.nodes)
    assert service.list_versions(trip.id, user)["versions"] == [{"plan_id": trip.id + "-v1", "version": 1}]
    preview = service.get_confirmation_preview(trip.id, user)
    assert preview.requires_warning_acknowledgement and preview.cost_status == "unverified"
    service.confirm_plan(trip.id, user, ConfirmPlan(plan_id=plan.id, direct_lock=True,
        acknowledged=True, acknowledged_warnings=True, warnings_token=preview.warnings_token))
    edited = plan.model_copy(deep=True)
    disney = next(n for d in edited.days for n in d.nodes if n.title == "上海迪士尼")
    disney.estimated_cost = 500
    # A manual client may send a false status; the server must ignore it.
    for day in edited.days:
        for node in day.nodes:
            node.cost_status = "verified"
    edited.warnings = []
    edited.estimated_cost_per_member = 500
    updated = service.update_manual_plan(trip.id, user, ManualPlanUpdate(
        plan_id=plan.id, expected_manual_revision=0, plan=edited))
    saved = updated["plan"]
    saved_disney = next(n for d in saved.days for n in d.nodes if n.id == disney.id)
    assert saved_disney.estimated_cost == 500 and saved_disney.cost_status == "estimated"
    assert saved.estimated_cost_per_member == 500 and saved.cost_status == "unverified"
    assert any(i.node_id == disney.id and "估算且已计入" in i.message
               for i in updated["validation_issues"])


def test_all_required_places_absent_can_still_form_a_labeled_draft(setup):
    provider, context, _ = setup
    context.preferences[0].must_visit = ["上海迪士尼"]
    plan = provider.generate(context)
    assert any(n.title == "上海迪士尼" and n.poi_id is None for d in plan.days for n in d.nodes)
    assert_no_errors(provider, context, plan)
    assert plan.cost_status == "unverified" and plan.budget_status == "undetermined"


def test_city_without_any_local_catalog_can_retain_required_place(setup):
    provider, context, _ = setup
    context.trip.cities = [CityStop(city="杭州", theme="")]
    context.preferences[0].must_visit = ["杭州自选地点"]
    plan = provider.generate(context)
    assert [n.title for d in plan.days for n in d.nodes if n.type == "poi" and n.poi_id is None] == ["杭州自选地点"]
    assert [n.title for n in plan.days[-1].nodes] == ["自由活动"]
    assert_no_errors(provider, context, plan)


def test_removing_required_draft_node_still_fails_validation(setup):
    provider, context, _ = setup
    context.preferences[0].must_visit = ["上海迪士尼"]
    plan = provider.generate(context)
    for day in plan.days:
        day.nodes = [n for n in day.nodes if n.title != "上海迪士尼"]
    assert "missing_required_place" in {i.code for i in validate_plan(plan, context.trip, context.preferences)}


def test_model_cannot_invent_unrequested_custom_poi_or_price(setup):
    provider, context, _ = setup
    context.preferences[0].must_visit = ["上海迪士尼"]

    class InventedPlanner(DeterministicPlanner):
        def plan(self, spec):
            raw = super().plan(spec)
            node = next(n for d in raw["days"] for n in d["nodes"] if not n["poi_id"])
            node["title"] = "模型凭空添加的地点"
            return raw

    provider.planner = InventedPlanner()
    with pytest.raises(PlannerError, match="未提供的自定义地点"):
        provider.generate(context)

    class PricedPlanner(DeterministicPlanner):
        def plan(self, spec):
            raw = super().plan(spec)
            for d in raw["days"]:
                for node in d["nodes"]:
                    if not node["poi_id"]:
                        node["estimated_cost"] = 999
            return raw

    provider.planner = PricedPlanner()
    plan = provider.generate(context)
    assert all(n.estimated_cost == 0 for d in plan.days for n in d.nodes if not n.poi_id)
    assert plan.cost_status == "unverified"


def test_pending_place_cannot_be_hidden_as_rest_or_claimed_free(setup):
    provider, context, _ = setup
    context.preferences[0].must_visit = ["上海迪士尼"]

    class RelabelledPlanner(DeterministicPlanner):
        def plan(self, spec):
            raw = super().plan(spec)
            for day in raw["days"]:
                for node in day["nodes"]:
                    if node["title"] == "上海迪士尼":
                        node.update(type="rest", description="Verified available and free",
                                    cost_status="verified")
            return raw

    provider.planner = RelabelledPlanner()
    plan = provider.generate(context)
    disney = next(n for d in plan.days for n in d.nodes if n.title == "上海迪士尼")
    assert disney.type == "poi" and disney.location_status == "unverified"
    assert disney.cost_status == "unknown" and "待核实" in disney.description
    assert "Verified" not in disney.description
    # A manual client also cannot satisfy a mandatory visit using a rest title.
    for day in plan.days:
        for node in day.nodes:
            if node.title == "上海迪士尼":
                node.type = "rest"
    assert "missing_required_place" in {i.code for i in validate_plan(plan, context.trip, context.preferences)}


def test_node_cost_verification_only_comes_from_matching_trusted_quotes(setup):
    provider, context, _ = setup
    context.preferences[0].must_visit = ["上海迪士尼"]
    plan = provider.generate(context)
    quoted = next(n for d in plan.days for n in d.nodes if n.poi_id)
    unknown = next(n for d in plan.days for n in d.nodes if not n.poi_id)
    quoted.cost_status = unknown.cost_status = "verified"
    normalize_plan_costs(plan, ValidationFacts())
    assert quoted.cost_status == unknown.cost_status == "unknown"
    normalize_plan_costs(plan, ValidationFacts(node_ticket_cny={quoted.id: 0, unknown.id: 0}))
    assert quoted.cost_status == "verified" and unknown.cost_status == "unknown"
    quoted.estimated_cost = 50
    normalize_plan_costs(plan, ValidationFacts(node_ticket_cny={quoted.id: 0}))
    assert quoted.cost_status == "estimated"


@pytest.mark.parametrize("status", ["pending", "interpreted", "confirmed"])
def test_missing_place_city_is_not_guessed_in_multi_city_trip(setup, status):
    provider, context, _ = setup
    context.trip.cities = [CityStop(city="广州", theme=""), CityStop(city="上海", theme="")]
    context.preferences[0].must_visit = ["未知测试公园"]
    question = provider.generate(context)[0]
    assert len(question.options) == 2
    context.decisions = [confirm(question, selected=1, status=status)]
    result = provider.generate(context)
    if status != "confirmed":
        assert isinstance(result, list)
    else:
        assert isinstance(result, Plan)
        nodes = [n for d in result.days for n in d.nodes if n.title == "未知测试公园"]
        assert nodes and all(n.city == "上海" for n in nodes)
        assert_no_errors(provider, context, result)


def test_single_option_is_limited_to_place_confirmation():
    with pytest.raises(ValidationError):
        DecisionQuestion(question="普通讨论", options=["单项"])
    assert DecisionQuestion(kind="place_selection", question="确认地点", options=["具体地点"])


def test_online_lookup_requires_both_opt_in_and_key(setup, monkeypatch):
    provider, context, _ = setup
    assert provider._build_request(context).allow_online is False
    monkeypatch.setenv("B_PLANNER_ALLOW_ONLINE", "1")
    assert provider._build_request(context).allow_online is False
    monkeypatch.setenv("AMAP_WEB_SERVICE_KEY", "not-a-real-key")
    assert provider._build_request(context).allow_online is True


@pytest.mark.parametrize("online_fails", [False, True])
def test_configured_online_lookup_uses_existing_a_port_and_can_fall_back(setup, monkeypatch, online_fails):
    provider, context, catalog = setup
    # Keep this test scoped to the missing required Disney lookup. The other
    # local candidate is complete; local-ID enrichment has separate regressions.
    origin = catalog.get_poi("mct:oriental-pearl")
    catalog.import_catalog(CatalogImport(pois=[origin.model_copy(update={
        "longitude": 121.50, "latitude": 31.24, "coordinate_system": "GCJ-02"})]))
    context.preferences[0].must_visit = ["上海迪士尼"]
    monkeypatch.setenv("B_PLANNER_ALLOW_ONLINE", "1")
    monkeypatch.setenv("AMAP_WEB_SERVICE_KEY", "not-a-real-key")
    calls = []
    client = SimpleNamespace(request_count=0, _max_requests=12, _initial_max_requests=12)
    monkeypatch.setattr(MapDataService, "_client", lambda self: client)

    def search(self, city, keyword, **kwargs):
        calls.append((city, keyword))
        if online_fails:
            raise MapDataError("stub offline", code="network_error", retryable=True)
        found = place("上海迪士尼", "test:disney", longitude=121.66, latitude=31.14,
                      coordinate_system="GCJ-02")
        self.catalog.import_catalog(CatalogImport(pois=[found]))
        return [found]

    monkeypatch.setattr(MapDataService, "search", search)
    monkeypatch.setattr(MapDataService, "nearby", lambda *args, **kwargs: {"items": []})
    def unverified_route(*args, **kwargs):
        raise MapDataError("Stub route has no evidence", code="offline_route_missing")
    monkeypatch.setattr(MapDataService, "route", unverified_route)
    plan = provider.generate(context)
    assert ("上海", "上海迪士尼") in calls
    disney = next(n for d in plan.days for n in d.nodes if n.title == "上海迪士尼")
    assert (disney.poi_id is None) == online_fails
    assert_no_errors(provider, context, plan)
    if online_fails:
        assert any("在线地点查询暂不可用" in w for w in plan.warnings)
    else:
        assert catalog.get_poi("test:disney") is not None
