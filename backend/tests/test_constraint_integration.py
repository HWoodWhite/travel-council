"""B supply/planning + C publication/strict validator integration regressions.

Uses the real A data service, real B deterministic provider and C business layer
with a small synthetic catalog in a dedicated SQLite file. No model/map network.
"""
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.repositories.business_store import BusinessStore
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import CityStop, FeedbackPayload, Member, PreferencePayload, Trip
from app.schemas.business import ConfirmDecision, ConfirmPlan, ConsensusRequest, ManualPlanUpdate, RunRequest
from app.schemas.catalog import CatalogImport, Poi
from app.services.b_planning_provider import BPlanningProvider, DeterministicPlanner
from app.services.business_service import BusinessError, BusinessService
from app.services.catalog_service import CatalogService


@pytest.fixture
def service(tmp_path):
    repo = SQLiteRepository(tmp_path / "constraints.db")
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    evidence = [{"url": "https://example.com/synthetic-test-catalog", "checked_on": today,
                 "note": "仅供集成回归使用的合成数据，不是真实旅游事实"}]
    CatalogRepository(repo).import_catalog(CatalogImport(pois=[
        Poi(id="gz-yuexiu", name="越秀公园", city="广州", category="park",
            ticket_cny=0, ticket_checked_on=today, sources=evidence),
        Poi(id="gz-huanghuagang", name="黄花岗公园", city="广州", category="park",
            ticket_cny=0, ticket_checked_on=today, sources=evidence),
        Poi(id="gz-chen-clan", name="陈家祠", city="广州", category="museum",
            ticket_cny=10, ticket_checked_on=today, sources=evidence),
    ]))
    result = BusinessService(BusinessStore(repo), BPlanningProvider(
        planner=DeterministicPlanner(), bind_run=True, repository=repo),
        CatalogService(repo).facts_for_plan)
    yield result
    repo.connection.close()


def create_room(service, *preferences):
    people = [service.repo.create_user("user-" + uuid4().hex, "integration-" + uuid4().hex)
              for _ in preferences]
    day = datetime.now(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=3)
    trip = Trip(
        id="trip-" + uuid4().hex, title="结构化取舍联调", start_date=day.isoformat(),
        end_date=day.isoformat(), start_time="09:00", end_time="18:00", days=1,
        status="collecting", organizer_id=people[0].id,
        cities=[CityStop(city="广州", theme="文化")],
        members=[Member(id=p.id, nickname="发起人" if i == 0 else "成员",
                        role="organizer" if i == 0 else "member", submitted=True)
                 for i, p in enumerate(people)],
    )
    service.repo.save_trip(trip)
    for i, (person, fields) in enumerate(zip(people, preferences)):
        service.repo.add_membership(trip.id, person.id, "organizer" if i == 0 else "member")
        service.repo.save_preference(trip.id, person.id, PreferencePayload(
            **{"budget": 300, "pace": "balanced", "submitted": True, **fields}))
    return trip, people


def generate(service, trip, owner):
    run = service.start_run(trip.id, owner, RunRequest(request_id=uuid4().hex))
    service.execute_run(trip.id, run.id)
    return service.get_run(trip.id, run.id, owner)


def submit_choice(service, trip, owner, decision, selected, expected_revision=None):
    run = service.submit_consensus(trip.id, decision.id, owner, ConsensusRequest(
        request_id=uuid4().hex, expected_revision=decision.revision if expected_revision is None else expected_revision,
        content="小队共同决定采用所选方案，其他预算和时间要求不变。",
        selected_option_index=selected,
    ))
    service.execute_run(trip.id, run.id)
    assert service.get_run(trip.id, run.id, owner).status == "completed"
    return next(d for d in service.get_decisions(trip.id, owner) if d.id == decision.id)


def confirm_choice(service, trip, owner, decision):
    return service.confirm_decision(trip.id, decision.id, owner, ConfirmDecision(
        expected_revision=decision.revision, acknowledged=True))


def confirm_and_edit(service, trip, people):
    current = service.get_plan(trip.id, people[0])
    for person in people:
        service.submit_feedback(trip.id, person, FeedbackPayload(plan_id=current.plan.id, decision="accept"))
    preview = service.get_confirmation_preview(trip.id, people[0])
    service.confirm_plan(trip.id, people[0], ConfirmPlan(
        plan_id=current.plan.id, expected_manual_revision=0,
        acknowledged_warnings=True, warnings_token=preview.warnings_token))
    changed = current.plan.model_copy(deep=True)
    changed.name += "（人工核对）"
    response = service.update_manual_plan(trip.id, people[0], ManualPlanUpdate(
        plan_id=changed.id, expected_manual_revision=0, plan=changed))
    assert response["manual_revision"] == 1 and response["plan"].version == 1
    return response["plan"]


def test_ambiguous_required_place_selection_publishes_and_remains_editable(service):
    trip, people = create_room(service, {"must_visit": ["公园"]})
    original = service.repo.get_preference(trip.id, people[0].id).model_dump()
    first = generate(service, trip, people[0])
    assert first.status == "waiting_for_organizer"
    question = service.get_decisions(trip.id, people[0])[0]
    assert question.kind == "place_selection"
    selected = next(i for i, effect in enumerate(question.option_effects)
                    if effect.replace_must_visit == {"公园": "gz-yuexiu"})
    interpreted = submit_choice(service, trip, people[0], question, selected)
    assert "确认后生效" in interpreted.interpretation
    confirm_choice(service, trip, people[0], interpreted)
    resumed = generate(service, trip, people[0])
    assert resumed.status == "completed", resumed
    assert not [issue for issue in resumed.validation_issues if issue.severity == "error"]
    plan = service.get_plan(trip.id, people[0]).plan
    assert "gz-yuexiu" in {node.poi_id for day in plan.days for node in day.nodes}
    assert service.repo.get_preference(trip.id, people[0].id).model_dump() == original
    snapshot = service.store.get_input_snapshot(trip.id, resumed.id)
    assert snapshot["preferences"][0]["must_visit"] == ["公园"]
    assert snapshot["decisions"][0]["selected_option_index"] == selected
    confirm_and_edit(service, trip, people)
    assert service.repo.get_preference(trip.id, people[0].id).model_dump() == original


@pytest.mark.parametrize("selected", [0, 1])
def test_hard_conflict_both_explicit_tradeoffs_publish_without_changing_originals(service, selected):
    trip, people = create_room(service, {"must_visit": ["陈家祠"]}, {"avoid": ["陈家祠"]})
    originals = [service.repo.get_preference(trip.id, person.id).model_dump() for person in people]
    first = generate(service, trip, people[0])
    assert first.status == "waiting_for_organizer" and first.retry_count == 0
    question = service.get_decisions(trip.id, people[0])[0]
    assert question.kind == "hard_conflict"
    interpreted = submit_choice(service, trip, people[0], question, selected)
    confirm_choice(service, trip, people[0], interpreted)
    resumed = generate(service, trip, people[0])
    assert resumed.status == "completed", resumed
    plan = service.get_plan(trip.id, people[0]).plan
    contains = "gz-chen-clan" in {node.poi_id for day in plan.days for node in day.nodes}
    assert contains == (selected == 0)
    assert [service.repo.get_preference(trip.id, p.id).model_dump() for p in people] == originals
    snapshot = service.store.get_input_snapshot(trip.id, resumed.id)
    assert snapshot["preferences"][0]["must_visit"] == ["陈家祠"]
    assert snapshot["preferences"][1]["avoid"] == ["陈家祠"]
    confirm_and_edit(service, trip, people)


def test_absent_selection_and_stale_revision_cannot_apply_a_tradeoff(service):
    trip, people = create_room(service, {"must_visit": ["公园"]})
    generate(service, trip, people[0])
    question = service.get_decisions(trip.id, people[0])[0]
    with pytest.raises(BusinessError) as missing:
        submit_choice(service, trip, people[0], question, None)
    assert missing.value.status == 422 and missing.value.detail["code"] == "option_required"
    first = submit_choice(service, trip, people[0], question, 0)
    latest = submit_choice(service, trip, people[0], first, 1)
    with pytest.raises(BusinessError) as stale:
        confirm_choice(service, trip, people[0], first)
    assert stale.value.status == 409 and stale.value.detail["code"] == "stale_decision"
    with pytest.raises(BusinessError) as blocked:
        generate(service, trip, people[0])
    assert blocked.value.detail["code"] == "decisions_pending"
    assert service.repo.get_preference(trip.id, people[0].id).must_visit == ["公园"]
    confirm_choice(service, trip, people[0], latest)
    assert generate(service, trip, people[0]).status == "completed"


def test_selected_place_tradeoff_does_not_bypass_manual_budget_validation(service):
    trip, people = create_room(service, {"must_visit": ["公园"], "budget": 300})
    generate(service, trip, people[0])
    decision = service.get_decisions(trip.id, people[0])[0]
    decision = submit_choice(service, trip, people[0], decision, 0)
    confirm_choice(service, trip, people[0], decision)
    assert generate(service, trip, people[0]).status == "completed"
    plan = confirm_and_edit(service, trip, people)
    candidate = plan.model_copy(deep=True)
    candidate.estimated_cost_per_member = 1000
    with pytest.raises(BusinessError) as error:
        service.update_manual_plan(trip.id, people[0], ManualPlanUpdate(
            plan_id=plan.id, expected_manual_revision=1, plan=candidate))
    assert error.value.status == 422
    assert "budget_exceeded" in {issue["code"] for issue in error.value.detail["issues"]}
    saved = service.get_plan(trip.id, people[0])
    assert saved.manual_revision == 1 and saved.plan.estimated_cost_per_member == plan.estimated_cost_per_member
