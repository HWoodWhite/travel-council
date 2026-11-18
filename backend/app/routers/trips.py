from typing import List

from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_current_user
from ..schemas import Trip, TripCreate, User
from ..schemas.trip import TripListItem
from ..services import TripNotFoundError, trip_service
from ..services.business_service import business_store


router = APIRouter(prefix="/api/trips", tags=["trips"])


@router.get("", response_model=List[TripListItem])
def list_trips(current_user: User = Depends(get_current_user)):
    progress = business_store.list_plan_progress(current_user.id)
    trips = []
    for trip in trip_service.list_trips(current_user):
        version, status = progress.get(trip.id, (None, None))
        trips.append(TripListItem(**trip.model_dump(), published_version=version, latest_planning_status=status))
    return trips


@router.post("", response_model=Trip, status_code=201)
def create_trip(payload: TripCreate, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.create_trip(payload, current_user)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/recycle-bin")
def list_recycle_bin(current_user: User = Depends(get_current_user)):
    return trip_service.list_recycle_bin(current_user)


@router.post("/{trip_id}/restore", response_model=Trip)
def restore_trip(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.restore_trip_for_user(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="记录已超过14天或不存在") from error


@router.post("/{trip_id}/dissolve", response_model=Trip)
def dissolve_trip(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.dissolve_trip(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="只有发起人可以解散队伍") from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/{trip_id}", response_model=Trip)
def get_trip(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        return trip_service.get_trip_for_user(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行房间不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你还没有加入这场旅行") from error


@router.delete("/{trip_id}/members/me", status_code=204)
def archive_trip_for_me(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        trip_service.archive_trip_for_user(trip_id, current_user)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行不存在") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你没有加入这场旅行") from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
