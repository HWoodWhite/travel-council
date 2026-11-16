from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class FeedbackPayload(BaseModel):
    plan_id: str = Field(min_length=1, max_length=100)
    decision: Literal["accept", "needs_changes"]
    content: Optional[str] = Field(default=None, max_length=2000)
    node_id: Optional[str] = None

    @model_validator(mode="after")
    def normalize_content(self):
        self.content = (self.content or "").strip() or None
        if self.decision == "needs_changes" and not self.content:
            raise ValueError("提出修改意见时请填写具体原因")
        return self
