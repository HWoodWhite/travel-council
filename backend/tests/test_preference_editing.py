"""Submitted requirements remain editable until the first planning snapshot."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repositories import sqlite_repository
from app.routers.preferences import save_my_preference
from app.schemas import Plan, PlanDay, PreferencePayload, TimelineNode
from app.schemas.business import RunRequest
from app.services.business_service import business_service


client = TestClient(app)


class Planner:
    name = "preference-editing-test"

    def generate(self, context):
        return Plan(id="candidate", trip_id=context.trip.id, version=1, name="测试行程",
                    score=80, estimated_cost_per_member=50, pace="balanced", summary="测试",
                    days=[PlanDay(day=1, city="广州", theme="测试", nodes=[TimelineNode(
                        id="n1", type="poi", poi_id="museum", city="广州", title="博物馆",
                        start_time="10:00", end_time="11:00", estimated_cost=50, description="测试")])])

    def repair(self, context, plan, issues):
        return plan


@pytest.fixture(autouse=True)
def planner(monkeypatch):
    value = Planner()
    monkeypatch.setattr(business_service, "provider", value)
    return value


def login():
    response = client.post("/api/auth/wechat", json={"code": "test", "device_id": str(uuid4())})
    assert response.status_code == 200
    data = response.json()
    return {"Authorization": "Bearer " + data["access_token"]}, sqlite_repository.get_user(data["user"]["id"])


def room(members=1):
    headers, owner = login()
    response = client.post("/api/trips", headers=headers, json={
        "title": "需求可修改测试", "start_date": "2099-01-01", "start_time": "09:00",
        "end_date": "2099-01-01", "end_time": "18:00", "cities": ["广州"],
    })
    assert response.status_code == 201
    trip = response.json()
    people = [(headers, owner)]
    for _ in range(members - 1):
        member_headers, member = login()
        assert client.post("/api/trips/join", headers=member_headers, json={
            "invite_code": trip["invite_code"], "nickname": "组员",
        }).status_code == 200
        people.append((member_headers, member))
    for h, _ in people:
        assert save(trip, h, budget=500).status_code == 200
    return trip, people


def save(trip, headers, **changes):
    return client.put(f"/api/trips/{trip['id']}/preferences/me", headers=headers, json={
        "budget": 500, "pace": "balanced", "submitted": True, **changes,
    })


def begin(trip, owner):
    return business_service.start_run(trip["id"], owner, RunRequest(request_id=str(uuid4())))


@pytest.mark.parametrize("member_index", [0, 1])
def test_owner_and_member_can_update_their_submitted_requirements(member_index):
    trip, people = room(2)
    headers, person = people[member_index]
    response = save(trip, headers, budget=800, pace="relaxed", note="第二天留出休息时间")
    assert response.status_code == 200
    assert response.json()["submitted"] is True
    assert response.json()["budget"] == 800
    assert sqlite_repository.get_preference(trip["id"], person.id).note == "第二天留出休息时间"
    other = people[1 - member_index][1]
    assert sqlite_repository.get_preference(trip["id"], other.id).budget == 500
    assert all(m["submitted"] for m in client.get(f"/api/trips/{trip['id']}", headers=headers).json()["members"])


def test_edit_preserves_submission_and_cannot_save_an_invalid_draft_over_it():
    trip, [(headers, person)] = room()
    response = save(trip, headers, submitted=False, budget=700)
    assert response.status_code == 200
    assert response.json()["submitted"] is True
    rejected = save(trip, headers, submitted=False, budget=None, pace=None)
    assert rejected.status_code == 422
    saved = sqlite_repository.get_preference(trip["id"], person.id)
    assert saved.submitted is True and saved.budget == 700 and saved.pace == "balanced"


def test_draft_can_still_be_saved_before_first_submission():
    trip, [(headers, person)] = room()
    # A second, not-yet-submitted member retains the existing draft workflow.
    member_headers, member = login()
    assert client.post("/api/trips/join", headers=member_headers, json={
        "invite_code": trip["invite_code"], "nickname": "草稿成员",
    }).status_code == 200
    response = save(trip, member_headers, submitted=False, budget=None, pace=None, note="稍后补充")
    assert response.status_code == 200 and response.json()["submitted"] is False
    run_response = client.post(f"/api/trips/{trip['id']}/planning-runs", headers=headers,
                               json={"request_id": str(uuid4())})
    assert run_response.status_code == 409
    assert run_response.json()["detail"]["code"] == "preferences_pending"


def test_planning_freezes_requirements_and_uses_the_last_committed_edit():
    trip, [(headers, owner)] = room()
    assert save(trip, headers, budget=900, note="生成前最后修改").status_code == 200
    run = begin(trip, owner)
    snapshot = business_service.store.get_input_snapshot(trip["id"], run.id)
    assert snapshot["preferences"][0]["budget"] == 900
    assert save(trip, headers, budget=1200).status_code == 409
    assert sqlite_repository.get_preference(trip["id"], owner.id).budget == 900
    assert business_service.store.get_input_snapshot(trip["id"], run.id) == snapshot
    business_service.execute_run(trip["id"], run.id)
    assert business_service.get_run(trip["id"], run.id, owner).status == "completed"
    assert save(trip, headers, budget=1200).status_code == 409


@pytest.mark.parametrize("status", ["awaiting_decision", "reviewing", "revising", "manual_resolution", "confirmed", "dissolved"])
def test_original_requirements_stay_locked_after_planning_has_begun(status):
    trip, [(headers, owner)] = room()
    with business_service.store.transaction(trip["id"]) as (stored, state):
        stored.status = status
    assert save(trip, headers, budget=700).status_code == 409
    assert sqlite_repository.get_preference(trip["id"], owner.id).budget == 500


def test_failed_unpublished_v1_can_be_edited_and_retried(monkeypatch, planner):
    trip, [(headers, owner)] = room()
    def fail(context):
        raise ValueError("模拟生成失败")
    monkeypatch.setattr(planner, "generate", fail)
    run = begin(trip, owner)
    business_service.execute_run(trip["id"], run.id)
    assert business_service.get_run(trip["id"], run.id, owner).status == "failed"
    assert save(trip, headers, budget=600).status_code == 200
    retry = begin(trip, owner)
    assert business_service.store.get_input_snapshot(trip["id"], retry.id)["preferences"][0]["budget"] == 600


def test_published_v1_never_reopens_requirements_even_if_status_is_reset():
    trip, [(headers, owner)] = room()
    run = begin(trip, owner)
    business_service.execute_run(trip["id"], run.id)
    assert business_service.get_run(trip["id"], run.id, owner).status == "completed"
    with business_service.store.transaction(trip["id"]) as (stored, state):
        stored.status = "collecting"
    assert save(trip, headers, budget=700).status_code == 409
    assert sqlite_repository.get_preference(trip["id"], owner.id).budget == 500


def test_edit_racing_generation_is_fully_committed_before_input_is_frozen(monkeypatch):
    trip, [(_, owner)] = room()
    entered, release, starting = Event(), Event(), Event()
    original_save = sqlite_repository.save_preference
    def slow_save(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original_save(*args, **kwargs)
    monkeypatch.setattr(sqlite_repository, "save_preference", slow_save)
    def generate():
        starting.set()
        return begin(trip, owner)
    with ThreadPoolExecutor(max_workers=2) as pool:
        editing = pool.submit(save_my_preference, trip["id"], PreferencePayload(
            budget=1100, pace="relaxed", submitted=True, note="并发修改"), owner)
        assert entered.wait(5)
        generating = pool.submit(generate)
        assert starting.wait(5)
        try:
            assert not generating.done()
        finally:
            release.set()
        assert editing.result(timeout=5).budget == 1100
        run = generating.result(timeout=5)
    frozen = business_service.store.get_input_snapshot(trip["id"], run.id)["preferences"][0]
    assert (frozen["budget"], frozen["pace"], frozen["note"]) == (1100, "relaxed", "并发修改")
