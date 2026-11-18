"""C-owned HTTP contracts; private planning inputs never appear in RunView."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from .agent import ValidationIssue
from .feedback import FeedbackPayload
from .plan import Plan


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RunRequest(Command):
    request_id: str = Field(min_length=8, max_length=80)
    expected_version: int = Field(default=0, ge=0, le=3)
    force: bool = False
    expected_member_submissions: dict[str, StrictBool] | None = None

    @field_validator("expected_member_submissions")
    @classmethod
    def ordered_member_submissions(cls, value):
        return None if value is None else dict(sorted(value.items()))


class FeedbackRecord(FeedbackPayload):
    user_id: str
    version: int
    updated_at: datetime = Field(default_factory=utc_now)


class ConfirmPlan(Command):
    plan_id: str = Field(min_length=1)
    expected_manual_revision: int = Field(default=0, ge=0)
    direct_lock: bool = False
    acknowledged: bool = False
    acknowledged_warnings: bool = Field(default=False, strict=True)
    warnings_token: str | None = None


class ConfirmationPreview(BaseModel):
    plan_id: str
    manual_revision: int
    warnings: list[str]
    requires_warning_acknowledgement: bool
    warnings_token: str
    cost_status: Literal["unverified", "not_assessed"]
    budget_status: Literal["undetermined", "not_assessed"]
    cost_warnings: list[str]


class ManualPlanUpdate(Command):
    plan_id: str
    expected_manual_revision: int = Field(ge=0)
    plan: Plan


class ConstraintEffect(Command):
    # Only the trusted planner creates effects. HTTP clients select an option;
    # they cannot submit arbitrary preference changes or alter budget/time.
    replace_must_visit: dict[str, str] = Field(default_factory=dict)
    assign_must_visit_city: dict[str, str] = Field(default_factory=dict)
    waive_must_visit: list[str] = Field(default_factory=list)
    waive_avoid: list[str] = Field(default_factory=list)


class DecisionQuestion(Command):
    # B supplies only a shareable question; never individual raw preferences.
    question: str = Field(min_length=1, max_length=1000)
    options: list[str] = Field(min_length=1, max_length=6)
    kind: Literal["general", "place_selection", "hard_conflict", "revision"] = "general"
    target_version: int = Field(default=1, ge=1, le=3)
    option_effects: list[ConstraintEffect] = Field(default_factory=list)

    @model_validator(mode="after")
    def effects_match_options(self):
        if len(self.options) < 2 and self.kind != "place_selection":
            raise ValueError("除具体地点确认外，待决策至少需要两个选项")
        if self.option_effects and len(self.option_effects) != len(self.options):
            raise ValueError("结构化取舍必须与显示选项逐一对应")
        return self

    @field_validator("options")
    @classmethod
    def valid_options(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError("选项不能为空")
        return values


class DecisionRecord(DecisionQuestion):
    id: str
    status: Literal["pending", "interpreting", "interpreted", "confirmed"] = "pending"
    content: str | None = None
    interpretation: str | None = None
    revision: int = 0
    selected_option_index: int | None = Field(default=None, ge=0)
    feedback_fingerprint: str | None = None
    discussion_request_id: str | None = None
    discussion_fingerprint: str | None = None
    withdrawn: bool = False
    member_acknowledgements: dict[str, int] = Field(default_factory=dict)


class ConsensusRequest(Command):
    request_id: str = Field(min_length=8, max_length=80)
    expected_revision: int = Field(ge=0)
    content: str = Field(min_length=1, max_length=2000)
    selected_option_index: int | None = Field(default=None, ge=0)


class ConfirmDecision(Command):
    expected_revision: int = Field(ge=1)
    acknowledged: Literal[True]


class MemberPlaceEffect(BaseModel):
    requirement: Literal["must_visit", "avoid"]
    term: str
    outcome: Literal["pending", "kept", "waived", "place_selected", "city_assigned"]
    place: str | None = None
    city: str | None = None


class MemberDecisionView(BaseModel):
    id: str
    target_version: int
    revision: int
    status: Literal["pending", "interpreting", "interpreted", "confirmed"]
    effects: list[MemberPlaceEffect]
    acknowledged: bool


class RunView(BaseModel):
    id: str
    trip_id: str
    kind: Literal["generate", "revise", "interpret"]
    target_version: int
    status: Literal["pending", "running", "waiting_for_organizer", "completed", "failed", "cancelled"] = "pending"
    provider: str
    retry_count: int = 0
    validation_issues: list[ValidationIssue] = Field(default_factory=list)
    error: str | None = None
    decision_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class StoredRun(RunView):
    request_id: str
    fingerprint: str
    previous_status: str


class ConfirmationRecord(BaseModel):
    plan_id: str
    user_id: str
    direct_lock: bool
    unanimous: bool
    manual_revision: int = 0
    acknowledged_warnings: bool = False
    warnings: list[str] = Field(default_factory=list)
    warnings_token: str | None = None
    confirmed_at: datetime = Field(default_factory=utc_now)


class VersionEntry(BaseModel):
    plan_id: str
    version: int


class VersionOverview(BaseModel):
    versions: list[VersionEntry]
    manual_revision: int
    confirmation: ConfirmationRecord | None
    confirmation_applies_to_original: bool


class FeedbackOverview(BaseModel):
    version: int
    feedback: list[FeedbackRecord]
    pending_member_ids: list[str]


class ManualUpdateResponse(BaseModel):
    plan: Plan
    manual_revision: int
    validation_issues: list[ValidationIssue]
    confirmation_applies_to_original: bool


class BusinessState(BaseModel):
    plans: list[Plan] = Field(default_factory=list)
    manual_revision: int = 0
    manual_history: list[Plan] = Field(default_factory=list)
    feedback: dict[str, FeedbackRecord] = Field(default_factory=dict)
    runs: dict[str, StoredRun] = Field(default_factory=dict)
    active_run_id: str | None = None
    decisions: list[DecisionRecord] = Field(default_factory=list)
    confirmation: ConfirmationRecord | None = None
