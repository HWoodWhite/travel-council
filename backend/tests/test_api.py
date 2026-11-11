from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def auth_headers(device_id: str = "test-device-primary"):
    response = client.post(
        "/api/auth/wechat",
        json={"code": "test-code", "device_id": device_id},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_demo_trip_and_plan_flow():
    headers = auth_headers()
    trip_response = client.get("/api/trips/demo-trip", headers=headers)
    assert trip_response.status_code == 200
    assert len(trip_response.json()["cities"]) == 3

    plan_response = client.post("/api/trips/demo-trip/generate", headers=headers)
    assert plan_response.status_code == 200
    assert len(plan_response.json()["plan"]["days"]) == 4

    current_response = client.get("/api/trips/demo-trip/plans", headers=headers)
    assert current_response.status_code == 200
    assert current_response.json()["plan"]["name"] == "AI 协调行程"


def test_create_trip():
    headers = auth_headers("test-device-organizer")
    response = client.post(
        "/api/trips",
        headers=headers,
        json={
            "title": "周末岭南之旅",
            "start_date": "2026-11-20",
            "start_time": "13:30",
            "end_date": "2026-11-22",
            "end_time": "18:00",
            "cities": ["广州", "佛山"],
            "organizer_nickname": "Lynn",
        },
    )

    assert response.status_code == 201
    trip = response.json()
    assert trip["title"] == "周末岭南之旅"
    assert trip["start_time"] == "13:30"
    assert trip["end_time"] == "18:00"
    assert trip["days"] == 3
    assert len(trip["cities"]) == 2
    assert trip["cities"][0]["day_start"] is None
    assert trip["members"][0]["role"] == "organizer"
    assert len(trip["invite_code"]) == 6

    saved_response = client.get(f"/api/trips/{trip['id']}", headers=headers)
    assert saved_response.status_code == 200

    list_response = client.get("/api/trips", headers=headers)
    assert list_response.status_code == 200
    assert trip["id"] in [item["id"] for item in list_response.json()]

    member_headers = auth_headers("test-device-member")
    join_response = client.post(
        "/api/trips/join",
        headers=member_headers,
        json={"invite_code": trip["invite_code"], "nickname": "新成员"},
    )
    assert join_response.status_code == 200
    assert join_response.json()["status"] == "joined"
    assert len(join_response.json()["trip"]["members"]) == 2

    member_list = client.get("/api/trips", headers=member_headers)
    assert trip["id"] in [item["id"] for item in member_list.json()]

    member_id = join_response.json()["trip"]["members"][-1]["id"]
    submitted = client.put(
        f"/api/trips/{trip['id']}/preferences/me",
        headers=member_headers,
        json={"budget": 800, "pace": "balanced", "submitted": True},
    )
    assert submitted.status_code == 200
    kicked = client.delete(f"/api/trips/{trip['id']}/members/{member_id}", headers=headers)
    assert kicked.status_code == 200
    assert client.get(f"/api/trips/{trip['id']}", headers=member_headers).status_code == 403
    assert trip["id"] not in [item["id"] for item in client.get("/api/trips", headers=member_headers).json()]

    rejoin = client.post("/api/trips/join", headers=member_headers, json={"invite_code": trip["invite_code"], "nickname": "新成员"})
    assert rejoin.json()["status"] == "pending"
    requests = client.get(f"/api/trips/{trip['id']}/join-requests", headers=headers)
    assert requests.json()[0]["user_id"] == member_id
    approved = client.post(f"/api/trips/{trip['id']}/join-requests/{member_id}?approve=true", headers=headers)
    assert approved.status_code == 200
    assert client.get(f"/api/trips/{trip['id']}", headers=member_headers).status_code == 200


def test_profile_update_and_auth_required():
    assert client.get("/api/trips").status_code == 401
    headers = auth_headers("test-device-profile")

    update_response = client.put(
        "/api/users/me", headers=headers, json={"nickname": "Lynn", "gender": "female"}
    )
    assert update_response.status_code == 200
    assert update_response.json()["nickname"] == "Lynn"
    assert update_response.json()["gender"] == "female"

    me_response = client.get("/api/users/me", headers=headers)
    assert me_response.status_code == 200
    assert me_response.json()["nickname"] == "Lynn"
    assert me_response.json()["gender"] == "female"


def test_user_can_archive_ended_trip_and_restore_from_recycle_bin():
    headers = auth_headers("test-device-archive")
    trip_response = client.post(
        "/api/trips",
        headers=headers,
        json={
            "title": "可移除旅行",
            "start_date": "2020-12-10",
            "start_time": "09:00",
            "end_date": "2020-12-11",
            "end_time": "18:00",
            "cities": ["广州"],
            "organizer_nickname": "归档测试员",
        },
    )
    trip = trip_response.json()
    assert client.delete(f"/api/trips/{trip['id']}/members/me", headers=headers).status_code == 204
    assert trip["id"] not in [item["id"] for item in client.get("/api/trips", headers=headers).json()]
    recycle = client.get("/api/trips/recycle-bin", headers=headers)
    assert trip["id"] in [item["trip"]["id"] for item in recycle.json()]
    restored = client.post(f"/api/trips/{trip['id']}/restore", headers=headers)
    assert restored.status_code == 200
    assert trip["id"] in [item["id"] for item in client.get("/api/trips", headers=headers).json()]


def test_member_can_save_and_submit_own_travel_needs():
    headers = auth_headers("test-device-preference")
    client.put("/api/users/me", headers=headers, json={"nickname": "偏好测试员"})
    trip_response = client.post(
        "/api/trips",
        headers=headers,
        json={
            "title": "需求收集测试",
            "start_date": "2026-12-01",
            "start_time": "09:00",
            "end_date": "2026-12-02",
            "end_time": "18:00",
            "cities": ["广州"],
            "organizer_nickname": "偏好测试员",
        },
    )
    trip_id = trip_response.json()["id"]
    payload = {
        "budget": 1200,
        "pace": "balanced",
        "interests": ["历史文化", "美食"],
        "must_visit": ["陈家祠"],
        "avoid": ["高空项目"],
        "available_from": "2026-12-01 09:00",
        "available_until": "2026-12-02 18:00",
        "walking_limit_minutes": 60,
        "dietary_restrictions": ["不吃辣"],
        "accessibility_needs": "需要午休",
        "note": "第二天下午放松一些",
        "submitted": True,
    }
    save_response = client.put(
        f"/api/trips/{trip_id}/preferences/me", headers=headers, json=payload
    )
    assert save_response.status_code == 200
    assert save_response.json()["submitted"] is True

    get_response = client.get(
        f"/api/trips/{trip_id}/preferences/me", headers=headers
    )
    assert get_response.status_code == 200
    assert get_response.json()["must_visit"] == ["陈家祠"]

    room_response = client.get(f"/api/trips/{trip_id}", headers=headers)
    assert room_response.json()["members"][0]["submitted"] is True

