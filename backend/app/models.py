"""兼容旧导入路径。

新代码请从 ``app.schemas`` 或具体 schema 模块导入。保留本文件是为了让正在开发的
分支不会因为公共骨架拆分而立刻失效。
"""

from .schemas import (
    CityStop,
    InspirationLink,
    JoinTripPayload,
    Member,
    Plan,
    PlanDay,
    PlanListResponse,
    PlanResponse,
    TimelineNode,
    Trip,
    TripCreate,
)

__all__ = [
    "CityStop",
    "InspirationLink",
    "JoinTripPayload",
    "Member",
    "Plan",
    "PlanDay",
    "PlanListResponse",
    "PlanResponse",
    "TimelineNode",
    "Trip",
    "TripCreate",
]

