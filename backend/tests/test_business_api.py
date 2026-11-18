from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repositories import sqlite_repository
from app.schemas import Plan, PlanDay, TimelineNode
from app.schemas.business import DecisionQuestion, RunRequest
from app.schemas.plan import PlanTransfer, TransferOption
from app.schemas.validation import ValidationFacts
from app.services.business_service import BusinessError, business_service

client = TestClient(app)


class TestPlanner:
    __test__ = False
    name = "test-only"

    def generate(self, context):
        return Plan(
            id="provider-id", trip_id=context.trip.id, version=context.target_version,
            name=f"路线 V{context.target_version}", score=80, estimated_cost_per_member=100,
            pace="balanced", summary="测试数据",
            days=[PlanDay(day=1, city="广州", theme="休闲", nodes=[
                TimelineNode(id="n1", type="poi", poi_id="museum", city="广州", title="博物馆",
                             start_time="10:00", end_time="11:00", estimated_cost=100, description="参观"),
            ])],
        )

    def repair(self, context, plan, issues):
        return plan

    def interpret(self, question, content):
        return "已解读：" + content


def test_published_plan_keeps_scoped_missing_evidence_warnings(monkeypatch):
    source_warnings = [
        "待核实｜行程完整性：第1天有餐厅待选。请核对营业时间及参考费用。",
        "待核实｜行程交通：第1天「博物馆 → 公园」项目高德路线查询额度已用完，交通及费用待核实。",
        "待核实｜费用待核实，未计入当前合计：旧费用备注。",
    ]

    class DraftPlanner(TestPlanner):
        def generate(self, context):
            plan = super().generate(context)
            plan.warnings = source_warnings[:]
            return plan

    monkeypatch.setattr(business_service, "provider", DraftPlanner())
    trip, [(owner, _)] = room()
    assert start(trip, owner)["status"] == "completed"
    published = plan_for(trip, owner)
    assert all(warning in published["warnings"] for warning in source_warnings[:2])
    assert source_warnings[-1] not in published["warnings"]
    assert published["budget_status"] == "undetermined"


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    planner = TestPlanner()
    monkeypatch.setattr(business_service, "provider", planner)
    return planner


def login():
    response = client.post("/api/auth/wechat", json={"code": "test", "device_id": str(uuid4())})
    assert response.status_code == 200
    data = response.json()
    return {"Authorization": "Bearer " + data["access_token"]}, sqlite_repository.get_user(data["user"]["id"])


def room(members=1, submitted=True):
    headers, user = login()
    response = client.post("/api/trips", headers=headers, json={
        "title": "业务测试", "start_date": "2099-01-01", "start_time": "09:00",
        "end_date": "2099-01-01", "end_time": "18:00", "cities": ["广州"],
    })
    assert response.status_code == 201
    trip = response.json()
    people = [(headers, user)]
    for _ in range(members - 1):
        member_headers, member = login()
        assert client.post("/api/trips/join", headers=member_headers, json={
            "invite_code": trip["invite_code"], "nickname": "成员",
        }).status_code == 200
        people.append((member_headers, member))
    if submitted:
        for h, _ in people:
            assert client.put(f"/api/trips/{trip['id']}/preferences/me", headers=h, json={
                "budget": 500, "pace": "balanced", "submitted": True,
            }).status_code == 200
    return trip, people


def start(trip, headers, version=0):
    route = "planning-runs" if version == 0 else "revise"
    if version:
        # The successful revision path now includes explicit team consensus.
        # Separate regression tests verify that bypassing this path is rejected.
        base = f"/api/trips/{trip['id']}"
        discussion = client.post(base + "/revision-discussion", headers=headers, json={
            "request_id": str(uuid4()), "expected_version": version,
        })
        assert discussion.status_code == 200, discussion.text
        decision = discussion.json()
        assert client.post(base + f"/decisions/{decision['id']}/consensus", headers=headers, json={
            "request_id": str(uuid4()), "expected_revision": decision["revision"],
            "content": "小队讨论后同意按本版反馈调整，保留其他安排。",
        }).status_code == 202
        decision = client.get(base + "/decisions", headers=headers).json()[0]
        assert client.post(base + f"/decisions/{decision['id']}/confirm", headers=headers, json={
            "expected_revision": decision["revision"], "acknowledged": True,
        }).status_code == 200
    response = client.post(f"/api/trips/{trip['id']}/{route}", headers=headers, json={
        "request_id": str(uuid4()), "expected_version": version,
    })
    assert response.status_code == 202, response.text
    run = client.get(f"/api/trips/{trip['id']}/planning-runs/{response.json()['id']}", headers=headers)
    assert run.status_code == 200
    return run.json()


def plan_for(trip, headers):
    response = client.get(f"/api/trips/{trip['id']}/plans", headers=headers)
    assert response.status_code == 200
    return response.json()["plan"]


def feedback(trip, headers, plan, decision="accept", content=None):
    return client.post(f"/api/trips/{trip['id']}/feedback", headers=headers,
                       json={"plan_id": plan["id"], "decision": decision, "content": content})


def transport_plan(context, gap=20, selected="transit"):
    plan = TestPlanner().generate(context)
    day = plan.days[0]
    day.nodes.append(TimelineNode(
        id="n2", type="poi", poi_id="park", city="广州", title="公园",
        start_time=f"11:{gap:02d}", end_time="12:00", estimated_cost=20, description="游览"))
    day.transfers = [PlanTransfer(
        from_node_id="n1", to_node_id="n2", from_title="博物馆", to_title="公园",
        departure_time="11:00", selected_mode=selected,
        options=[TransferOption(mode="transit", duration_minutes=15,
                                walking_minutes=5, reference_cost_per_member_cny=4)],
    )]
    plan.estimated_cost_per_member = 124 if selected else 120
    return plan


@pytest.mark.parametrize("repaired", [False, True])
def test_transport_conflict_enters_repair_and_cannot_publish_unresolved(monkeypatch, provider, repaired):
    monkeypatch.setattr(business_service, "facts_provider", lambda *_: ValidationFacts())
    monkeypatch.setattr(provider, "generate", lambda ctx: transport_plan(ctx, gap=2, selected=None))
    attempts = []

    def repair(ctx, plan, issues):
        assert any(i.code == "insufficient_transfer_time" and i.severity == "error" for i in issues)
        attempts.append(ctx.target_version)
        return transport_plan(ctx) if repaired else plan

    monkeypatch.setattr(provider, "repair", repair)
    trip, [(headers, _)] = room()
    run = start(trip, headers)
    assert run["status"] == ("completed" if repaired else "failed")
    assert run["retry_count"] == (1 if repaired else 2)
    assert attempts == ([1] if repaired else [1, 1])
    detail = client.get(f"/api/trips/{trip['id']}", headers=headers).json()
    assert detail["status"] == ("reviewing" if repaired else "collecting")
    if repaired:
        assert plan_for(trip, headers)["days"][0]["nodes"][1]["start_time"] == "11:20"
    else:
        assert client.get(f"/api/trips/{trip['id']}/plans", headers=headers).status_code == 404


@pytest.mark.parametrize("total,error_code", [(200, None), (99, "underestimated_cost"), (600, "budget_exceeded")])
def test_manual_transport_total_is_preserved_and_validated(monkeypatch, provider, total, error_code):
    monkeypatch.setattr(business_service, "facts_provider", lambda *_: ValidationFacts())
    monkeypatch.setattr(provider, "generate", transport_plan)
    trip, [(headers, _)] = room()
    assert start(trip, headers)["status"] == "completed"
    base = f"/api/trips/{trip['id']}"
    plan = plan_for(trip, headers)
    assert feedback(trip, headers, plan).status_code == 200
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    assert client.post(base + "/confirm", headers=headers, json={
        "plan_id": plan["id"], "acknowledged_warnings": True,
        "warnings_token": preview["warnings_token"],
    }).status_code == 200
    plan["estimated_cost_per_member"] = total
    # A client cannot remove trusted fares by deleting transfer evidence.
    plan["days"][0]["transfers"] = []
    response = client.put(base + "/plans/current", headers=headers, json={
        "plan_id": plan["id"], "expected_manual_revision": 0, "plan": plan,
    })
    if error_code:
        assert response.status_code == 422, response.text
        assert any(i["code"] == error_code for i in response.json()["detail"]["issues"])
        assert plan_for(trip, headers)["estimated_cost_per_member"] == 124
        return
    assert response.status_code == 200, response.text
    saved = plan_for(trip, headers)
    assert saved["estimated_cost_per_member"] == total
    assert saved["transport_cost_per_member"] == 4
    saved["days"][0]["nodes"][0]["end_time"] = "10:55"
    for revision in (1, 2):
        response = client.put(base + "/plans/current", headers=headers, json={
            "plan_id": saved["id"], "expected_manual_revision": revision, "plan": saved,
        })
        assert response.status_code == 200, response.text
        saved = plan_for(trip, headers)
        assert saved["estimated_cost_per_member"] == total - 4
        assert saved["transport_cost_per_member"] == 0


def test_full_v1_v2_v3_confirm_and_manual_flow():
    trip, people = room(2)
    (owner_h, owner), (member_h, member) = people
    base = f"/api/trips/{trip['id']}"
    for version in range(1, 4):
        run = start(trip, owner_h, version - 1)
        assert run["status"] == "completed", run
        plan = plan_for(trip, owner_h)
        assert plan["version"] == version
        assert client.get(base + "/feedback", headers=owner_h).status_code == 409
        assert client.get(base + "/feedback", headers=member_h).status_code == 403
        assert feedback(trip, member_h, plan, "needs_changes", "下午轻松一点").status_code == 200
        assert feedback(trip, owner_h, plan).status_code == 200
        overview = client.get(base + "/feedback", headers=owner_h)
        assert len(overview.json()["feedback"]) == 2
    assert client.get(base, headers=owner_h).json()["status"] == "manual_resolution"
    assert client.post(base + "/revise", headers=owner_h, json={"request_id": str(uuid4()), "expected_version": 3}).status_code == 409
    assert client.post(base + "/confirm", headers=owner_h, json={"plan_id": plan["id"]}).status_code == 409
    assert client.post(base + "/confirm", headers=owner_h, json={"plan_id": plan["id"], "direct_lock": True}).status_code == 409
    preview = client.get(base + "/confirmation-preview", headers=owner_h).json()
    confirmed = client.post(base + "/confirm", headers=owner_h, json={
        "plan_id": plan["id"], "direct_lock": True, "acknowledged": True,
        "acknowledged_warnings": True, "warnings_token": preview["warnings_token"],
    })
    assert confirmed.status_code == 200
    assert confirmed.json()["unanimous"] is False
    assert feedback(trip, owner_h, plan).status_code == 409
    plan["days"][0]["nodes"][0]["end_time"] = "11:30"
    body = {"plan_id": plan["id"], "expected_manual_revision": 0, "plan": plan}
    assert client.put(base + "/plans/current", headers=member_h, json=body).status_code == 403
    changed = client.put(base + "/plans/current", headers=owner_h, json=body)
    assert changed.status_code == 200, changed.text
    assert changed.json()["manual_revision"] == 1
    assert changed.json()["plan"]["version"] == 3
    assert client.put(base + "/plans/current", headers=owner_h, json=body).status_code == 409
    body["expected_manual_revision"] = 1
    body["plan"]["days"][0]["nodes"][0]["end_time"] = "09:00"
    assert client.put(base + "/plans/current", headers=owner_h, json=body).status_code == 422
    assert plan_for(trip, owner_h)["days"][0]["nodes"][0]["end_time"] == "11:30"
    assert len(client.get(base + "/plans/versions", headers=owner_h).json()["versions"]) == 3


def test_manual_edits_keep_original_node_feedback_context(monkeypatch, provider):
    generate = provider.generate

    def original_plan(context):
        plan = generate(context)
        plan.days[0].nodes[0].description = "餐饮候选；饮食要求（PRIVATE-LEGACY-ANCHOR）尚未核实，请向餐馆确认后再决定是否用餐。"
        return plan

    monkeypatch.setattr(provider, "generate", original_plan)
    trip, [(owner_h, _), (member_h, _)] = room(2)
    base = f"/api/trips/{trip['id']}"
    assert start(trip, owner_h)["status"] == "completed"
    original = client.get(base + "/plans", headers=owner_h).json()
    assert original["original_feedback_nodes"] is None
    plan = original["plan"]
    for headers, content in [(owner_h, "房主的记录"), (member_h, "成员的记录")]:
        response = client.post(base + "/feedback", headers=headers, json={
            "plan_id": plan["id"], "decision": "accept", "node_id": "n1", "content": content,
        })
        assert response.status_code == 200, response.text
    preview = client.get(base + "/confirmation-preview", headers=owner_h).json()
    assert client.post(base + "/confirm", headers=owner_h, json={
        "plan_id": plan["id"], "acknowledged_warnings": True, "warnings_token": preview["warnings_token"],
    }).status_code == 200

    original_nodes = [{"node_id": "n1", "day": 1, "date": "2099-01-01", "title": "博物馆",
                       "start_time": "10:00", "end_time": "11:00"}]
    for revision, node_id in enumerate(["n1", "replacement"]):
        plan["days"][0]["nodes"][0].update(id=node_id, title="新展览", start_time="13:00", end_time="14:00")
        saved = client.put(base + "/plans/current", headers=owner_h, json={
            "plan_id": plan["id"], "plan": plan, "expected_manual_revision": revision,
        })
        assert saved.status_code == 200, saved.text
        plan = saved.json()["plan"]
        assert plan["days"][0]["nodes"][0]["id"] == node_id
        current = client.get(base + "/plans", headers=member_h)
        assert current.json()["original_feedback_nodes"] == original_nodes
        assert "PRIVATE-LEGACY-ANCHOR" not in current.text

    assert client.get(base + "/feedback/me", headers=member_h).json()["node_id"] == "n1"
    assert client.get(base + "/feedback", headers=member_h).status_code == 403
    summary = client.get(base + "/feedback", headers=owner_h).json()
    assert [record["node_id"] for record in summary["feedback"]] == ["n1", "n1"]
    outsider, _ = login()
    assert client.get(base + "/plans", headers=outsider).status_code == 403

    with business_service.store.transaction(trip["id"]) as (_, state):
        state.manual_history.pop(0)
    current = client.get(base + "/plans", headers=member_h)
    assert current.json()["original_feedback_nodes"] is None


def test_feedback_privacy_node_validation_and_version_isolation():
    trip, [(headers, user)] = room()
    base = f"/api/trips/{trip['id']}"
    outsider, _ = login()
    assert client.get(base + "/decisions").status_code == 401
    assert client.get(base + "/decisions", headers=outsider).status_code == 403
    assert client.get(base + "/plans", headers=outsider).status_code == 403
    assert client.get("/api/trips/absent/decisions", headers=headers).status_code == 404
    assert start(trip, headers)["status"] == "completed"
    v1 = plan_for(trip, headers)
    assert feedback(trip, headers, v1, "needs_changes", "  ").status_code == 422
    assert client.post(base + "/feedback", headers=headers, json={
        "plan_id": v1["id"], "decision": "accept", "node_id": "foreign-node",
    }).status_code == 422
    assert feedback(trip, headers, v1, "needs_changes", "调整").status_code == 200
    assert start(trip, headers, 1)["status"] == "completed"
    assert feedback(trip, headers, v1).status_code == 409
    assert client.get(base + "/feedback/me", headers=headers).json() is None
    assert client.get(base + "/feedback", headers=headers).status_code == 409
    assert client.get(base + "/feedback?version=1", headers=headers).status_code == 200


def test_pending_preferences_and_frozen_membership():
    trip, [(headers, user)] = room(submitted=False)
    base = f"/api/trips/{trip['id']}"
    body = {"request_id": str(uuid4())}
    assert client.post(base + "/planning-runs", headers=headers, json=body).status_code == 409
    body["force"] = True
    unchecked = client.post(base + "/planning-runs", headers=headers, json=body)
    assert unchecked.status_code == 409 and unchecked.json()["detail"]["code"] == "preferences_confirmation_required"
    body["expected_member_submissions"] = {user.id: False}
    assert client.post(base + "/planning-runs", headers=headers, json=body).status_code == 202
    assert client.put(base + "/preferences/me", headers=headers, json={"submitted": False}).status_code == 409
    other, _ = login()
    assert client.post("/api/trips/join", headers=other, json={"invite_code": trip["invite_code"], "nickname": "晚到"}).status_code == 409
    assert client.post(base + "/dissolve", headers=headers).status_code == 200
    assert client.post(base + "/planning-runs", headers=headers, json={"request_id": str(uuid4())}).status_code == 409
    assert client.post("/api/trips/join", headers=other, json={"invite_code": trip["invite_code"], "nickname": "晚到"}).status_code == 409


@pytest.mark.parametrize("change", ["join", "submit", "replace"])
def test_force_generate_rechecks_the_confirmed_member_snapshot_before_creating_a_run(change):
    trip, [(owner_headers, _), (member_headers, member), _] = room(members=3, submitted=False)
    base = f"/api/trips/{trip['id']}"
    assert client.put(base + "/preferences/me", headers=owner_headers, json={
        "budget": 500, "pace": "balanced", "submitted": True,
    }).status_code == 200

    def submissions():
        return {m["id"]: m["submitted"] for m in client.get(base, headers=owner_headers).json()["members"]}

    confirmed = submissions()
    if change == "submit":
        assert client.put(base + "/preferences/me", headers=member_headers, json={
            "budget": 500, "pace": "balanced", "submitted": True,
        }).status_code == 200
    else:
        if change == "replace":
            assert client.delete(base + f"/members/{member.id}", headers=owner_headers).status_code == 200
        new_headers, _ = login()
        assert client.post("/api/trips/join", headers=new_headers, json={
            "invite_code": trip["invite_code"], "nickname": "新成员",
        }).status_code == 200
    current = submissions()
    if change == "replace":
        assert len(confirmed) == len(current) and sum(confirmed.values()) == sum(current.values())

    start_url = base + "/planning-runs"
    body = {"request_id": str(uuid4()), "force": True, "expected_member_submissions": confirmed}
    stale = client.post(start_url, headers=owner_headers, json=body)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "preferences_changed"
    assert client.get(start_url + "/latest", headers=owner_headers).json() is None
    valid = {**body, "request_id": str(uuid4()), "expected_member_submissions": current}
    accepted = client.post(start_url, headers=owner_headers, json=valid)
    assert accepted.status_code == 202
    run_id = accepted.json()["id"]
    frozen = business_service.store.get_input_snapshot(trip["id"], run_id)
    assert set(frozen["missing_member_ids"]) == {member_id for member_id, submitted in current.items() if not submitted}
    retry = {**valid, "expected_member_submissions": dict(reversed(list(current.items())))}
    assert client.post(start_url, headers=owner_headers, json=retry).json()["id"] == run_id


def test_idempotency_and_concurrent_start():
    trip, [(headers, user)] = room()
    payload = RunRequest(request_id=str(uuid4()))
    def create():
        return business_service.start_run(trip["id"], user, payload)
    with ThreadPoolExecutor(max_workers=4) as pool:
        runs = list(pool.map(lambda _: create(), range(4)))
    assert len({r.id for r in runs}) == 1
    with pytest.raises(BusinessError) as error:
        business_service.start_run(trip["id"], user, RunRequest(request_id=str(uuid4())))
    assert error.value.detail["code"] == "run_in_progress"
    business_service.execute_run(trip["id"], runs[0].id)
    business_service.execute_run(trip["id"], runs[0].id)
    assert len(business_service.list_versions(trip["id"], user)["versions"]) == 1
    assert create().id == runs[0].id
    with pytest.raises(BusinessError) as error:
        business_service.start_run(trip["id"], user, payload.model_copy(update={"force": True}))
    assert error.value.detail["code"] == "idempotency_conflict"


def test_already_accepted_force_request_replays_after_the_confirmation_protocol_upgrade():
    trip, [(_, user)] = room(submitted=False)
    request_id = str(uuid4())
    run = business_service.start_run(trip["id"], user, RunRequest(
        request_id=request_id, force=True, expected_member_submissions={user.id: False},
    ))
    legacy_body = f'{{"request_id":"{request_id}","expected_version":0,"force":true}}'
    with business_service.store.transaction(trip["id"]) as (_, state):
        state.runs[run.id].fingerprint = sha256(("generate" + legacy_body).encode()).hexdigest()
    repeated = business_service.start_run(trip["id"], user, RunRequest(request_id=request_id, force=True))
    assert repeated.id == run.id


def test_affected_members_see_and_acknowledge_only_their_structured_place_effects(monkeypatch, provider):
    from app.repositories.catalog_repository import CatalogRepository
    from app.schemas.catalog import CatalogImport, Poi
    trip, [(owner, _), (visitor, _), (avoider, _), (uninvolved, _)] = room(4)
    base = f"/api/trips/{trip['id']}"
    for headers, fields in [(visitor, {"must_visit": ["旧城区别称"]}), (avoider, {"avoid": ["我想避开的别称"]})]:
        assert client.put(base + "/preferences/me", headers=headers, json={
            "budget": 500, "pace": "balanced", "submitted": True, **fields,
        }).status_code == 200
    CatalogRepository(sqlite_repository).import_catalog(CatalogImport(pois=[Poi(
        id="decision-safe-poi", name="公开地点名称", city="广州",
        sources=[{"url": "https://example.com/poi", "checked_on": "2026-11-18", "note": "测试地点"}],
    )]))
    original_generate = provider.generate

    def generate(context):
        if not context.decisions:
            return [DecisionQuestion(
                question="不可投影的全队原文", kind="hard_conflict", options=["不同成员资料甲", "不同成员资料乙"],
                option_effects=[
                    {"replace_must_visit": {"旧城区别称": "decision-safe-poi"}, "waive_avoid": ["我想避开的别称"]},
                    {"waive_must_visit": ["旧城区别称"]},
                ],
            )]
        plan = original_generate(context)
        plan.days[0].nodes[0].poi_id = "decision-safe-poi"
        plan.days[0].nodes[0].title = "公开地点名称"
        return plan

    monkeypatch.setattr(provider, "generate", generate)
    assert start(trip, owner)["status"] == "waiting_for_organizer"
    route = base + "/decisions"
    mine = route + "/mine"
    pending = client.get(mine, headers=visitor).json()[0]
    assert pending["effects"][0]["outcome"] == "pending"
    assert client.get(mine, headers=uninvolved).json() == []
    outsider, _ = login()
    assert client.get(mine, headers=outsider).status_code == 403
    assert client.get(route, headers=visitor).status_code == 403
    decision = client.get(route, headers=owner).json()[0]
    decision_route = route + "/" + decision["id"]
    submitted = client.post(decision_route + "/consensus", headers=owner, json={
        "request_id": str(uuid4()), "expected_revision": 0, "selected_option_index": 0, "content": "不共享的协商文字",
    })
    assert submitted.status_code == 202
    decision = client.get(route, headers=owner).json()[0]
    command = {"expected_revision": decision["revision"], "acknowledged": True}
    ack_route = decision_route + "/acknowledge"
    assert client.post(ack_route, headers=visitor, json=command).status_code == 409
    assert client.post(decision_route + "/confirm", headers=owner, json=command).status_code == 200
    member_view = client.get(mine, headers=visitor).json()[0]
    assert set(member_view) == {"id", "target_version", "revision", "status", "effects", "acknowledged"}
    assert member_view["effects"] == [{"requirement": "must_visit", "term": "旧城区别称",
                                      "outcome": "place_selected", "place": "公开地点名称", "city": "广州"}]
    assert client.get(mine, headers=avoider).json()[0]["effects"] == [
        {"requirement": "avoid", "term": "我想避开的别称", "outcome": "waived", "place": None, "city": None},
    ]
    assert client.post(ack_route, headers=uninvolved, json=command).status_code == 404
    assert client.post(ack_route, headers=visitor, json={**command, "expected_revision": 99}).status_code == 409
    assert client.post(ack_route, headers=visitor, json=command).json()["acknowledged"] is True
    assert client.post(ack_route, headers=visitor, json=command).json()["acknowledged"] is True
    assert client.get(mine, headers=avoider).json()[0]["acknowledged"] is False
    assert start(trip, owner)["status"] == "completed"
    assert client.get(mine, headers=visitor).json()[0]["acknowledged"] is True


def test_rejoin_application_stays_pending_until_v1_is_published(monkeypatch, provider):
    trip, [(owner, owner_user), (member_headers, member)] = room(2)
    base = f"/api/trips/{trip['id']}"
    join_data = {"invite_code": trip["invite_code"], "nickname": "重新加入的成员"}
    assert client.delete(base + f"/members/{member.id}", headers=owner).status_code == 200
    assert client.post("/api/trips/join", headers=member_headers, json=join_data).json()["status"] == "pending"
    path = base + "/join-requests"
    decision_path = path + f"/{member.id}?approve=true"
    first = client.get(path, headers=owner).json()[0]
    assert first["status"] == "pending"
    assert client.post("/api/trips/join", headers=member_headers, json=join_data).json()["status"] == "pending"
    assert client.get(path, headers=owner).json() == [first]

    original_generate = provider.generate

    def fail(_):
        raise ValueError("测试首次生成失败")

    monkeypatch.setattr(provider, "generate", fail)
    run = business_service.start_run(trip["id"], owner_user, RunRequest(request_id=str(uuid4())))
    assert client.get(path, headers=owner).json() == []
    assert client.get(path + "?include_resolved=true", headers=owner).json() == [first]
    assert client.post("/api/trips/join", headers=member_headers, json=join_data).json()["status"] == "pending"
    assert client.post(decision_path, headers=owner).status_code == 409
    business_service.execute_run(trip["id"], run.id)
    assert business_service.get_run(trip["id"], run.id, owner_user).status == "failed"
    assert client.get(path, headers=owner).json() == [first]
    monkeypatch.setattr(provider, "generate", original_generate)
    assert start(trip, owner)["status"] == "completed"
    assert client.get(path, headers=owner).json() == []
    assert client.get(path + "?include_resolved=true", headers=owner).json() == [{**first, "status": "expired"}]
    assert sqlite_repository.get_join_request(trip["id"], member.id)["status"] == "expired"
    assert client.post(decision_path, headers=owner).status_code == 409
    expired = client.post("/api/trips/join", headers=member_headers, json=join_data)
    assert expired.status_code == 409 and "申请已过期" in expired.json()["detail"]


def test_voluntary_leave_before_v1_requires_a_new_join_approval_and_respects_active_run():
    trip, [(owner, owner_user), (member_headers, member)] = room(2)
    base = f"/api/trips/{trip['id']}"
    leave = base + "/membership"
    assert client.delete(leave, headers=owner).status_code == 409
    run = business_service.start_run(trip["id"], owner_user, RunRequest(request_id=str(uuid4())))
    assert client.delete(leave, headers=member_headers).json()["detail"]["code"] == "run_in_progress"
    assert sqlite_repository.has_membership(trip["id"], member.id)
    assert business_service.get_run(trip["id"], run.id, owner_user).status == "pending"
    other, [(_owner, _), (other_headers, other_member)] = room(2)
    other_base = f"/api/trips/{other['id']}"
    assert client.delete(other_base + "/membership", headers=other_headers).status_code == 204
    assert client.delete(other_base + "/membership", headers=other_headers).status_code == 204
    assert sqlite_repository.get_preference(other["id"], other_member.id) is None
    assert client.post("/api/trips/join", headers=other_headers, json={
        "invite_code": other["invite_code"], "nickname": "想重新加入",
    }).json()["status"] == "pending"


def test_dissolve_discards_late_worker_result(monkeypatch, provider):
    trip, [(headers, user)] = room()
    started, release = Event(), Event()
    original = provider.generate
    def slow(context):
        started.set()
        assert release.wait(10)
        return original(context)
    monkeypatch.setattr(provider, "generate", slow)
    run = business_service.start_run(trip["id"], user, RunRequest(request_id=str(uuid4())))
    with ThreadPoolExecutor() as pool:
        future = pool.submit(business_service.execute_run, trip["id"], run.id)
        try:
            assert started.wait(10)
            assert client.post(f"/api/trips/{trip['id']}/dissolve", headers=headers).status_code == 200
        finally:
            release.set()
        future.result(timeout=10)
    assert business_service.get_run(trip["id"], run.id, user).status == "cancelled"
    assert business_service.list_versions(trip["id"], user)["versions"] == []
    assert client.get(f"/api/trips/{trip['id']}", headers=headers).json()["status"] == "dissolved"


def test_two_internal_repairs_do_not_publish_failed_plan(monkeypatch, provider):
    trip, [(headers, user)] = room()
    original = provider.generate
    def invalid(context):
        plan = original(context)
        plan.days[0].nodes[0].end_time = "99:99"
        return plan
    monkeypatch.setattr(provider, "generate", invalid)
    run = start(trip, headers)
    assert run["status"] == "failed"
    assert run["retry_count"] == 2
    assert any(i["code"] == "invalid_time_format" for i in run["validation_issues"])
    assert business_service.list_versions(trip["id"], user)["versions"] == []
    assert client.get(f"/api/trips/{trip['id']}", headers=headers).json()["status"] == "collecting"
    monkeypatch.setattr(provider, "generate", original)
    assert start(trip, headers)["status"] == "completed"


def test_decision_consensus_interpret_confirm_resume(monkeypatch, provider):
    trip, [(headers, user)] = room()
    original = provider.generate
    def needs_decision(context):
        if not context.decisions:
            return [DecisionQuestion(question="上午去哪？", options=["博物馆", "公园"])]
        assert all(d.status == "confirmed" for d in context.decisions)
        return original(context)
    monkeypatch.setattr(provider, "generate", needs_decision)
    base = f"/api/trips/{trip['id']}"
    assert start(trip, headers)["status"] == "waiting_for_organizer"
    decision = client.get(base + "/decisions", headers=headers).json()[0]
    path = base + f"/decisions/{decision['id']}"
    assert client.post(path + "/confirm", headers=headers, json={"expected_revision": 1, "acknowledged": True}).status_code == 409
    response = client.post(path + "/consensus", headers=headers, json={
        "request_id": str(uuid4()), "expected_revision": 0, "content": "大家同意博物馆",
    })
    assert response.status_code == 202
    decision = client.get(base + "/decisions", headers=headers).json()[0]
    assert decision["status"] == "interpreted"
    assert client.post(path + "/confirm", headers=headers, json={"expected_revision": 1, "acknowledged": True}).status_code == 200
    assert start(trip, headers)["status"] == "completed"


def test_missing_provider_is_explicit_and_preserves_state(monkeypatch):
    trip, [(headers, user)] = room()
    monkeypatch.setattr(business_service, "provider", None)
    response = client.post(f"/api/trips/{trip['id']}/planning-runs", headers=headers, json={"request_id": str(uuid4())})
    assert response.status_code == 503
    assert client.get(f"/api/trips/{trip['id']}", headers=headers).json()["status"] == "collecting"


def test_expired_task_allows_retry_and_discards_old_result():
    trip, [(headers, user)] = room()
    old = business_service.start_run(trip["id"], user, RunRequest(request_id=str(uuid4())))
    with business_service.store.transaction(trip["id"]) as (_, state):
        state.runs[old.id].created_at -= timedelta(seconds=181)
    assert business_service.get_run(trip["id"], old.id, user).status == "failed"
    retry = business_service.start_run(trip["id"], user, RunRequest(request_id=str(uuid4())))
    business_service.execute_run(trip["id"], old.id)
    assert business_service.get_run(trip["id"], retry.id, user).status == "pending"
    business_service.execute_run(trip["id"], retry.id)
    assert business_service.get_run(trip["id"], retry.id, user).status == "completed"
    assert len(business_service.list_versions(trip["id"], user)["versions"]) == 1


def test_preplanning_manual_edit_and_member_confirmation_are_rejected():
    trip, people = room(2)
    (headers, user), (member_headers, _) = people
    assert start(trip, headers)["status"] == "completed"
    plan = plan_for(trip, headers)
    base = f"/api/trips/{trip['id']}"
    assert client.put(base + "/plans/current", headers=headers, json={
        "plan_id": plan["id"], "expected_manual_revision": 0, "plan": plan,
    }).status_code == 409
    assert client.post(base + "/confirm", headers=member_headers, json={
        "plan_id": plan["id"], "direct_lock": True, "acknowledged": True,
    }).status_code == 403
    assert client.post(base + "/revise", headers=member_headers, json={
        "request_id": str(uuid4()), "expected_version": 1,
    }).status_code == 403


def test_documented_mock_template_smoke(monkeypatch):
    from app.services.planning_port import LegacyMockProvider
    monkeypatch.setattr(business_service, "provider", LegacyMockProvider())
    headers, _ = login()
    response = client.post("/api/trips", headers=headers, json={
        "title": "四天模板联调", "start_date": "2099-01-01", "start_time": "08:00",
        "end_date": "2099-01-04", "end_time": "23:59", "cities": ["广州", "佛山", "顺德"],
    })
    assert response.status_code == 201
    trip = response.json()
    assert client.put(f"/api/trips/{trip['id']}/preferences/me", headers=headers, json={
        "budget": 5000, "pace": "balanced", "submitted": True,
    }).status_code == 200
    run = start(trip, headers)
    assert run["status"] == "completed", run
    assert run["provider"] == "mock-template"
    assert "Mock" in plan_for(trip, headers)["warnings"][0]


def test_confirmation_warning_preview_cancel_and_acknowledge():
    trip, [(headers, user)] = room()
    assert start(trip, headers)["status"] == "completed"
    base = f"/api/trips/{trip['id']}"
    plan = plan_for(trip, headers)
    assert feedback(trip, headers, plan).status_code == 200
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    assert preview["requires_warning_acknowledgement"] is True
    assert preview["warnings"]
    # Reading the popup and cancelling it must not confirm or alter the plan.
    assert client.get(base, headers=headers).json()["status"] == "reviewing"
    assert client.get(base + "/plans/versions", headers=headers).json()["confirmation"] is None
    body = {"plan_id": plan["id"]}
    rejected = client.post(base + "/confirm", headers=headers, json=body)
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "warning_acknowledgement_required"
    assert rejected.json()["detail"]["warnings"] == preview["warnings"]
    assert client.get(base, headers=headers).json()["status"] == "reviewing"
    body.update(acknowledged_warnings=True, warnings_token=preview["warnings_token"])
    confirmed = client.post(base + "/confirm", headers=headers, json=body)
    assert confirmed.status_code == 200
    assert confirmed.json()["acknowledged_warnings"] is True
    assert confirmed.json()["warnings"] == preview["warnings"]
    assert plan_for(trip, headers)["warnings"] == plan["warnings"]
    # A retry returns the original record, without changing the acknowledgement time.
    assert client.post(base + "/confirm", headers=headers, json=body).json() == confirmed.json()


def test_warning_acknowledgement_cannot_bypass_other_confirmation_rules():
    trip, people = room(2)
    (headers, user), (member_headers, member) = people
    outsider, _ = login()
    assert start(trip, headers)["status"] == "completed"
    base = f"/api/trips/{trip['id']}"
    plan = plan_for(trip, headers)
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    assert client.get(base + "/confirmation-preview").status_code == 401
    for denied in (member_headers, outsider):
        assert client.get(base + "/confirmation-preview", headers=denied).status_code == 403
    body = {"plan_id": plan["id"], "acknowledged_warnings": True,
            "warnings_token": preview["warnings_token"]}
    assert client.post(base + "/confirm", headers=member_headers, json=body).status_code == 403
    assert client.post(base + "/confirm", headers=headers, json=body).json()["detail"]["code"] == "not_unanimous"
    body["direct_lock"] = True
    assert client.post(base + "/confirm", headers=headers, json=body).json()["detail"]["code"] == "acknowledgement_required"
    body.update(acknowledged=True, acknowledged_warnings=False)
    assert client.post(base + "/confirm", headers=headers, json=body).json()["detail"]["code"] == "warning_acknowledgement_required"


@pytest.mark.parametrize("change", ["warnings", "revision"])
def test_outdated_warning_popup_requires_reading_again(change):
    trip, [(headers, user)] = room()
    assert start(trip, headers)["status"] == "completed"
    base = f"/api/trips/{trip['id']}"
    plan = plan_for(trip, headers)
    feedback(trip, headers, plan)
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    with business_service.store.transaction(trip["id"]) as (_, state):
        if change == "warnings":
            state.plans[-1].warnings.append("待核实｜交通耗时未知")
        else:
            state.manual_revision += 1
    response = client.post(base + "/confirm", headers=headers, json={
        "plan_id": plan["id"], "acknowledged_warnings": True,
        "warnings_token": preview["warnings_token"], "expected_manual_revision": 0})
    assert response.status_code == 409
    assert client.get(base, headers=headers).json()["status"] == "reviewing"


def test_no_warnings_keeps_existing_confirmation_request_compatible():
    trip, [(headers, user)] = room()
    assert start(trip, headers)["status"] == "completed"
    base = f"/api/trips/{trip['id']}"
    with business_service.store.transaction(trip["id"]) as (_, state):
        state.plans[-1].warnings = []
    plan = plan_for(trip, headers)
    feedback(trip, headers, plan)
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    assert preview["requires_warning_acknowledgement"] is False
    response = client.post(base + "/confirm", headers=headers, json={"plan_id": plan["id"]})
    assert response.status_code == 200
    assert response.json()["warnings"] == []
    assert response.json()["acknowledged_warnings"] is False


def test_old_confirmation_records_load_without_invented_acknowledgement():
    from app.schemas.business import ConfirmationRecord
    record = ConfirmationRecord.model_validate({
        "plan_id": "old-v1", "user_id": "owner", "direct_lock": False, "unanimous": True})
    assert record.acknowledged_warnings is False
    assert record.warnings == []
    assert record.warnings_token is None


def test_cost_status_visible_on_plan_preview_and_after_confirmation(monkeypatch, provider):
    original = provider.generate
    def with_unknown_cost(context):
        plan = original(context)
        plan.warnings = ["待核实｜部分门票费用未知"]
        return plan
    monkeypatch.setattr(provider, "generate", with_unknown_cost)
    trip, [(headers, user)] = room()
    run = start(trip, headers)
    assert run["status"] == "completed"
    assert any(i["code"] == "cost_unverified" for i in run["validation_issues"])
    base = f"/api/trips/{trip['id']}"
    plan = plan_for(trip, headers)
    assert plan["cost_status"] == "unverified"
    assert plan["budget_status"] == "undetermined"
    assert plan["estimated_cost_per_member"] == 100
    feedback(trip, headers, plan)
    preview = client.get(base + "/confirmation-preview", headers=headers).json()
    assert preview["cost_status"] == plan["cost_status"]
    assert preview["cost_warnings"] == plan["cost_warnings"]
    response = client.post(base + "/confirm", headers=headers, json={
        "plan_id": plan["id"], "acknowledged_warnings": True, "warnings_token": preview["warnings_token"]})
    assert response.status_code == 200
    after = plan_for(trip, headers)
    assert after["cost_status"] == "unverified"
    assert after["budget_status"] == "undetermined"
    historical = client.get(base + "/plans/versions/1", headers=headers).json()["plan"]
    assert historical["cost_warnings"] == plan["cost_warnings"]
