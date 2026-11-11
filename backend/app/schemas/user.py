from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class User(BaseModel):
    id: str
    nickname: str = "微信用户"
    avatar_url: Optional[str] = None
    gender: Optional[Literal["female", "male"]] = None
    created_at: datetime
    updated_at: datetime


class UserUpdate(BaseModel):
    nickname: str = Field(min_length=1, max_length=20)
    gender: Optional[Literal["female", "male"]] = None


class AvatarUpload(BaseModel):
    data_url: str
