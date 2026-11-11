from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class PreferencePayload(BaseModel):
    budget: Optional[float] = Field(default=None, ge=0)
    pace: Optional[Literal["relaxed", "balanced", "packed"]] = None
    interests: List[str] = Field(default_factory=list)
    must_visit: List[str] = Field(default_factory=list)
    avoid: List[str] = Field(default_factory=list)
    available_from: Optional[str] = None
    available_until: Optional[str] = None
    walking_limit_minutes: Optional[int] = Field(default=None, ge=0, le=600)
    dietary_restrictions: List[str] = Field(default_factory=list)
    dietary_note: Optional[str] = None
    accessibility_needs: Optional[str] = None
    note: Optional[str] = None
    submitted: bool = False


class PreferenceRecord(PreferencePayload):
    trip_id: str
    user_id: str
    updated_at: datetime
