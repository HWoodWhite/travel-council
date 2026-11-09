from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_demo_trip_and_plan_flow():
    trip_response = client.get("/api/trips/demo-trip")
    assert trip_response.status_code == 200
    assert len(trip_response.json()["cities"]) == 3

    plan_response = client.post("/api/trips/demo-trip/generate")
    assert plan_response.status_code == 200
    assert len(plan_response.json()["plans"]) == 2
    assert len(plan_response.json()["plans"][0]["days"]) == 4

