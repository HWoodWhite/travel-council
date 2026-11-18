from fastapi import APIRouter, BackgroundTasks, Depends

from ..dependencies import get_current_user
from ..schemas import User
from ..schemas.business import ConfirmDecision, ConsensusRequest, DecisionRecord, MemberDecisionView, RunRequest, RunView
from ..services.business_service import business_service


router = APIRouter(prefix="/api/trips", tags=["organizer decisions"])


@router.post("/{trip_id}/revision-discussion", response_model=DecisionRecord)
def start_revision_discussion(trip_id: str, payload: RunRequest, user: User = Depends(get_current_user)):
    return business_service.start_revision_discussion(trip_id, user, payload)


@router.get("/{trip_id}/decisions", response_model=list[DecisionRecord])
def list_decisions(trip_id: str, user: User = Depends(get_current_user)):
    return business_service.get_decisions(trip_id, user)


@router.get("/{trip_id}/decisions/mine", response_model=list[MemberDecisionView])
def list_member_decisions(trip_id: str, user: User = Depends(get_current_user)):
    return business_service.get_member_decisions(trip_id, user)


@router.post("/{trip_id}/decisions/{decision_id}/acknowledge", response_model=MemberDecisionView)
def acknowledge_member_decision(trip_id: str, decision_id: str, payload: ConfirmDecision,
                                user: User = Depends(get_current_user)):
    return business_service.acknowledge_member_decision(trip_id, decision_id, user, payload)


@router.post("/{trip_id}/decisions/{decision_id}/consensus", status_code=202, response_model=RunView)
def submit_consensus(trip_id: str, decision_id: str, payload: ConsensusRequest,
                     tasks: BackgroundTasks, user: User = Depends(get_current_user)):
    run = business_service.submit_consensus(trip_id, decision_id, user, payload)
    if run.status == "pending":
        tasks.add_task(business_service.execute_run, trip_id, run.id)
    return run


@router.post("/{trip_id}/decisions/{decision_id}/confirm", response_model=DecisionRecord)
def confirm_decision(trip_id: str, decision_id: str, payload: ConfirmDecision,
                     user: User = Depends(get_current_user)):
    return business_service.confirm_decision(trip_id, decision_id, user, payload)
