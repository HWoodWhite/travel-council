from typing import List, Literal, Optional

from pydantic import BaseModel, Field, computed_field


def unverified_cost_warnings(warnings: List[str]) -> List[str]:
    """Compatibility with existing B/C warning strings, not price verification."""
    money_words = ("费用", "票价", "门票", "价格", "金额")
    unknown_words = ("待核实", "未核实", "未知", "未验证", "不完整", "未提供", "缺少", "缺失")
    return list(dict.fromkeys(w.strip() for w in warnings if w.strip() and (
        "cost_unverified" in w.lower() or
        (any(word in w for word in money_words) and any(word in w for word in unknown_words))
    )))


class InspirationLink(BaseModel):
    platform: Literal["xiaohongshu", "other"] = "xiaohongshu"
    title: str
    source_url: str
    cover_url: Optional[str] = None


class TimelineNode(BaseModel):
    id: str
    poi_id: Optional[str] = None
    type: Literal["poi", "intercity_transport", "meal", "rest"]
    city: str
    title: str
    start_time: str
    end_time: str
    estimated_cost: float = Field(default=0, allow_inf_nan=False)
    # Server recomputes this from trusted facts; clients cannot grant verification.
    cost_status: Literal["unknown", "verified", "estimated", "not_assessed"] = "not_assessed"
    description: str
    inspirations: List[InspirationLink] = Field(default_factory=list)

    @computed_field
    @property
    def location_status(self) -> Literal["catalog", "unverified", "not_applicable"]:
        if self.type not in {"poi", "meal"}:
            return "not_applicable"
        return "catalog" if self.poi_id else "unverified"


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
    estimated_cost_per_member: float = Field(allow_inf_nan=False)
    pace: Literal["relaxed", "balanced", "packed"]
    summary: str
    warnings: List[str] = Field(default_factory=list)
    days: List[PlanDay]

    @computed_field
    @property
    def cost_warnings(self) -> List[str]:
        return unverified_cost_warnings(self.warnings)

    @computed_field
    @property
    def cost_status(self) -> Literal["unverified", "not_assessed"]:
        return "unverified" if self.cost_warnings else "not_assessed"

    @computed_field
    @property
    def budget_status(self) -> Literal["undetermined", "not_assessed"]:
        # Absence of a warning is not evidence that the full budget is verified.
        return "undetermined" if self.cost_warnings else "not_assessed"


class PlanResponse(BaseModel):
    trip_id: str
    version: int
    plan: Plan
    manual_revision: int = 0


# 旧分支可能仍在导入该名称，暂时保留；新接口统一使用 PlanResponse。
PlanListResponse = PlanResponse
