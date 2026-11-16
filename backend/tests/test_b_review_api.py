"""B review endpoint tests. No network, no API key, no new dependency."""
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import Plan, PlanDay, PlanResponse, TimelineNode
from app.services.business_service import BusinessError, business_service

client = TestClient(app)


def headers():
    response = client.post("/api/auth/wechat", json={"code": "test", "device_id": str(uuid4())})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def sample_plan():
    return Plan(
        id="p-v1", trip_id="t1", version=1, name="测试行程", score=80,
        estimated_cost_per_member=20.0, pace="balanced", summary="",
        days=[PlanDay(day=1, city="广州", theme="文化", nodes=[
            TimelineNode(id="n1", poi_id="gz-gd-museum", type="poi", city="广州",
                         title="广东省博物馆", start_time="09:30", end_time="11:30",
                         estimated_cost=20.0, description=""),
        ])],
    )


def test_plan_endpoint_requires_auth():
    assert client.get("/api/trips/t1/review/plan").status_code == 401


def test_plan_endpoint_returns_structured_explanation(monkeypatch):
    monkeypatch.setattr(business_service, "get_plan",
                        lambda *a, **k: PlanResponse(trip_id="t1", version=1, plan=sample_plan()))
    response = client.get("/api/trips/t1/review/plan", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert data["days"][0]["node_count"] == 1
    assert data["estimated_cost_per_member_cny"] == 20.0


def test_feedback_endpoint_returns_traceable_items(monkeypatch):
    record = {"decision": "needs_changes", "content": "希望少走路",
              "user_id": "u2", "version": 1, "node_id": "n1"}
    monkeypatch.setattr(business_service, "get_feedback", lambda *a, **k: {
        "version": 1, "feedback": [record], "pending_member_ids": ["u3"]})
    response = client.get("/api/trips/t1/review/feedback", headers=headers())
    assert response.status_code == 200
    data = response.json()
    assert data["pending_member_ids"] == ["u3"]
    assert data["change_items"][0]["original_text"] == "希望少走路"
    assert data["change_items"][0]["source_user_id"] == "u2"


def test_feedback_endpoint_propagates_c_permission_error(monkeypatch):
    def denied(*args, **kwargs):
        raise BusinessError(409, "own_feedback_required", "请先提交自己的反馈")

    monkeypatch.setattr(business_service, "get_feedback", denied)
    response = client.get("/api/trips/t1/review/feedback", headers=headers())
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "own_feedback_required"


def test_interpret_endpoint_returns_bounded_text(monkeypatch):
    monkeypatch.setattr(business_service, "get_decisions", lambda *a, **k: [])
    response = client.post("/api/trips/t1/review/interpret", headers=headers(), json={
        "question": "去哪个博物馆？", "options": ["广东省博物馆", "陈家祠"],
        "content": "大家同意去省博"})
    assert response.status_code == 200
    text = response.json()["interpretation"]
    assert 0 < len(text) <= 4000 and "未自动修改" in text


def test_interpret_endpoint_enforces_organizer(monkeypatch):
    def denied(*args, **kwargs):
        raise BusinessError(403, "organizer_required", "此操作仅限发起人")

    monkeypatch.setattr(business_service, "get_decisions", denied)
    response = client.post("/api/trips/t1/review/interpret", headers=headers(), json={
        "question": "去哪个？", "content": "就这个"})
    assert response.status_code == 403


def test_interpret_endpoint_rejects_empty_content():
    response = client.post("/api/trips/t1/review/interpret", headers=headers(), json={
        "question": "去哪个？", "content": "   "})
    assert response.status_code == 422
