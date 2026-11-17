from typing import Literal

from pydantic import BaseModel, Field

from .user import User


class WechatLoginPayload(BaseModel):
    code: str = Field(min_length=1)
    device_id: str = Field(min_length=8, max_length=80)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User
    auth_mode: Literal["development", "wechat"] = "wechat"
