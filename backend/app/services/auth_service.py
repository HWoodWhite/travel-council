import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

import httpx

from ..repositories import sqlite_repository
from ..schemas import AuthResponse, User, WechatLoginPayload


class AuthenticationError(ValueError):
    pass


class AuthService:
    def login_with_wechat(self, payload: WechatLoginPayload) -> AuthResponse:
        openid = self._resolve_openid(payload)
        user = sqlite_repository.get_user_by_openid(openid)
        if user is None:
            user = sqlite_repository.create_user(f"user-{uuid4().hex[:12]}", openid)

        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        sqlite_repository.save_session(token, user.id, expires_at)
        return AuthResponse(access_token=token, user=user)

    def get_user_by_token(self, token: str) -> Optional[User]:
        return sqlite_repository.get_user_by_session(token)

    def _resolve_openid(self, payload: WechatLoginPayload) -> str:
        app_id = os.getenv("WECHAT_APP_ID", "").strip()
        app_secret = os.getenv("WECHAT_APP_SECRET", "").strip()
        force_dev = os.getenv("AUTH_DEV_MODE", "").strip() == "1"

        if app_id and app_secret and not force_dev:
            try:
                response = httpx.get(
                    "https://api.weixin.qq.com/sns/jscode2session",
                    params={
                        "appid": app_id,
                        "secret": app_secret,
                        "js_code": payload.code,
                        "grant_type": "authorization_code",
                    },
                    timeout=8,
                )
                response.raise_for_status()
                result = response.json()
            except (httpx.HTTPError, ValueError) as error:
                raise AuthenticationError("暂时无法连接微信登录服务") from error
            if not result.get("openid"):
                raise AuthenticationError(result.get("errmsg", "微信登录凭证无效"))
            return str(result["openid"])

        # Local development uses a stable device id, so restarting the app does
        # not create a new user every time wx.login returns a different code.
        digest = hashlib.sha256(payload.device_id.encode("utf-8")).hexdigest()[:24]
        return f"dev:{digest}"


auth_service = AuthService()
