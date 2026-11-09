from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class Member(BaseModel):
    id: str
    nickname: str
    submitted: bool = False
    avatar: str = "🧑🏻"


class CityStop(BaseModel):
    city: str
    day_start: int
    day_end: int
    theme: str


class Trip(BaseModel):
    id: str
    title: str
    start_date: str
    days: int = Field(ge=1, le=5)
    status: Literal["collecting", "planning", "negotiating", "voting", "confirmed"]
    current_version: int = 1
    cities: List[CityStop]
    members: List[Member]


class InspirationLink(BaseModel):
    platform: Literal["xiaohongshu", "other"] = "xiaohongshu"
    title: str
    source_url: str
    cover_url: Optional[str] = None


class TimelineNode(BaseModel):
    id: str
    type: Literal["poi", "intercity_transport", "meal", "rest"]
    city: str
    title: str
    start_time: str
    end_time: str
    estimated_cost: float = 0
    description: str
    inspirations: List[InspirationLink] = Field(default_factory=list)


class PlanDay(BaseModel):
    day: int
    city: str
    theme: str
    nodes: List[TimelineNode]


class Plan(BaseModel):
    id: str
    trip_id: str
    version: int
    name: str
    score: int
    estimated_cost_per_member: float
    pace: Literal["relaxed", "balanced", "packed"]
    summary: str
    warnings: List[str] = Field(default_factory=list)
    days: List[PlanDay]


class PlanListResponse(BaseModel):
    trip_id: str
    version: int
    plans: List[Plan]

