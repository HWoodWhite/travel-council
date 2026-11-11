from fastapi import APIRouter, HTTPException

from ..schemas import FeedbackPayload


router = APIRouter(prefix="/api/trips", tags=["feedback"])


@router.post("/{trip_id}/feedback", status_code=501)
def submit_feedback(trip_id: str, payload: FeedbackPayload):
    raise HTTPException(status_code=501, detail="成员反馈接口等待后端负责人实现")
