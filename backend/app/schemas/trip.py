from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


TripStatus = Literal[
    "collecting",
    "ready_to_plan",
    "planning",
    "awaiting_decision",
    "reviewing",
    "revising",
    "manual_resolution",
    "confirmed",
    "dissolved",
]


class Member(BaseModel):
    id: str
    nickname: str
    submitted: bool = False
    avatar: str = "🧑🏻"
    role: Literal["organizer", "member"] = "member"


class CityStop(BaseModel):
    city: str
    day_start: Optional[int] = None
    day_end: Optional[int] = None
    theme: str


class Trip(BaseModel):
    id: str
    title: str
    start_date: str
    start_time: str = "09:00"
    end_date: Optional[str] = None
    end_time: Optional[str] = None
    days: int = Field(ge=1, le=5)
    status: TripStatus
    current_version: int = 1
    organizer_id: str = "m1"
    invite_code: str = "DEMO26"
    cities: List[CityStop]
    members: List[Member]


class TripListItem(Trip):
    published_version: int | None = None
    latest_planning_status: Literal["pending", "running", "waiting_for_organizer", "completed", "failed", "cancelled"] | None = None


class TripCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=30)
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    cities: List[str] = Field(min_length=1, max_length=5)
    organizer_nickname: str = Field(default="我", min_length=1, max_length=20)


class JoinTripPayload(BaseModel):
    invite_code: str = Field(min_length=6, max_length=6)
    nickname: str = Field(min_length=1, max_length=20)
