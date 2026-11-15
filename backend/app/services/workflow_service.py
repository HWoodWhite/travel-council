from uuid import uuid4

from ..agents import MockPlanningAgent
from ..repositories import mock_repository
from ..schemas import AgentRunContext, PlanResponse
from ..validators import validate_plan
from .trip_service import TripNotFoundError, trip_service


class PlanNotFoundError(LookupError):
    pass


class WorkflowService:
    """Deprecated (B, 2026-11-15): legacy in-memory flow, kept for demo-trip only.

    New planning goes through services/b_planning_provider.BPlanningProvider and
    C's BusinessService.execute_run. B must not call generate_plan here: it
    writes Trip status itself and only keeps plans in memory.
    多模块的唯一入口，负责运行顺序、校验和版本保存。
    """

    def __init__(self):
        self.planning_agent = MockPlanningAgent()
        self.runs = {}

    def generate_plan(self, trip_id: str) -> PlanResponse:
        trip = trip_service.get_trip(trip_id)
        context = AgentRunContext(
            run_id=str(uuid4()),
            trip_id=trip_id,
            ai_draft_number=trip.current_version,
            status="running",
        )
        self.runs[context.run_id] = context

        try:
            templates = mock_repository.get_plan_templates(trip_id)
            plan = self.planning_agent.generate(trip, templates)
            issues = validate_plan(plan)
            context.validation_issues = issues

            if any(issue.severity == "error" for issue in issues):
                context.status = "failed"
                raise ValueError("行程未通过程序校验")

            mock_repository.save_current_plan(plan)
            mock_repository.save_trip(trip.model_copy(update={"status": "reviewing"}))
            context.status = "completed"
            return PlanResponse(trip_id=trip_id, version=plan.version, plan=plan)
        except Exception:
            context.status = "failed"
            raise

    def get_current_plan(self, trip_id: str) -> PlanResponse:
        trip_service.get_trip(trip_id)
        plan = mock_repository.get_current_plan(trip_id)
        if plan is None:
            raise PlanNotFoundError(trip_id)
        return PlanResponse(trip_id=trip_id, version=plan.version, plan=plan)


workflow_service = WorkflowService()
