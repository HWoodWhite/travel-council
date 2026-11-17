from fastapi.testclient import TestClient
import pytest

from app.main import app

client = TestClient(app)


def login(device="logout-test-primary"):
    response = client.post("/api/auth/wechat", json={"code": "test", "device_id": device})
    assert response.status_code == 200
    data = response.json()
    return data, {"Authorization": f"Bearer {data['access_token']}"}


def test_logout_revokes_only_current_session_and_preserves_account_and_trip():
    first, headers = login()
    second, other_session = login()
    trip = client.post("/api/trips", headers=headers, json={
        "title": "退出登录数据保留检查", "start_date": "2026-12-20", "start_time": "09:00",
        "end_date": "2026-12-22", "end_time": "18:00", "cities": ["上海"],
    })
    assert trip.status_code == 201, trip.text
    trip_id = trip.json()["id"]
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/users/me", headers=headers).status_code == 401
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/users/me", headers=other_session).json()["id"] == first["user"]["id"]
    again, new_headers = login()
    assert again["user"]["id"] == first["user"]["id"] == second["user"]["id"]
    assert client.get(f"/api/trips/{trip_id}", headers=new_headers).status_code == 200


def test_logout_requires_bearer_but_not_account_deletion():
    assert client.post("/api/auth/logout").status_code == 401
    assert client.post("/api/auth/logout", headers={"Authorization": "Basic abc"}).status_code == 401


def test_auth_mode_comes_from_server_configuration(monkeypatch):
    monkeypatch.setenv("AUTH_DEV_MODE", "1")
    assert client.get("/api/auth/config").json() == {"mode": "development"}
    data, _ = login("logout-test-mode")
    assert data["auth_mode"] == "development"
    monkeypatch.setenv("AUTH_DEV_MODE", "0")
    monkeypatch.setenv("WECHAT_APP_ID", "appid-test")
    monkeypatch.setenv("WECHAT_APP_SECRET", "secret-test")
    assert client.get("/api/auth/config").json() == {"mode": "wechat"}


def test_wechat_auth_cannot_use_development_device_id_to_switch_identity(monkeypatch):
    from app.services.auth_service import AuthService
    from app.schemas.auth import WechatLoginPayload

    monkeypatch.setenv("AUTH_DEV_MODE", "0")
    monkeypatch.setenv("WECHAT_APP_ID", "appid-test")
    monkeypatch.setenv("WECHAT_APP_SECRET", "secret-test")
    class Reply:
        def raise_for_status(self):
            pass
        def json(self):
            return {"openid": "same-wechat-openid"}
    monkeypatch.setattr("app.services.auth_service.httpx.get", lambda *a, **k: Reply())
    service = AuthService()
    first = service.login_with_wechat(WechatLoginPayload(code="code-a", device_id="device-one"))
    second = service.login_with_wechat(WechatLoginPayload(code="code-b", device_id="device-two"))
    assert first.user.id == second.user.id
    assert first.auth_mode == second.auth_mode == "wechat"


def test_existing_development_account_selector_restores_old_account_without_original_device_id():
    from app.repositories import sqlite_repository

    original, old_headers = login("legacy-development-account-device")
    sqlite_repository.update_user(original["user"]["id"], "旧上海账号")
    trip = client.post("/api/trips", headers=old_headers, json={
        "title": "旧账号保留旅行", "start_date": "2026-12-20", "start_time": "09:00",
        "end_date": "2026-12-22", "end_time": "18:00", "cities": ["上海"],
    })
    assert trip.status_code == 201
    accounts = client.get("/api/auth/development/accounts")
    assert accounts.status_code == 200
    account = next(item for item in accounts.json()["accounts"] if item["user_id"] == original["user"]["id"])
    assert account["nickname"] == "旧上海账号"
    restored, headers = login(account["identity_key"])
    assert restored["user"]["id"] == original["user"]["id"]
    assert client.get(f"/api/trips/{trip.json()['id']}", headers=headers).status_code == 200
    assert client.get("/api/users/me", headers=old_headers).status_code == 200, "switching must not revoke any old session"


@pytest.mark.parametrize("flag", [None, "0"])
def test_existing_account_selectors_require_explicit_dev_flag_even_without_wechat_configuration(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv("AUTH_DEV_MODE", raising=False)
    else:
        monkeypatch.setenv("AUTH_DEV_MODE", flag)
    monkeypatch.setenv("WECHAT_APP_ID", "")
    monkeypatch.setenv("WECHAT_APP_SECRET", "")
    assert client.get("/api/auth/development/accounts").status_code == 403
    response = client.post("/api/auth/wechat", json={"code": "test", "device_id": "local-user:" + "a" * 24})
    assert response.status_code == 401


def test_formal_wechat_mode_rejects_development_selector_without_calling_wechat(monkeypatch):
    monkeypatch.setenv("AUTH_DEV_MODE", "0")
    monkeypatch.setenv("WECHAT_APP_ID", "appid-test")
    monkeypatch.setenv("WECHAT_APP_SECRET", "secret-test")
    monkeypatch.setattr("app.services.auth_service.httpx.get", lambda *a, **k: pytest.fail("Development selectors must never reach WeChat"))
    assert client.get("/api/auth/development/accounts").status_code == 403
    assert client.post("/api/auth/wechat", json={"code": "test", "device_id": "local-user:" + "a" * 24}).status_code == 401


def test_development_list_and_selector_exclude_formal_users_and_never_create_arbitrary_ids():
    from app.repositories import sqlite_repository

    formal = sqlite_repository.create_user("formal-not-selectable-user", "formal-wechat-openid-not-development")
    listing = client.get("/api/auth/development/accounts").json()["accounts"]
    assert all(account["user_id"] != formal.id for account in listing)
    before = sqlite_repository.connection.execute("SELECT count(*) FROM users").fetchone()[0]
    for key in ("local-user:" + "f" * 24, "local-user:" + formal.id, "local-user:bad-key"):
        assert client.post("/api/auth/wechat", json={"code": "test", "device_id": key}).status_code == 401
    after = sqlite_repository.connection.execute("SELECT count(*) FROM users").fetchone()[0]
    assert before == after
