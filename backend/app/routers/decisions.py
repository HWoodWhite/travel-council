from fastapi import APIRouter, HTTPException

from ..schemas import DecisionConfirmation


router = APIRouter(prefix="/api/trips", tags=["organizer decisions"])


@router.get("/{trip_id}/decisions", status_code=501)
def list_decisions(trip_id: str):
    raise HTTPException(status_code=501, detail="待决策事项接口等待 AI 与后端成员实现")


@router.post("/{trip_id}/decisions/{decision_id}/confirm", status_code=501)
def confirm_decision(trip_id: str, decision_id: str, payload: DecisionConfirmation):
    raise HTTPException(status_code=501, detail="协商结论确认接口等待 AI 与后端成员实现")
