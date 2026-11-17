from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from ..dependencies import get_current_user
from ..schemas import PlanResponse, User
from ..services import PlanNotFoundError, TripNotFoundError, trip_service, workflow_service
from ..schemas.business import (
    ConfirmationPreview, ConfirmationRecord, ConfirmPlan, ManualPlanUpdate, ManualUpdateResponse,
    RunRequest, RunView, VersionOverview,
)
from ..services.business_service import BusinessError, business_service


router = APIRouter(prefix="/api/trips", tags=["plans"])


@router.post("/{trip_id}/generate", response_model=PlanResponse)
def generate_plan(trip_id: str, force: bool = False, current_user: User = Depends(get_current_user)):
    if trip_id != "demo-trip":
        # Compatibility path for the existing frontend. New clients should use
        # planning-runs (202), because the frontend timeout is only 15 seconds.
        run = business_service.start_run(trip_id, current_user, RunRequest(
            request_id=f"legacy-v1-{trip_id}", expected_version=0, force=force,
        ))
        business_service.execute_run(trip_id, run.id)
        run = business_service.get_run(trip_id, run.id, current_user)
        if run.status != "completed":
            raise BusinessError(409, "planning_not_completed", "请改用 planning-runs 接口查看任务和协商状态")
        return business_service.get_plan(trip_id, current_user)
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
    if trip_id != "demo-trip":
        return business_service.get_plan(trip_id, current_user)
    try:
        trip_service.get_trip_for_user(trip_id, current_user)
        return workflow_service.get_current_plan(trip_id)
    except TripNotFoundError as error:
        raise HTTPException(status_code=404, detail="旅行房间不存在") from error
    except PlanNotFoundError as error:
        raise HTTPException(status_code=404, detail="当前还没有已生成的行程") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="你还没有加入这场旅行") from error


@router.post("/{trip_id}/planning-runs", status_code=202, response_model=RunView)
def start_planning(trip_id: str, payload: RunRequest, tasks: BackgroundTasks, user: User = Depends(get_current_user)):
    run = business_service.start_run(trip_id, user, payload)
    if run.status == "pending":
        tasks.add_task(business_service.execute_run, trip_id, run.id)
    return run


@router.post("/{trip_id}/revise", status_code=202, response_model=RunView)
def revise_plan(trip_id: str, payload: RunRequest, tasks: BackgroundTasks, user: User = Depends(get_current_user)):
    run = business_service.start_run(trip_id, user, payload, kind="revise")
    if run.status == "pending":
        tasks.add_task(business_service.execute_run, trip_id, run.id)
    return run


@router.get("/{trip_id}/planning-runs/latest", response_model=RunView | None)
def latest_planning_run(trip_id: str, user: User = Depends(get_current_user)):
    return business_service.latest_planning_run(trip_id, user)


@router.get("/{trip_id}/planning-runs/{run_id}", response_model=RunView)
def get_planning_run(trip_id: str, run_id: str, user: User = Depends(get_current_user)):
    return business_service.get_run(trip_id, run_id, user)


@router.get("/{trip_id}/plans/versions", response_model=VersionOverview)
def list_versions(trip_id: str, user: User = Depends(get_current_user)):
    return business_service.list_versions(trip_id, user)


@router.get("/{trip_id}/plans/versions/{version}", response_model=PlanResponse)
def get_version(trip_id: str, version: int, user: User = Depends(get_current_user)):
    return business_service.get_plan(trip_id, user, version)


@router.get("/{trip_id}/confirmation-preview", response_model=ConfirmationPreview)
def preview_confirmation(trip_id: str, user: User = Depends(get_current_user)):
    return business_service.get_confirmation_preview(trip_id, user)


@router.post("/{trip_id}/confirm", response_model=ConfirmationRecord)
def confirm_plan(trip_id: str, payload: ConfirmPlan, user: User = Depends(get_current_user)):
    return business_service.confirm_plan(trip_id, user, payload)


@router.put("/{trip_id}/plans/current", response_model=ManualUpdateResponse)
def update_plan(trip_id: str, payload: ManualPlanUpdate, user: User = Depends(get_current_user)):
    return business_service.update_manual_plan(trip_id, user, payload)
