from abc import ABC, abstractmethod
from typing import List

from ..schemas import Plan, Trip, ValidationIssue


class PlanningAgent(ABC):
    """合并需求整理、待决策识别和完整行程生成的单一规划 Agent。"""

    @abstractmethod
    def generate(self, trip: Trip, templates: List[Plan]) -> Plan:
        raise NotImplementedError

    def repair(self, plan: Plan, issues: List[ValidationIssue]) -> Plan:
        """真实 Agent 后续可根据校验结果修正，最多由编排器调用两次。"""

        return plan


class MockPlanningAgent(PlanningAgent):
    def generate(self, trip: Trip, templates: List[Plan]) -> Plan:
        if not templates:
            raise ValueError("没有可用的 Mock 行程模板")
        return templates[0].model_copy(
            update={
                "trip_id": trip.id,
                "version": trip.current_version,
                "name": "AI 协调行程",
            }
        )
