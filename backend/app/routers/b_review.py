"""B: read-only Review Agent endpoints.

Privacy: every endpoint reuses C's BusinessService authorization. The feedback
endpoint is only reachable by the organizer after their own feedback (C's
get_feedback rule), so returning the original opinion text and internal user id
there does not widen access. Nothing here writes business state or publishes a
plan version; interpret is a pure text helper.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..agents.review_agent import ReviewAgent
from ..dependencies import get_current_user
from ..schemas import User
from ..services.business_service import business_service

router = APIRouter(prefix="/api/trips", tags=["b-review"])
review_agent = ReviewAgent()


class InterpretationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)
    options: list[str] = Field(default_factory=list, max_length=6)
    content: str = Field(min_length=1, max_length=2000)


@router.get("/{trip_id}/review/plan")
def review_plan(trip_id: str, version: int | None = None, user: User = Depends(get_current_user)):
    """Structured explanation of a published plan; C checks membership."""
    response = business_service.get_plan(trip_id, user, version)
    return review_agent.explain_plan(response.plan)


@router.get("/{trip_id}/review/feedback")
def review_feedback(trip_id: str, version: int | None = None, user: User = Depends(get_current_user)):
    """Traceable change items; C enforces organizer + own-feedback-first."""
    data = business_service.get_feedback(trip_id, user, version=version)
    return {
        "version": data["version"],
        "change_items": review_agent.merge_feedback(data["feedback"]),
        "pending_member_ids": data["pending_member_ids"],
    }


@router.post("/{trip_id}/review/interpret")
def review_interpret(trip_id: str, payload: InterpretationRequest, user: User = Depends(get_current_user)):
    """Pure text interpretation; C enforces organizer, B writes no state."""
    business_service.get_decisions(trip_id, user)
    try:
        text = review_agent.interpret_consensus(
            {"question": payload.question, "options": payload.options}, payload.content)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"interpretation": text}
