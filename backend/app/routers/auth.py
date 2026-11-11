from fastapi import APIRouter, HTTPException

from ..schemas import AuthResponse, WechatLoginPayload
from ..services.auth_service import AuthenticationError, auth_service


router = APIRouter(prefix="/api/auth", tags=["authentication"])


@router.post("/wechat", response_model=AuthResponse)
def login_with_wechat(payload: WechatLoginPayload):
    try:
        return auth_service.login_with_wechat(payload)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
