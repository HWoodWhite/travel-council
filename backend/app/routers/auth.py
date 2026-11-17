from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials

from ..dependencies import bearer_scheme
from ..schemas import AuthResponse, WechatLoginPayload
from ..services.auth_service import AuthenticationError, auth_service


router = APIRouter(prefix="/api/auth", tags=["authentication"])


@router.get("/config")
def auth_config():
    return {"mode": auth_service.auth_mode()}


@router.get("/development/accounts")
def development_accounts():
    try:
        return {"accounts": auth_service.development_accounts()}
    except AuthenticationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


@router.post("/logout", status_code=204)
def logout(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="请先登录")
    # Idempotently revoke only this bearer, preserving the account and its trips.
    auth_service.logout(credentials.credentials)
    return Response(status_code=204)


@router.post("/wechat", response_model=AuthResponse)
def login_with_wechat(payload: WechatLoginPayload):
    try:
        return auth_service.login_with_wechat(payload)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
