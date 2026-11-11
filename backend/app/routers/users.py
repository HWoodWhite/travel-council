import base64
import binascii
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_current_user
from ..repositories import sqlite_repository
from ..schemas import AvatarUpload, User, UserUpdate


router = APIRouter(prefix="/api/users", tags=["users"])
AVATAR_DIR = Path(__file__).resolve().parents[2] / "data" / "avatars"
AVATAR_DIR.mkdir(parents=True, exist_ok=True)
DATA_URL_PATTERN = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", re.DOTALL)


def user_for_client(user: User) -> User:
    """Inline local avatars so phones can display files hosted on the developer Mac."""
    avatar_url = user.avatar_url
    if os.getenv("AUTH_DEV_MODE", "1") != "1" or not avatar_url or not avatar_url.startswith("/static/avatars/"):
        return user
    path = AVATAR_DIR / Path(avatar_url).name
    if not path.exists():
        return user
    suffix = path.suffix.lower()
    mime = "image/png" if suffix == ".png" else "image/webp" if suffix == ".webp" else "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    return user.model_copy(update={"avatar_url": data_url})


@router.get("/me", response_model=User)
def get_me(current_user: User = Depends(get_current_user)):
    return user_for_client(current_user)


@router.put("/me", response_model=User)
def update_me(payload: UserUpdate, current_user: User = Depends(get_current_user)):
    nickname = payload.nickname.strip()
    if not nickname:
        raise HTTPException(status_code=422, detail="昵称不能为空")
    return user_for_client(sqlite_repository.update_user(current_user.id, nickname, gender=payload.gender))


@router.post("/me/avatar", response_model=User)
def upload_avatar(payload: AvatarUpload, current_user: User = Depends(get_current_user)):
    match = DATA_URL_PATTERN.match(payload.data_url)
    if not match:
        raise HTTPException(status_code=422, detail="头像格式不正确")
    extension = "jpg" if match.group(1) in {"jpeg", "jpg"} else match.group(1)
    try:
        content = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError) as error:
        raise HTTPException(status_code=422, detail="头像内容无法读取") from error
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="头像不能超过 2MB")

    filename = f"{current_user.id}-{uuid4().hex[:8]}.{extension}"
    (AVATAR_DIR / filename).write_bytes(content)
    return user_for_client(sqlite_repository.update_user(
        current_user.id,
        current_user.nickname,
        avatar_url=f"/static/avatars/{filename}",
    ))
