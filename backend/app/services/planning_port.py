"""B implements PlanningProvider and registers it on business_service.provider.

Providers return data only. C alone publishes versions and changes Trip status.
Calls must have bounded I/O timeouts; the local BackgroundTasks runner is not a
durable queue. Replace that runner with B's worker for production deployment.
"""
from dataclasses import dataclass
from typing import Protocol

from ..schemas import Plan, PreferenceRecord, Trip, ValidationIssue
from ..schemas.business import DecisionQuestion, DecisionRecord, FeedbackRecord
from ..schemas.validation import ValidationFacts


@dataclass
class PlanningInput:
    trip: Trip
    target_version: int
    preferences: list[PreferenceRecord]
    previous_plan: Plan | None
    feedback: list[FeedbackRecord]
    decisions: list[DecisionRecord]
    run_id: str | None = None
    evidence_deadline: float | None = None


class PlanningProvider(Protocol):
    name: str

    def generate(self, context: PlanningInput) -> Plan | list[DecisionQuestion]: ...

    def repair(self, context: PlanningInput, plan: Plan, issues: list[ValidationIssue]) -> Plan: ...

    def interpret(self, question: DecisionRecord, content: str) -> str: ...


class FactsProvider(Protocol):
    def __call__(self, trip: Trip, plan: Plan) -> ValidationFacts: ...


class LegacyMockProvider:
    """Existing fixed template, explicitly labelled. NOT personalized planning."""
    name = "mock-template"

    def generate(self, context):
        from .workflow_service import workflow_service
        from ..repositories import sqlite_repository
        trip = context.trip.model_copy(update={"current_version": context.target_version})
        return workflow_service.planning_agent.generate(trip, sqlite_repository.get_plan_templates(trip.id))

    def repair(self, context, plan, issues):
        return plan

    def interpret(self, question, content):
        return "【Mock 原文回显，未执行 AI 解读】" + content
