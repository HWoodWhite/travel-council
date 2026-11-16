from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_current_user
from ..repositories import sqlite_repository
from ..schemas import PreferencePayload, PreferenceRecord, User
from ..services import TripNotFoundError, trip_service


router = APIRouter(prefix="/api/trips", tags=["preferences"])


def require_membership(trip_id: str, current_user: User):
    try:
        return trip_service.get_trip_for_user(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你还没有加入这场旅行") from error


@router.get("/{trip_id}/preferences/me", response_model=Optional[PreferenceRecord])
def get_my_preference(trip_id: str, current_user: User = Depends(get_current_user)):
    require_membership(trip_id, current_user)
    return sqlite_repository.get_preference(trip_id, current_user.id)


@router.put("/{trip_id}/preferences/me", response_model=PreferenceRecord)
def save_my_preference(
    trip_id: str,
    payload: PreferencePayload,
    current_user: User = Depends(get_current_user),
):
    with sqlite_repository.lock:
        trip = require_membership(trip_id, current_user)
        if trip.status not in {"collecting", "ready_to_plan"}:
            raise HTTPException(status_code=409, detail="开始规划后不能修改或补交原始需求")
        existing = sqlite_repository.get_preference(trip_id, current_user.id)
        if existing and existing.submitted:
            raise HTTPException(status_code=409, detail="旅行需求已经提交，不能再次修改")
        if payload.submitted:
            if payload.budget is None or payload.budget <= 0:
                raise HTTPException(status_code=422, detail="提交前请填写旅行预算")
            if payload.pace is None:
                raise HTTPException(status_code=422, detail="提交前请选择旅行节奏")
        return sqlite_repository.save_preference(trip_id, current_user.id, payload)
