from typing import List, Literal, Optional

from pydantic import BaseModel, Field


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


class PlanResponse(BaseModel):
    trip_id: str
    version: int
    plan: Plan


# 旧分支可能仍在导入该名称，暂时保留；新接口统一使用 PlanResponse。
PlanListResponse = PlanResponse
