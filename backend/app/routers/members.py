from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_current_user
from ..schemas import JoinTripPayload, Trip, User
from ..services import MemberRemovalError, TripFullError, TripNotFoundError, trip_service
from ..services.business_service import business_service


router = APIRouter(prefix="/api/trips", tags=["members"])


@router.post("/join")
def join_trip(payload: JoinTripPayload, current_user: User = Depends(get_current_user)):
    try:
        trip = trip_service.join_trip(payload, current_user)
        return {"status": "joined", "trip": trip} if trip else {"status": "pending", "trip": None}
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="邀请码不存在或已经失效") from error
    except TripFullError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

@router.delete("/{trip_id}/members/{member_id}", response_model=Trip)
def remove_member(trip_id: str, member_id: str, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.remove_member(trip_id, member_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="只有发起人可以踢出成员") from error
    except MemberRemovalError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.delete("/{trip_id}/membership", status_code=204)
def leave_trip(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        business_service.leave_trip(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error


@router.get("/{trip_id}/join-requests")
def list_join_requests(trip_id: str, include_resolved: bool = False, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.list_join_requests(trip_id, current_user, include_resolved)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="只有发起人可以查看加入申请") from error


@router.post("/{trip_id}/join-requests/{member_id}", response_model=Trip)
def review_join_request(trip_id: str, member_id: str, approve: bool, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.review_join_request(trip_id, member_id, approve, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="只有发起人可以审批加入申请") from error
    except (MemberRemovalError, TripFullError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
