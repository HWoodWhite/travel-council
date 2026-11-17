import hashlib
import os
import re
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
    def development_accounts(self):
        if os.getenv("AUTH_DEV_MODE", "").strip() != "1":
            raise AuthenticationError("只有显式开启的本地开发环境可以选择已有测试账号")
        return [{"identity_key": "local-user:" + row["openid"][4:],
                 "nickname": row["nickname"], "user_id": row["id"]}
                for row in sqlite_repository.list_development_accounts()
                if re.fullmatch(r"dev:[a-f0-9]{24}", row["openid"])]

    def auth_mode(self) -> str:
        configured = bool(os.getenv("WECHAT_APP_ID", "").strip()
                          and os.getenv("WECHAT_APP_SECRET", "").strip())
        return "wechat" if configured and os.getenv("AUTH_DEV_MODE", "").strip() != "1" else "development"

    def login_with_wechat(self, payload: WechatLoginPayload) -> AuthResponse:
        openid = self._resolve_openid(payload)
        user = sqlite_repository.get_user_by_openid(openid)
        if user is None:
            user = sqlite_repository.create_user(f"user-{uuid4().hex[:12]}", openid)

        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + timedelta(days=30)
        sqlite_repository.save_session(token, user.id, expires_at)
        return AuthResponse(access_token=token, user=user, auth_mode=self.auth_mode())

    def logout(self, token: str) -> None:
        sqlite_repository.delete_session(token)

    def get_user_by_token(self, token: str) -> Optional[User]:
        return sqlite_repository.get_user_by_session(token)

    def _resolve_openid(self, payload: WechatLoginPayload) -> str:
        if payload.device_id.startswith("local-user:"):
            # This is an explicit local testing selector, never a production
            # identity or a way to create/impersonate an arbitrary user ID.
            if os.getenv("AUTH_DEV_MODE", "").strip() != "1":
                raise AuthenticationError("当前环境不允许选择本地测试账号")
            digest = payload.device_id.removeprefix("local-user:")
            if not re.fullmatch(r"[a-f0-9]{24}", digest):
                raise AuthenticationError("本地测试账号标识无效")
            openid = "dev:" + digest
            if sqlite_repository.get_user_by_openid(openid) is None:
                raise AuthenticationError("该本地测试账号不存在，请重新读取账号列表")
            return openid
        app_id = os.getenv("WECHAT_APP_ID", "").strip()
        app_secret = os.getenv("WECHAT_APP_SECRET", "").strip()
        if self.auth_mode() == "wechat":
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
