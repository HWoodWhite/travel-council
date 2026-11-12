from fastapi import APIRouter, Depends, Query

from ..schemas import FeedbackPayload
from ..schemas import User
from ..dependencies import get_current_user
from ..services.business_service import business_service
from ..schemas.business import FeedbackOverview, FeedbackRecord


router = APIRouter(prefix="/api/trips", tags=["feedback"])


@router.post("/{trip_id}/feedback", response_model=FeedbackRecord)
def submit_feedback(trip_id: str, payload: FeedbackPayload, user: User = Depends(get_current_user)):
    return business_service.submit_feedback(trip_id, user, payload)


@router.get("/{trip_id}/feedback/me", response_model=FeedbackRecord | None)
def get_my_feedback(trip_id: str, version: int | None = Query(default=None, ge=1, le=3), user: User = Depends(get_current_user)):
    return business_service.get_feedback(trip_id, user, own=True, version=version)


@router.get("/{trip_id}/feedback", response_model=FeedbackOverview)
def get_feedback(trip_id: str, version: int | None = Query(default=None, ge=1, le=3), user: User = Depends(get_current_user)):
    return business_service.get_feedback(trip_id, user, version=version)
