from datetime import time
from typing import List

from ..schemas import Plan, ValidationIssue


def _parse_time(value: str) -> time:
    hour, minute = (int(part) for part in value.split(":"))
    return time(hour=hour, minute=minute)


def validate_plan(plan: Plan) -> List[ValidationIssue]:
    """执行不依赖大模型的基础校验，规则成员可在此目录继续扩展。"""

    issues: List[ValidationIssue] = []
    seen_node_ids = set()

    for day in plan.days:
        previous_end = None
        for node in day.nodes:
            if node.id in seen_node_ids:
                issues.append(
                    ValidationIssue(
                        code="duplicate_node_id",
                        severity="error",
                        message=f"节点 ID 重复：{node.id}",
                        node_id=node.id,
                    )
                )
            seen_node_ids.add(node.id)

            start = _parse_time(node.start_time)
            end = _parse_time(node.end_time)
            if end <= start:
                issues.append(
                    ValidationIssue(
                        code="invalid_time_range",
                        severity="error",
                        message=f"{node.title} 的结束时间必须晚于开始时间",
                        node_id=node.id,
                    )
                )
            if previous_end and start < previous_end:
                issues.append(
                    ValidationIssue(
                        code="schedule_overlap",
                        severity="error",
                        message=f"{node.title} 与上一节点时间重叠",
                        node_id=node.id,
                    )
                )
            if node.estimated_cost < 0:
                issues.append(
                    ValidationIssue(
                        code="negative_cost",
                        severity="error",
                        message=f"{node.title} 的费用不能为负数",
                        node_id=node.id,
                    )
                )
            previous_end = max(previous_end, end) if previous_end else end

    return issues
