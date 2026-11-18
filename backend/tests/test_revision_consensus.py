"""Revision must use confirmed, version-bound, current-feedback consensus."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from app.services.business_service import business_service
from test_business_api import TestPlanner, client, feedback, plan_for, room, start


@pytest.fixture(autouse=True)
def planner(monkeypatch):
    monkeypatch.setattr(business_service, "provider", TestPlanner())


def reviewing():
    trip, people = room(2)
    owner, member = people[0][0], people[1][0]
    assert start(trip, owner)["status"] == "completed"
    plan = plan_for(trip, owner)
    feedback(trip, owner, plan, "accept")
    feedback(trip, member, plan, "needs_changes", "下午安排轻松一点")
    return f"/api/trips/{trip['id']}", trip, owner, member, plan


def discuss(base, owner, version=1, **overrides):
    payload = {"request_id": str(uuid4()), "expected_version": version, **overrides}
    response = client.post(base + "/revision-discussion", headers=owner, json=payload)
    assert response.status_code == 200, response.text
    return response.json(), payload


def interpret(base, owner, decision, text="全队决定下午减少安排，保留上午路线"):
    response = client.post(base + f"/decisions/{decision['id']}/consensus", headers=owner, json={
        "request_id": str(uuid4()), "expected_revision": decision["revision"], "content": text,
    })
    assert response.status_code == 202, response.text
    assert response.json()["target_version"] == decision["target_version"]
    return next(d for d in client.get(base + "/decisions", headers=owner).json() if d["id"] == decision["id"])


def confirm(base, owner, decision):
    return client.post(base + f"/decisions/{decision['id']}/confirm", headers=owner, json={
        "expected_revision": decision["revision"], "acknowledged": True,
    })


def revise(base, owner, version=1):
    return client.post(base + "/revise", headers=owner, json={
        "request_id": str(uuid4()), "expected_version": version,
    })


def test_revision_bypass_and_unconfirmed_discussion_are_rejected():
    base, trip, owner, member, _ = reviewing()
    assert revise(base, owner).json()["detail"]["code"] == "revision_consensus_required"
    decision, _ = discuss(base, owner)
    assert revise(base, owner).json()["detail"]["code"] == "decisions_pending"
    decision = interpret(base, owner, decision)
    assert revise(base, owner).status_code == 409
    assert confirm(base, member, decision).status_code == 403
    assert confirm(base, owner, decision).status_code == 200
    assert len(client.get(base + "/plans/versions", headers=owner).json()["versions"]) == 1
    response = revise(base, owner)
    assert response.status_code == 202
    assert client.get(base + "/plans", headers=owner).json()["version"] == 2


def test_discussion_idempotency_permissions_and_fingerprint():
    base, _, owner, member, _ = reviewing()
    decision, payload = discuss(base, owner)
    assert client.post(base + "/revision-discussion", headers=owner, json=payload).json()["id"] == decision["id"]
    assert client.post(base + "/revision-discussion", headers=owner, json={**payload, "force": True}).json()["detail"]["code"] == "idempotency_conflict"
    assert client.post(base + "/revision-discussion", headers=member, json=payload).status_code == 403
    # A new command against the same feedback must not create duplicate questions.
    assert discuss(base, owner)[0]["id"] == decision["id"]
    assert len(client.get(base + "/decisions", headers=owner).json()) == 1


def test_feedback_update_invalidates_already_confirmed_consensus():
    base, trip, owner, member, plan = reviewing()
    decision, _ = discuss(base, owner)
    decision = interpret(base, owner, decision)
    assert confirm(base, owner, decision).status_code == 200
    assert feedback(trip, member, plan, "needs_changes", "改为上午出发晚一点").status_code == 200
    current = client.get(base + "/decisions", headers=owner).json()[0]
    assert current["status"] == "pending"
    assert current["content"] is None and current["interpretation"] is None
    assert current["revision"] > decision["revision"]
    assert confirm(base, owner, decision).status_code == 409
    assert revise(base, owner).json()["detail"]["code"] == "decisions_pending"
    latest = interpret(base, owner, current)
    assert confirm(base, owner, latest).status_code == 200
    assert revise(base, owner).status_code == 202


def test_identical_feedback_keeps_timestamp_and_confirmed_consensus():
    base, trip, owner, member, plan = reviewing()
    decision, _ = discuss(base, owner)
    confirmed = confirm(base, owner, interpret(base, owner, decision)).json()
    existing = client.get(base + "/feedback/me", headers=member).json()
    duplicate = feedback(trip, member, plan, "needs_changes", "  下午安排轻松一点  ")
    assert duplicate.status_code == 200 and duplicate.json() == existing
    assert client.get(base + "/decisions", headers=owner).json() == [confirmed]
    assert revise(base, owner).status_code == 202


def test_last_dissent_withdrawal_closes_discussion_without_replacing_v1():
    base, trip, owner, member, plan = reviewing()
    discussion, payload = discuss(base, owner)
    confirmed = confirm(base, owner, interpret(base, owner, discussion)).json()
    accepted = feedback(trip, member, plan, "accept")
    assert accepted.status_code == 200
    assert feedback(trip, member, plan, "accept").json() == accepted.json()
    assert client.get(base, headers=owner).json()["status"] == "reviewing"
    assert client.get(base + "/decisions", headers=owner).json() == []
    assert client.post(base + "/revision-discussion", headers=owner, json=payload).json()["detail"]["code"] == "revision_discussion_closed"
    assert confirm(base, owner, confirmed).status_code == 409
    assert revise(base, owner).json()["detail"]["code"] == "no_change_requested"
    assert client.get(base + "/plans", headers=owner).json()["plan"]["id"] == plan["id"]
    assert feedback(trip, member, plan, "needs_changes", "新的修改理由").status_code == 200
    assert discuss(base, owner)[0]["id"] != discussion["id"]


def test_last_dissent_can_cancel_a_running_interpretation_without_a_late_write(monkeypatch):
    from app.schemas.business import ConsensusRequest
    base, trip, owner, member, plan = reviewing()
    decision, _ = discuss(base, owner)
    entered, release = Event(), Event()
    planner = business_service.provider

    def slow_interpret(*_):
        entered.set()
        assert release.wait(5)
        return "任务已无效，不应写入"

    monkeypatch.setattr(planner, "interpret", slow_interpret)
    user = business_service.repo.get_user(trip["organizer_id"])
    payload = ConsensusRequest(request_id=str(uuid4()), expected_revision=decision["revision"], content="先讨论")
    run = business_service.submit_consensus(trip["id"], decision["id"], user, payload)
    with ThreadPoolExecutor() as pool:
        worker = pool.submit(business_service.execute_run, trip["id"], run.id)
        try:
            assert entered.wait(5)
            assert feedback(trip, member, plan, "accept").status_code == 200
        finally:
            release.set()
        worker.result(timeout=5)
    repeated = business_service.submit_consensus(trip["id"], decision["id"], user, payload)
    assert repeated.id == run.id and repeated.status == "cancelled"
    assert client.get(base, headers=owner).json()["status"] == "reviewing"
    assert client.get(base + "/decisions", headers=owner).json() == []
    _, state, _ = business_service.store.read(trip["id"])
    assert state.active_run_id is None and state.decisions[-1].interpretation is None


def test_last_dissent_cancels_stale_revision_waiting_for_an_additional_decision(monkeypatch):
    from app.schemas.business import DecisionQuestion
    base, trip, owner, member, plan = reviewing()
    discussion, _ = discuss(base, owner)
    assert confirm(base, owner, interpret(base, owner, discussion)).status_code == 200
    monkeypatch.setattr(business_service.provider, "generate", lambda _: [
        DecisionQuestion(question="修订时去哪里？", options=["博物馆", "公园"]),
    ])
    payload = {"request_id": str(uuid4()), "expected_version": 1}
    first = client.post(base + "/revise", headers=owner, json=payload)
    assert first.status_code == 202
    run_id = first.json()["id"]
    assert client.get(base + f"/planning-runs/{run_id}", headers=owner).json()["status"] == "waiting_for_organizer"
    assert feedback(trip, member, plan, "accept").status_code == 200
    repeated = client.post(base + "/revise", headers=owner, json=payload).json()
    assert repeated["id"] == run_id and repeated["status"] == "cancelled"
    assert client.get(base + "/decisions", headers=owner).json() == []
    assert client.get(base + "/plans", headers=owner).json()["version"] == 1


def test_leaving_a_published_trip_preserves_plan_and_frozen_input_and_closes_old_discussion():
    base, trip, owner, member, plan = reviewing()
    initial = client.get(base + "/planning-runs/latest", headers=owner).json()
    original_snapshot = business_service.store.get_input_snapshot(trip["id"], initial["id"])
    member_id = client.get(base + "/feedback/me", headers=member).json()["user_id"]
    decision, payload = discuss(base, owner)
    confirmed = confirm(base, owner, interpret(base, owner, decision)).json()
    assert client.delete(base + "/membership", headers=member).status_code == 204
    assert client.get(base, headers=member).status_code == 403
    current = client.get(base, headers=owner).json()
    assert current["status"] == "reviewing" and member_id not in {entry["id"] for entry in current["members"]}
    assert client.get(base + "/plans", headers=owner).json()["plan"] == plan
    assert business_service.store.get_input_snapshot(trip["id"], initial["id"]) == original_snapshot
    assert client.get(base + "/feedback", headers=owner).json()["pending_member_ids"] == []
    assert len(client.get(base + "/feedback", headers=owner).json()["feedback"]) == 1
    assert client.post(base + "/revision-discussion", headers=owner, json=payload).json()["detail"]["code"] == "revision_discussion_closed"
    assert confirm(base, owner, confirmed).status_code == 409
    _, stored, _ = business_service.store.read(trip["id"])
    assert stored.feedback[f"1:{member_id}"].decision == "needs_changes"


def test_leaving_a_confirmed_trip_preserves_historical_confirmation():
    base, trip, owner, member, plan = reviewing()
    assert feedback(trip, member, plan, "accept").status_code == 200
    preview = client.get(base + "/confirmation-preview", headers=owner).json()
    result = client.post(base + "/confirm", headers=owner, json={
        "plan_id": plan["id"], "acknowledged_warnings": True, "warnings_token": preview["warnings_token"],
    })
    assert result.status_code == 200
    assert client.delete(base + "/membership", headers=member).status_code == 204
    versions = client.get(base + "/plans/versions", headers=owner).json()
    assert versions["confirmation"] == result.json()
    assert client.get(base, headers=owner).json()["status"] == "confirmed"


def test_v1_discussion_cannot_authorize_v3_and_old_decision_is_readonly():
    base, trip, owner, member, _ = reviewing()
    old, _ = discuss(base, owner)
    old = interpret(base, owner, old)
    assert confirm(base, owner, old).status_code == 200
    assert revise(base, owner).status_code == 202
    plan = plan_for(trip, owner)
    feedback(trip, owner, plan)
    feedback(trip, member, plan, "needs_changes", "第三版再减少一个安排")
    assert revise(base, owner, 2).json()["detail"]["code"] == "revision_consensus_required"
    current, _ = discuss(base, owner, 2)
    assert current["id"] != old["id"] and current["target_version"] == 3
    assert confirm(base, owner, old).json()["detail"]["code"] == "stale_decision"
    assert {d["id"] for d in client.get(base + "/decisions", headers=owner).json()} == {current["id"]}


def test_feedback_cannot_change_while_interpretation_in_flight():
    from app.schemas.business import ConsensusRequest
    base, trip, owner, member, plan = reviewing()
    decision, _ = discuss(base, owner)
    user = business_service.repo.get_user(trip["organizer_id"])
    run = business_service.submit_consensus(trip["id"], decision["id"], user, ConsensusRequest(
        request_id=str(uuid4()), expected_revision=decision["revision"], content="保留上午，减少下午安排"))
    assert feedback(trip, member, plan, "needs_changes", "另一条意见").json()["detail"]["code"] == "run_in_progress"
    business_service.execute_run(trip["id"], run.id)
    assert business_service.get_run(trip["id"], run.id, user).status == "completed"


def test_direct_lock_can_end_revision_discussion_without_generating():
    base, _, owner, _, plan = reviewing()
    discuss(base, owner)
    preview = client.get(base + "/confirmation-preview", headers=owner).json()
    result = client.post(base + "/confirm", headers=owner, json={
        "plan_id": plan["id"], "direct_lock": True, "acknowledged": True,
        "acknowledged_warnings": True, "warnings_token": preview["warnings_token"],
    })
    assert result.status_code == 200, result.text
    assert client.get(base + "/plans", headers=owner).json()["version"] == 1


def test_revision_can_pause_for_an_additional_question_and_explicitly_resume(monkeypatch):
    from app.schemas.business import DecisionQuestion
    base, _, owner, _, _ = reviewing()
    discussion, _ = discuss(base, owner)
    discussion = interpret(base, owner, discussion)
    assert confirm(base, owner, discussion).status_code == 200
    planner = TestPlanner()
    original = planner.generate

    def generate(context):
        extra = [d for d in context.decisions if d.kind == "general" and d.target_version == 2]
        if not extra:
            return [DecisionQuestion(question="修订时上午去哪？", options=["博物馆", "公园"])]
        assert all(d.status == "confirmed" for d in extra)
        return original(context)

    monkeypatch.setattr(planner, "generate", generate)
    monkeypatch.setattr(business_service, "provider", planner)
    response = revise(base, owner)
    run = client.get(base + f"/planning-runs/{response.json()['id']}", headers=owner).json()
    assert run["status"] == "waiting_for_organizer" and run["target_version"] == 2
    assert client.get(base + "/plans", headers=owner).json()["version"] == 1
    extra = next(d for d in client.get(base + "/decisions", headers=owner).json() if d["kind"] == "general")
    assert extra["target_version"] == 2
    extra = interpret(base, owner, extra, "小队同意修订时上午去博物馆")
    assert confirm(base, owner, extra).status_code == 200
    assert client.get(base + "/plans", headers=owner).json()["version"] == 1
    assert revise(base, owner).status_code == 202
    assert client.get(base + "/plans", headers=owner).json()["version"] == 2
