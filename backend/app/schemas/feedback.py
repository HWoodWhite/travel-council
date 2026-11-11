from typing import Literal, Optional

from pydantic import BaseModel


class FeedbackPayload(BaseModel):
    plan_id: str
    decision: Literal["accept", "needs_changes"]
    content: Optional[str] = None
    node_id: Optional[str] = None
