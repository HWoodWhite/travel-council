import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, computed_field, model_validator


def without_lodging_summary(text: str) -> str:
    clauses = re.split(r"(?<=[，。；！？\n])", text)
    kept = [clause for clause in clauses if not re.search(
        "入住|退房|住宿|酒店待选|酒店候选|回酒店|返回酒店|从酒店出发", clause
    )]
    return "".join(kept).rstrip("，；")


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


TravelMode = Literal["walking", "transit", "driving"]


class TransferOption(BaseModel):
    mode: TravelMode
    duration_minutes: int | None = Field(default=None, gt=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    max_continuous_walking_minutes: int | None = Field(default=None, ge=0)
    reference_cost_per_member_cny: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    taxi_cost_per_vehicle_cny: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    note: str | None = None

    @property
    def continuous_walking_minutes(self) -> int | None:
        if self.mode == "walking":
            return self.walking_minutes if self.walking_minutes is not None else self.duration_minutes
        return self.max_continuous_walking_minutes


class PlanTransfer(BaseModel):
    from_node_id: str
    to_node_id: str
    from_title: str
    to_title: str
    departure_time: str
    options: list[TransferOption] = Field(default_factory=list, max_length=3)
    selected_mode: TravelMode | None = None
    adjusted_minutes: int = Field(default=0, ge=0)
    requires_review: bool = False

    @property
    def selected(self) -> TransferOption | None:
        return next((option for option in self.options if option.mode == self.selected_mode), None)


class PlanDay(BaseModel):
    day: int
    city: str
    theme: str
    nodes: List[TimelineNode]
    transfers: list[PlanTransfer] = Field(default_factory=list, max_length=20)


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

    @model_validator(mode="before")
    @classmethod
    def read_legacy_itinerary(cls, value):
        # Local plans saved during the withdrawn lodging feature remain readable.
        if not isinstance(value, dict) or not isinstance(value.get("days"), list):
            return value
        stays = {node["id"]: node for day in value["days"] if isinstance(day, dict)
                 for node in day.get("nodes", []) if isinstance(node, dict) and node.get("type") == "hotel"}
        if not stays:
            return value
        days, removed_labels = [], set()
        for day in value["days"]:
            nodes = [n for n in day["nodes"] if n["id"] not in stays]
            nodes = [{**n, "description": "就近休息。"} if n.get("description") == "就近休息，晚间入住安排另列。" else n
                     for n in nodes]
            transfers = []
            for leg in day.get("transfers", []):
                if leg["from_node_id"] in stays or leg["to_node_id"] in stays:
                    removed_labels.add(f"「{leg['from_title']} → {leg['to_title']}」")
                else:
                    transfers.append(PlanTransfer.model_validate(leg))
            days.append({**day, "nodes": nodes, "transfers": transfers})
        total = sum(float(n.get("estimated_cost") or 0) for day in days for n in day["nodes"])
        total += sum(leg.selected.reference_cost_per_member_cny or 0 for day in days for leg in day["transfers"]
                     if leg.selected is not None)
        removed_titles = {f"「{node['title']}」" for node in stays.values()}
        warnings = [w for w in value.get("warnings", []) if not (
            w.startswith("待核实｜住宿：")
            or w.startswith("待核实｜行程交通：") and any(label in w for label in removed_labels)
            or w.startswith("「") and any(w.startswith(title) for title in removed_titles)
        )]
        summary = value.get("summary")
        return {**value, "days": days, "warnings": warnings, "estimated_cost_per_member": round(total, 2),
                "summary": without_lodging_summary(summary) if isinstance(summary, str) else summary}

    @computed_field
    @property
    def transport_cost_per_member(self) -> float:
        return round(sum(selected.reference_cost_per_member_cny or 0 for day in self.days for leg in day.transfers
                         if (selected := leg.selected) is not None), 2)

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


class FeedbackNodeAnchor(BaseModel):
    node_id: str
    day: int
    date: str | None
    title: str
    start_time: str
    end_time: str


class PlanResponse(BaseModel):
    trip_id: str
    version: int
    plan: Plan
    manual_revision: int = 0
    original_feedback_nodes: list[FeedbackNodeAnchor] | None = None


# 旧分支可能仍在导入该名称，暂时保留；新接口统一使用 PlanResponse。
PlanListResponse = PlanResponse
