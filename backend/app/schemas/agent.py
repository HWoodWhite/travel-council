from typing import List, Literal, Optional

from pydantic import BaseModel, Field


AgentRunStatus = Literal["pending", "running", "waiting_for_organizer", "completed", "failed"]


class ValidationIssue(BaseModel):
    code: str
    severity: Literal["warning", "error"]
    message: str
    node_id: Optional[str] = None


class AgentRunContext(BaseModel):
    run_id: str
    trip_id: str
    ai_draft_number: int = Field(ge=1, le=3)
    status: AgentRunStatus = "pending"
    validation_issues: List[ValidationIssue] = Field(default_factory=list)
    retry_count: int = Field(default=0, ge=0, le=2)
