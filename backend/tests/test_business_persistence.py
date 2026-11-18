from uuid import uuid4

import pytest

from app.repositories.business_store import BusinessStore
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import CityStop, FeedbackPayload, Member, Trip
from app.schemas.business import ConfirmPlan, ManualPlanUpdate, RunRequest
from app.services.business_service import BusinessService
from test_business_api import TestPlanner


def make_service(monkeypatch, path):
    monkeypatch.setenv("TRAVEL_COUNCIL_DB_PATH", str(path))
    repo = SQLiteRepository()
    return BusinessService(BusinessStore(repo), TestPlanner())


def create_trip(service):
    repo = service.repo
    user = repo.create_user("owner", "persistence-test")
    trip = Trip(id="persistent-trip", title="持久化", start_date="2099-01-01", start_time="09:00",
                end_date="2099-01-01", end_time="18:00", days=1, status="collecting", organizer_id=user.id,
                cities=[CityStop(city="广州", theme="休闲")], members=[Member(id=user.id, nickname="我", role="organizer")])
    repo.save_trip(trip)
    repo.add_membership(trip.id, user.id, "organizer")
    return trip, user


def test_plan_feedback_confirmation_manual_history_survive_reopen(tmp_path, monkeypatch):
    path = tmp_path / "persist.db"
    service = make_service(monkeypatch, path)
    trip, user = create_trip(service)
    payload = RunRequest(request_id=str(uuid4()), force=True, expected_member_submissions={user.id: False})
    run = service.start_run(trip.id, user, payload)
    service.execute_run(trip.id, run.id)
    plan = service.get_plan(trip.id, user).plan
    service.submit_feedback(trip.id, user, FeedbackPayload(plan_id=plan.id, decision="accept"))
    preview = service.get_confirmation_preview(trip.id, user)
    service.confirm_plan(trip.id, user, ConfirmPlan(
        plan_id=plan.id, acknowledged_warnings=True, warnings_token=preview.warnings_token))
    edited = plan.model_copy(deep=True)
    edited.days[0].nodes[0].end_time = "11:30"
    service.update_manual_plan(trip.id, user, ManualPlanUpdate(plan_id=plan.id, expected_manual_revision=0, plan=edited))
    service.repo.connection.close()

    reopened = make_service(monkeypatch, path)
    try:
        response = reopened.get_plan(trip.id, user)
        assert response.manual_revision == 1
        assert response.plan.days[0].nodes[0].end_time == "11:30"
        assert reopened.get_feedback(trip.id, user, own=True).decision == "accept"
        assert reopened.list_versions(trip.id, user)["confirmation"].unanimous is True
        confirmation = reopened.list_versions(trip.id, user)["confirmation"]
        assert confirmation.acknowledged_warnings is True
        assert confirmation.warnings == preview.warnings
        assert confirmation.warnings_token == preview.warnings_token
        assert confirmation.manual_revision == 0
        assert reopened.start_run(trip.id, user, payload).id == run.id
        with reopened.store.transaction(trip.id) as (_, state):
            assert state.manual_history[0].days[0].nodes[0].end_time == "11:00"
    finally:
        reopened.repo.connection.close()


@pytest.mark.parametrize("dissolved", [False, True])
def test_restart_recovers_pending_runs_without_resurrection(tmp_path, monkeypatch, dissolved):
    path = tmp_path / "recover.db"
    service = make_service(monkeypatch, path)
    trip, user = create_trip(service)
    run = service.start_run(trip.id, user, RunRequest(request_id=str(uuid4()), force=True,
                                                    expected_member_submissions={user.id: False}))
    if dissolved:
        with service.store.transaction(trip.id) as (stored_trip, state):
            stored_trip.status = "dissolved"
    service.repo.connection.close()
    reopened = make_service(monkeypatch, path)
    try:
        reopened.store.recover_interrupted_runs()
        assert reopened.get_run(trip.id, run.id, user).status == ("cancelled" if dissolved else "failed")
        assert reopened.repo.get_trip(trip.id).status == ("dissolved" if dissolved else "collecting")
        if not dissolved:
            retry = reopened.start_run(trip.id, user, RunRequest(request_id=str(uuid4()), force=True,
                                                               expected_member_submissions={user.id: False}))
            reopened.execute_run(trip.id, retry.id)
            assert reopened.get_run(trip.id, retry.id, user).status == "completed"
    finally:
        reopened.repo.connection.close()


def test_transaction_rolls_back_trip_and_business_state_together(tmp_path, monkeypatch):
    service = make_service(monkeypatch, tmp_path / "rollback.db")
    trip, user = create_trip(service)
    try:
        with pytest.raises(RuntimeError):
            with service.store.transaction(trip.id) as (stored_trip, state):
                stored_trip.status = "confirmed"
                state.manual_revision = 99
                raise RuntimeError("simulated failure")
        assert service.repo.get_trip(trip.id).status == "collecting"
        assert service.list_versions(trip.id, user)["manual_revision"] == 0
    finally:
        service.repo.connection.close()
