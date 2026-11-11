from fastapi import APIRouter, Depends, HTTPException

from ..dependencies import get_current_user
from ..schemas import PlanResponse, User
from ..services import PlanNotFoundError, TripNotFoundError, trip_service, workflow_service


router = APIRouter(prefix="/api/trips", tags=["plans"])


@router.post("/{trip_id}/generate", response_model=PlanResponse)
def generate_plan(trip_id: str, force: bool = False, current_user: User = Depends(get_current_user)):
    try:
        trip = trip_service.get_trip_for_user(trip_id, current_user)
        if trip.id != "demo-trip" and trip.organizer_id != current_user.id:
            raise PermissionError(trip_id)
        pending = [member for member in trip.members if not member.submitted]
        if trip.id != "demo-trip" and pending and not force:
            raise HTTPException(status_code=409, detail=f"还有 {len(pending)} 名成员未提交需求")
        return workflow_service.generate_plan(trip_id)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行房间不存在") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你还没有加入这场旅行") from error


@router.get("/{trip_id}/plans", response_model=PlanResponse)
def get_current_plan(trip_id: str, current_user: User = Depends(get_current_user)):
    try:
        trip_service.get_trip_for_user(trip_id, current_user)
        return workflow_service.get_current_plan(trip_id)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行房间不存在") from error
    except PlanNotFoundError as error:
        raise HTTPException(status_code=404, detail="当前还没有已生成的行程") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你还没有加入这场旅行") from error
