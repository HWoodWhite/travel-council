from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class PreferencePayload(BaseModel):
    budget: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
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

    @field_validator("dietary_restrictions")
    @classmethod
    def keep_specific_dietary_requirements(cls, values: list[str]) -> list[str]:
        tags = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        specific = [tag for tag in tags if tag != "无特殊要求"]
        return specific or tags

    @model_validator(mode="after")
    def validate_availability(self):
        parsed = []
        for value in (self.available_from, self.available_until):
            if value is None:
                parsed.append(None)
                continue
            try:
                result = datetime.fromisoformat(value)
            except ValueError as error:
                raise ValueError("可用时间须为 YYYY-MM-DD HH:mm") from error
            if result.tzinfo is not None or len(value) != 16:
                raise ValueError("可用时间须为当地时间 YYYY-MM-DD HH:mm，不含时区")
            parsed.append(result)
        if all(parsed) and parsed[1] <= parsed[0]:
            raise ValueError("可用时间的结束必须晚于开始")
        return self


class PreferenceRecord(PreferencePayload):
    trip_id: str
    user_id: str
    updated_at: datetime
