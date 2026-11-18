import hashlib
import json
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from ..repositories import sqlite_repository
from ..repositories.business_store import BusinessStore
from ..repositories.catalog_repository import CatalogRepository
from ..schemas import Plan, PlanResponse, PreferenceRecord, Trip
from ..schemas.business import (
    ConfirmationPreview, ConfirmationRecord, DecisionQuestion, DecisionRecord, FeedbackRecord,
    RunRequest, RunView, StoredRun, utc_now,
)
from ..schemas.plan import FeedbackNodeAnchor
from ..schemas.validation import ValidationFacts
from ..validators.business_validator import normalize_plan_costs, validate_plan
from .planning_port import PlanningInput
from .decision_constraints import effective_preferences, member_place_decision
from .b_llm_client import PlannerError
from .itinerary_logistics import preserve_manual_logistics
from .meal_privacy import public_meal_notes
from .planning_preflight import PlanningRequirementsConflict

logger = logging.getLogger(__name__)


class BusinessError(Exception):
    def __init__(self, status, code, message, issues=None):
        self.status = status
        self.detail = {"code": code, "message": message}
        if issues is not None:
            self.detail["issues"] = [item.model_dump() for item in issues]
        super().__init__(message)


def conflict(code, message):
    raise BusinessError(409, code, message)


class BusinessService:
    def __init__(self, store, provider=None, facts_provider=None):
        self.store = store
        self.repo = store.repository
        self.provider = provider
        self.facts_provider = facts_provider or (lambda trip, plan: ValidationFacts())

    def _authorize(self, trip, user, organizer=False):
        if not self.repo.has_membership(trip.id, user.id):
            raise BusinessError(403, "not_member", "你还没有加入这场旅行")
        if organizer and trip.organizer_id != user.id:
            raise BusinessError(403, "organizer_required", "此操作仅限发起人")

    def _preferences(self, trip):
        return [p for member in trip.members
                if (p := self.repo.get_preference(trip.id, member.id)) and p.submitted]

    @staticmethod
    def _current(state):
        if not state.plans:
            raise BusinessError(404, "plan_not_found", "当前还没有已生成的行程")
        return state.plans[-1]

    @staticmethod
    def _view(run):
        return RunView.model_validate(run.model_dump())

    @staticmethod
    def _fingerprint(kind, payload):
        # Keep receipts from before the optional V1 confirmation field replayable.
        exclude = {"expected_member_submissions"} if isinstance(payload, RunRequest) and payload.expected_member_submissions is None else None
        return hashlib.sha256((kind + payload.model_dump_json(exclude=exclude)).encode()).hexdigest()

    def _existing_run(self, state, request_id, fingerprint):
        for decision in state.decisions:
            if decision.discussion_request_id == request_id:
                conflict("idempotency_conflict", "同一个 request_id 不能用于不同请求")
        for run in state.runs.values():
            if run.request_id == request_id:
                if run.fingerprint != fingerprint:
                    conflict("idempotency_conflict", "同一个 request_id 不能用于不同请求")
                return self._view(run)
        return None

    @staticmethod
    def _current_decisions(state):
        return [d for d in state.decisions if d.target_version == len(state.plans) + 1 and not d.withdrawn]

    def _feedback_fingerprint(self, trip, state):
        feedback = sorted(self._version_feedback(trip, state), key=lambda f: f.user_id)
        content = [len(state.plans), sorted(m.id for m in trip.members),
                   [f.model_dump(mode="json") for f in feedback]]
        return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def _revision_feedback(self, trip, state, user, force):
        feedback = self._version_feedback(trip, state)
        if not any(f.user_id == user.id for f in feedback):
            conflict("own_feedback_required", "发起人须先提交自己的反馈")
        if not force and len(feedback) < len(trip.members):
            conflict("feedback_pending", "仍有成员未反馈；确认忽略后可使用 force=true")
        if not any(f.decision == "needs_changes" for f in feedback):
            conflict("no_change_requested", "当前没有需要修改的反馈")

    def start_revision_discussion(self, trip_id, user, payload):
        fingerprint = self._fingerprint("revision_discussion", payload)
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            if state.active_run_id:
                self._still_active(trip, state, state.active_run_id)
            for run in state.runs.values():
                if run.request_id == payload.request_id:
                    conflict("idempotency_conflict", "同一个 request_id 不能用于不同请求")
            for decision in state.decisions:
                if decision.discussion_request_id == payload.request_id:
                    if decision.discussion_fingerprint != fingerprint:
                        conflict("idempotency_conflict", "同一个 request_id 不能用于不同请求")
                    if decision.withdrawn:
                        conflict("revision_discussion_closed", "这轮修订讨论已结束，请查看当前行程和反馈")
                    return decision
            version = len(state.plans)
            if payload.expected_version != version:
                conflict("stale_version", "行程版本已变化，请刷新后重试")
            if version >= 3:
                conflict("version_limit", "最多生成 V3；请协商确认后手工调整")
            if not version or trip.status not in {"reviewing", "awaiting_decision"} or state.active_run_id:
                conflict("invalid_state", "当前阶段不能发起修订讨论")
            self._revision_feedback(trip, state, user, payload.force)
            current = next((d for d in self._current_decisions(state) if d.kind == "revision"), None)
            if current is not None:
                return current
            decision = DecisionRecord(
                id=str(uuid4()), kind="revision", target_version=version + 1,
                question=f"请汇总小队对 V{version} 的反馈，写明生成 V{version + 1} 时共同决定保留和修改的安排。",
                options=["按已确认的共同结论修订", "继续讨论后再决定"],
                feedback_fingerprint=self._feedback_fingerprint(trip, state),
                discussion_request_id=payload.request_id, discussion_fingerprint=fingerprint,
            )
            state.decisions.append(decision)
            trip.status = "awaiting_decision"
            return decision

    def _provider(self):
        if self.provider is None:
            raise BusinessError(503, "planner_unavailable", "规划服务尚未接入，请由 B 注册 PlanningProvider")
        return self.provider

    def start_run(self, trip_id, user, payload, kind="generate"):
        fingerprint = self._fingerprint(kind, payload)
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            if state.active_run_id:
                self._still_active(trip, state, state.active_run_id)
            if existing := self._existing_run(state, payload.request_id, fingerprint):
                return existing
            if trip.status == "dissolved":
                conflict("trip_dissolved", "旅行已解散")
            if state.active_run_id:
                conflict("run_in_progress", "已有任务正在处理，请轮询其状态")
            version = len(state.plans)
            if payload.expected_version != version:
                conflict("stale_version", "行程版本已变化，请刷新后重试")
            if kind == "generate":
                if version or trip.status not in {"collecting", "ready_to_plan", "awaiting_decision"}:
                    conflict("invalid_state", "当前阶段不能生成 V1；后续版本请使用 revise")
                if any(d.status != "confirmed" for d in self._current_decisions(state)):
                    conflict("decisions_pending", "请先确认全部协商解读")
                submitted = {preference.user_id for preference in self._preferences(trip)}
                submissions = {member.id: member.id in submitted for member in trip.members}
                expected = payload.expected_member_submissions
                if expected is not None and expected != submissions:
                    conflict("preferences_changed", "小队成员或需求提交状态已变化。请查看最新名单并重新确认后再生成。")
                if not all(submissions.values()):
                    if not payload.force:
                        conflict("preferences_pending", "仍有成员未提交需求。请等待提交，或在小队页确认跳过后再生成。")
                    if expected is None:
                        conflict("preferences_confirmation_required", "请在小队页查看当前未提交成员并重新确认后再生成。")
            else:
                if version >= 3:
                    conflict("version_limit", "最多生成 V3；请协商确认后手工调整")
                if not version or trip.status not in {"reviewing", "awaiting_decision"}:
                    conflict("invalid_state", "当前阶段不能生成修订版本")
                self._revision_feedback(trip, state, user, payload.force)
                decisions = self._current_decisions(state)
                discussion = next((d for d in decisions if d.kind == "revision"), None)
                if discussion is None:
                    conflict("revision_consensus_required", "请先发起修订讨论，提交小队共同结论并确认解读")
                if discussion.feedback_fingerprint != self._feedback_fingerprint(trip, state):
                    conflict("stale_consensus", "成员反馈已变化，请重新提交并确认小队结论")
                if any(d.status != "confirmed" for d in decisions):
                    conflict("decisions_pending", "请先确认本轮全部协商解读，再继续修订")
            provider = self._provider()
            run = StoredRun(
                id=str(uuid4()), trip_id=trip_id, kind=kind, target_version=version + 1,
                provider=provider.name, request_id=payload.request_id,
                fingerprint=fingerprint, previous_status=trip.status,
            )
            state.runs[run.id] = run
            state.active_run_id = run.id
            trip.status = "planning" if kind == "generate" else "revising"
            return self._view(run)

    def _context(self, trip, state, run):
        snapshot = self.store.get_input_snapshot(trip.id, run.id)
        if snapshot is not None:
            decisions = [DecisionRecord.model_validate(d) for d in snapshot["decisions"] if not d.get("withdrawn")]
            return PlanningInput(
                trip=Trip.model_validate(snapshot["trip"]), target_version=run.target_version, run_id=run.id,
                preferences=effective_preferences(
                    [PreferenceRecord.model_validate(p) for p in snapshot["preferences"]],
                    decisions, run.target_version),
                previous_plan=Plan.model_validate(snapshot["previous_plan"]) if snapshot["previous_plan"] else None,
                feedback=[FeedbackRecord.model_validate(f) for f in snapshot["feedback"]],
                decisions=decisions,
            )
        # Pre-upgrade tasks have no trustworthy historical input snapshot.
        return PlanningInput(
            trip=trip.model_copy(deep=True), target_version=run.target_version, run_id=run.id,
            preferences=effective_preferences(self._preferences(trip), state.decisions, run.target_version),
            previous_plan=state.plans[-1].model_copy(deep=True) if state.plans else None,
            feedback=self._version_feedback(trip, state),
            decisions=[d.model_copy(deep=True) for d in state.decisions if not d.withdrawn],
        )

    def _still_active(self, trip, state, run_id):
        if state.active_run_id != run_id:
            return False
        run = state.runs[run_id]
        expired = (utc_now() - run.created_at).total_seconds() >= 180
        if trip.status == "dissolved" or expired:
            run.status = "cancelled" if trip.status == "dissolved" else "failed"
            run.error = "旅行已解散，任务结果已丢弃" if trip.status == "dissolved" else "任务超过 180 秒，请使用新的 request_id 重试"
            if trip.status != "dissolved":
                trip.status = run.previous_status
            if run.decision_id:
                next(d for d in state.decisions if d.id == run.decision_id).status = "pending"
            run.updated_at = utc_now()
            state.active_run_id = None
            return False
        return True

    def execute_run(self, trip_id, run_id):
        """Trusted worker entry; never exposed as an HTTP publish endpoint."""
        try:
            with self.store.transaction(trip_id) as (trip, state):
                if not self._still_active(trip, state, run_id):
                    return
                run = state.runs[run_id]
                if run.status != "pending":
                    return  # Duplicate worker delivery cannot publish twice.
                run.status, run.updated_at = "running", utc_now()
                context = self._context(trip, state, run)
                context = replace(context, evidence_deadline=monotonic() + 150 - (utc_now() - run.created_at).total_seconds())
                decision = next((d.model_copy(deep=True) for d in state.decisions if d.id == run.decision_id), None)
            provider = self._provider()
            if run.kind == "interpret":
                result = provider.interpret(decision, decision.content)
                if not isinstance(result, str) or not result.strip() or len(result) > 4000:
                    raise ValueError("Invalid interpretation")
                with self.store.transaction(trip_id) as (trip, state):
                    if not self._still_active(trip, state, run_id):
                        return
                    decision = next(d for d in state.decisions if d.id == run.decision_id)
                    decision.interpretation, decision.status = result.strip(), "interpreted"
                    state.runs[run_id].status = "completed"
                    state.runs[run_id].updated_at = utc_now()
                    state.active_run_id = None
                return

            result = provider.generate(context)
            if isinstance(result, list):
                questions = [DecisionQuestion.model_validate(q) for q in result]
                if not questions or len(questions) > 10:
                    raise ValueError("Invalid decision questions")
                with self.store.transaction(trip_id) as (trip, state):
                    if not self._still_active(trip, state, run_id):
                        return
                    state.decisions.extend(DecisionRecord(
                        id=str(uuid4()), **q.model_copy(update={"target_version": run.target_version}).model_dump())
                        for q in questions)
                    state.runs[run_id].status = "waiting_for_organizer"
                    state.runs[run_id].updated_at = utc_now()
                    state.active_run_id = None
                    trip.status = "awaiting_decision"
                return

            # At most two INTERNAL repair attempts, all within the same AI version.
            for attempt in range(3):
                plan = Plan.model_validate(result).model_copy(deep=True)
                plan.id = f"{trip_id}-v{run.target_version}"
                plan.trip_id, plan.version = trip_id, run.target_version
                facts = self.facts_provider(context.trip, plan)
                normalize_plan_costs(plan, facts, preserve_source_warnings=True)
                issues = validate_plan(plan, context.trip, context.preferences, facts)
                with self.store.transaction(trip_id) as (trip, state):
                    if not self._still_active(trip, state, run_id):
                        return
                    state.runs[run_id].validation_issues = issues
                    state.runs[run_id].retry_count = attempt
                    state.runs[run_id].updated_at = utc_now()
                if not any(i.severity == "error" for i in issues):
                    break
                if attempt == 2:
                    raise BusinessError(422, "validation_failed", "行程在两次修复后仍未通过校验", issues)
                result = provider.repair(context, plan, issues)
            with self.store.transaction(trip_id) as (trip, state):
                if not self._still_active(trip, state, run_id):
                    return
                if len(state.plans) + 1 != run.target_version:
                    conflict("stale_result", "生成结果对应的版本已过期")
                plan.warnings = list(dict.fromkeys(plan.warnings + [i.message for i in issues if i.severity == "warning"]))
                if provider.name == "mock-template":
                    plan.warnings.insert(0, "Mock 固定模板，未按成员需求进行 AI 规划")
                state.plans.append(plan)
                trip.current_version, trip.status = plan.version, "reviewing"
                state.runs[run_id].status = "completed"
                state.runs[run_id].updated_at = utc_now()
                state.active_run_id = None
        except Exception as error:
            logger.exception("Planning task failed: %s", run_id)
            with self.store.transaction(trip_id) as (trip, state):
                if not self._still_active(trip, state, run_id):
                    return
                run = state.runs[run_id]
                run.status = "failed"
                if isinstance(error, BusinessError):
                    run.error = error.detail["message"]
                elif isinstance(error, PlannerError):
                    run.error = str(error)[:600]
                else:
                    run.error = "规划服务处理失败，请重新发起生成任务"
                run.updated_at = utc_now()
                trip.status = run.previous_status
                if isinstance(error, PlanningRequirementsConflict) and run.kind == "generate" and not state.plans:
                    trip.status = "collecting"
                    for prior_decision in self._current_decisions(state):
                        prior_decision.withdrawn = True
                if run.decision_id:
                    next(d for d in state.decisions if d.id == run.decision_id).status = "pending"
                state.active_run_id = None

    def get_run(self, trip_id, run_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            if run_id not in state.runs:
                raise BusinessError(404, "run_not_found", "任务不存在")
            self._still_active(trip, state, run_id)
            return self._view(state.runs[run_id])

    def latest_planning_run(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            if state.active_run_id:
                self._still_active(trip, state, state.active_run_id)
            latest = max((run for run in state.runs.values() if run.kind in {"generate", "revise"}),
                         key=lambda run: run.created_at, default=None)
            return self._view(latest) if latest else None

    def get_plan(self, trip_id, user, version=None):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            plan = self._current(state)
            if version is not None:
                plan = next((p for p in state.plans if p.version == version), None)
                if plan is None:
                    raise BusinessError(404, "plan_not_found", "指定版本不存在")
            manual_revision = state.manual_revision if plan.version == len(state.plans) else 0
            original_feedback_nodes = None
            if manual_revision and len(state.manual_history) == manual_revision:
                original = state.manual_history[0]
                if (original.id, original.trip_id, original.version) == (plan.id, trip_id, plan.version):
                    original_feedback_nodes = self._feedback_node_anchors(trip, original)
            return PlanResponse(trip_id=trip_id, version=plan.version, plan=public_meal_notes(plan),
                                manual_revision=manual_revision, original_feedback_nodes=original_feedback_nodes)

    @staticmethod
    def _feedback_node_anchors(trip, original):
        try:
            first_day = date.fromisoformat(trip.start_date)
        except ValueError:
            first_day = None
        anchors = []
        for day in original.days:
            day_date = (first_day + timedelta(days=day.day - 1)).isoformat() if first_day else None
            anchors.extend(FeedbackNodeAnchor(node_id=node.id, day=day.day, date=day_date,
                                              title=node.title, start_time=node.start_time, end_time=node.end_time)
                           for node in day.nodes)
        return anchors

    def list_versions(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            return {"versions": [{"plan_id": p.id, "version": p.version} for p in state.plans],
                    "manual_revision": state.manual_revision, "confirmation": state.confirmation,
                    "confirmation_applies_to_original": state.manual_revision > 0}

    @staticmethod
    def _version_feedback(trip, state):
        member_ids = {member.id for member in trip.members}
        return [f for f in state.feedback.values() if f.version == len(state.plans) and f.user_id in member_ids]

    def _close_revision_discussion(self, trip, state, reason):
        """Keep superseded decision IDs and receipts, while ending their workflow."""
        target = len(state.plans) + 1
        for decision in self._current_decisions(state):
            decision.withdrawn = True
        for run in state.runs.values():
            if run.target_version == target and (
                run.kind == "revise" and run.status == "waiting_for_organizer"
                or run.kind == "interpret" and run.id == state.active_run_id
            ):
                run.status = "cancelled"
                run.error = reason
                run.updated_at = utc_now()
                if run.id == state.active_run_id:
                    state.active_run_id = None
        trip.status = "reviewing"

    def leave_trip(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            if trip.organizer_id == user.id:
                conflict("organizer_cannot_leave", "发起人不能退出自己的旅行")
            member = next((item for item in trip.members if item.id == user.id), None)
            if member is None or not self.repo.has_membership(trip_id, user.id):
                previous = self.repo.get_join_request(trip_id, user.id)
                if previous is not None and previous["status"] == "left":
                    return
                raise BusinessError(403, "not_member", "你不是这场旅行的成员")
            end_at = datetime.fromisoformat(f"{trip.end_date or trip.start_date}T{trip.end_time or '23:59'}")
            now = datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
            if trip.status == "dissolved" or end_at < now:
                conflict("invalid_state", "旅行已经结束或解散，可从旅行列表归档")
            if state.active_run_id or trip.status in {"planning", "revising"} or (
                trip.status == "awaiting_decision" and not state.plans
            ):
                conflict("run_in_progress", "规划或协商任务正在处理，请等待该阶段结束后退出")
            self.repo.remove_membership(trip_id, user.id, connection=self.repo.connection)
            self.repo.save_join_request(trip_id, user.id, member.nickname, "left", connection=self.repo.connection)
            trip.members = [item for item in trip.members if item.id != user.id]
            if state.plans and trip.status == "awaiting_decision":
                self._close_revision_discussion(trip, state, "小队成员已变化，本轮修订讨论已结束")
            elif trip.status == "manual_resolution" and not any(f.decision == "needs_changes" for f in self._version_feedback(trip, state)):
                trip.status = "reviewing"

    def submit_feedback(self, trip_id, user, payload):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            plan = self._current(state)
            if plan.id != payload.plan_id:
                conflict("stale_version", "只能反馈当前版本，请刷新行程")
            if trip.status not in {"reviewing", "manual_resolution", "awaiting_decision"}:
                conflict("invalid_state", "当前阶段不再接受反馈")
            key = f"{plan.version}:{user.id}"
            existing = state.feedback.get(key)
            values = payload.model_dump()
            close_discussion = (
                trip.status == "awaiting_decision" and payload.decision == "accept"
                and any(d.kind == "revision" for d in self._current_decisions(state))
                and not any(f.decision == "needs_changes" and f.user_id != user.id
                            for f in self._version_feedback(trip, state))
            )
            if existing and all(getattr(existing, field) == value for field, value in values.items()):
                if close_discussion:
                    self._close_revision_discussion(trip, state, "当前没有修改意见，本轮修订讨论已结束")
                return existing
            if trip.status == "awaiting_decision" and state.active_run_id and not close_discussion:
                conflict("run_in_progress", "正在解读结论，请等待完成后再更新反馈")
            if payload.node_id and payload.node_id not in {n.id for d in plan.days for n in d.nodes}:
                raise BusinessError(422, "unknown_node", "反馈关联的节点不存在")
            record = FeedbackRecord(**values, user_id=user.id, version=plan.version)
            state.feedback[key] = record
            if close_discussion:
                self._close_revision_discussion(trip, state, "当前没有修改意见，本轮修订讨论已结束")
                return record
            for decision in self._current_decisions(state):
                if decision.kind == "revision":
                    decision.status = "pending"
                    decision.content = decision.interpretation = None
                    decision.selected_option_index = None
                    decision.revision += 1
                    decision.feedback_fingerprint = self._feedback_fingerprint(trip, state)
            if plan.version == 3:
                trip.status = "manual_resolution" if any(f.decision == "needs_changes" for f in self._version_feedback(trip, state)) else "reviewing"
            return record

    def get_feedback(self, trip_id, user, own=False, version=None):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=not own)
            plan = self._current(state)
            version = plan.version if version is None else version
            if not any(p.version == version for p in state.plans):
                raise BusinessError(404, "plan_not_found", "指定版本不存在")
            if own:
                return state.feedback.get(f"{version}:{user.id}")
            if f"{version}:{user.id}" not in state.feedback:
                conflict("own_feedback_required", "请先提交自己对该版本的反馈，再查看全员意见")
            feedback = self._version_feedback(trip, state) if version == plan.version else [
                f for f in state.feedback.values() if f.version == version
            ]
            return {"version": version, "feedback": feedback,
                    "pending_member_ids": [m.id for m in trip.members if not any(f.user_id == m.id for f in feedback)]}

    @staticmethod
    def _confirmation_preview(plan, manual_revision):
        # Display all published warnings: don't infer completeness from a zero
        # price or silently discard a new A/B warning based on its wording.
        warnings = list(dict.fromkeys(w.strip() for w in plan.warnings if w.strip()))
        content = json.dumps([plan.id, manual_revision, warnings], ensure_ascii=False)
        return ConfirmationPreview(
            plan_id=plan.id, manual_revision=manual_revision, warnings=warnings,
            requires_warning_acknowledgement=bool(warnings),
            warnings_token=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            cost_status=plan.cost_status, budget_status=plan.budget_status,
            cost_warnings=plan.cost_warnings,
        )

    def get_confirmation_preview(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            return self._confirmation_preview(self._current(state), state.manual_revision)

    def confirm_plan(self, trip_id, user, payload):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            plan = self._current(state)
            if payload.plan_id != plan.id or payload.expected_manual_revision != state.manual_revision:
                conflict("stale_version", "行程已变化，请刷新后确认")
            if trip.status == "confirmed":
                if state.confirmation.direct_lock != payload.direct_lock:
                    conflict("already_confirmed", "行程已经以其他确认方式锁定")
                return state.confirmation
            if trip.status not in {"reviewing", "manual_resolution", "awaiting_decision"} or state.active_run_id:
                conflict("invalid_state", "当前阶段不能确认行程")
            feedback = self._version_feedback(trip, state)
            unanimous = len(feedback) == len(trip.members) and all(f.decision == "accept" for f in feedback)
            if payload.direct_lock:
                if not payload.acknowledged:
                    conflict("acknowledgement_required", "直接锁定需要二次确认 acknowledged=true")
            elif not unanimous:
                conflict("not_unanimous", "尚未全员接受；协商后可使用直接锁定并二次确认")
            preview = self._confirmation_preview(plan, state.manual_revision)
            if preview.warnings and (not payload.acknowledged_warnings or
                                     payload.warnings_token != preview.warnings_token):
                error = BusinessError(409, "warning_acknowledgement_required",
                                      "请先查看行程提示，了解尚未核实的信息后再确认")
                error.detail.update(preview.model_dump())
                raise error
            state.confirmation = ConfirmationRecord(
                plan_id=plan.id, user_id=user.id, direct_lock=payload.direct_lock, unanimous=unanimous,
                manual_revision=state.manual_revision,
                acknowledged_warnings=bool(preview.warnings), warnings=preview.warnings,
                warnings_token=preview.warnings_token if preview.warnings else None,
            )
            trip.status = "confirmed"
            return state.confirmation

    def update_manual_plan(self, trip_id, user, payload):
        # External fact lookup occurs outside the database transaction.
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            snapshot = trip.model_copy(deep=True)
        facts = self.facts_provider(snapshot, payload.plan)
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            current = self._current(state)
            if trip.status != "confirmed":
                conflict("invalid_state", "确认行程后才可手工修改")
            if payload.plan_id != current.id or payload.expected_manual_revision != state.manual_revision:
                conflict("stale_revision", "行程已被修改，请刷新后重试")
            candidate = payload.plan
            if (candidate.id, candidate.trip_id, candidate.version) != (current.id, trip_id, current.version):
                raise BusinessError(422, "immutable_identity", "手工修改不能改变计划 ID、旅行 ID 或 AI 版本")
            preserve_manual_logistics(current, candidate)
            normalize_plan_costs(candidate, facts)
            issues = validate_plan(candidate, trip,
                                   effective_preferences(self._preferences(trip), state.decisions, len(state.plans)), facts)
            if any(i.severity == "error" for i in issues):
                raise BusinessError(422, "validation_failed", "修改未通过校验，未保存", issues)
            state.manual_history.append(current)
            candidate = candidate.model_copy(deep=True)
            candidate.warnings = list(dict.fromkeys(candidate.warnings + [i.message for i in issues if i.severity == "warning"]))
            state.plans[-1] = candidate
            state.manual_revision += 1
            return {"plan": public_meal_notes(candidate), "manual_revision": state.manual_revision, "validation_issues": issues,
                    "confirmation_applies_to_original": True}

    def get_decisions(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            return self._current_decisions(state)

    def _member_decisions(self, trip, state, user):
        preference = self.repo.get_preference(trip.id, user.id)
        if preference is None or not preference.submitted:
            return []
        catalog = CatalogRepository(self.repo)
        views = []
        for index, decision in enumerate(state.decisions):
            if decision.kind not in {"place_selection", "hard_conflict"} or decision.withdrawn:
                continue
            if decision.target_version > len(state.plans) and trip.status not in {"awaiting_decision", "planning", "revising"}:
                continue
            effective, = effective_preferences([preference], state.decisions[:index], decision.target_version)
            if view := member_place_decision(decision, effective, catalog):
                views.append(view)
        return views

    def get_member_decisions(self, trip_id, user):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            return self._member_decisions(trip, state, user)

    def acknowledge_member_decision(self, trip_id, decision_id, user, payload):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user)
            view = next((view for view in self._member_decisions(trip, state, user) if view.id == decision_id), None)
            if view is None:
                raise BusinessError(404, "decision_not_found", "未找到影响你需求的协商记录")
            if view.status != "confirmed" or view.revision != payload.expected_revision:
                conflict("stale_decision", "这项取舍尚未确认或已经更新，请查看最新安排")
            decision = next(d for d in state.decisions if d.id == decision_id)
            decision.member_acknowledgements[user.id] = view.revision
            return view.model_copy(update={"acknowledged": True})

    def submit_consensus(self, trip_id, decision_id, user, payload):
        fingerprint = self._fingerprint("interpret:" + decision_id, payload)
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            if state.active_run_id:
                self._still_active(trip, state, state.active_run_id)
            if existing := self._existing_run(state, payload.request_id, fingerprint):
                return existing
            if trip.status != "awaiting_decision" or state.active_run_id:
                conflict("invalid_state", "当前阶段不能提交协商结论")
            decision = next((d for d in state.decisions if d.id == decision_id), None)
            if decision is None:
                raise BusinessError(404, "decision_not_found", "待决策事项不存在")
            if decision.withdrawn or decision.target_version != len(state.plans) + 1:
                conflict("stale_decision", "这条协商记录属于旧版本，请查看当前讨论")
            if decision.status == "confirmed" or decision.revision != payload.expected_revision:
                conflict("stale_decision", "协商记录已变化，请刷新后重试")
            selected = payload.selected_option_index
            if (selected is not None and selected >= len(decision.options)
                    or decision.option_effects and selected is None):
                raise BusinessError(422, "option_required", "请明确选择已展示的取舍选项，再提交共同结论")
            provider = self._provider()
            decision.content, decision.interpretation = payload.content, None
            decision.selected_option_index = selected
            decision.revision += 1
            decision.status = "interpreting"
            run = StoredRun(id=str(uuid4()), trip_id=trip_id, kind="interpret", target_version=decision.target_version,
                            provider=provider.name, request_id=payload.request_id, fingerprint=fingerprint,
                            previous_status=trip.status, decision_id=decision_id)
            state.runs[run.id], state.active_run_id = run, run.id
            return self._view(run)

    def confirm_decision(self, trip_id, decision_id, user, payload):
        with self.store.transaction(trip_id) as (trip, state):
            self._authorize(trip, user, organizer=True)
            if trip.status != "awaiting_decision" or state.active_run_id:
                conflict("invalid_state", "当前阶段不能确认协商解读")
            decision = next((d for d in state.decisions if d.id == decision_id), None)
            if decision is None:
                raise BusinessError(404, "decision_not_found", "待决策事项不存在")
            if decision.withdrawn or decision.target_version != len(state.plans) + 1:
                conflict("stale_decision", "这条协商记录属于旧版本，请查看当前讨论")
            if decision.kind == "revision" and decision.feedback_fingerprint != self._feedback_fingerprint(trip, state):
                conflict("stale_consensus", "成员反馈已变化，请重新提交并确认小队结论")
            if decision.option_effects and decision.selected_option_index is None:
                conflict("option_required", "请先明确选择取舍选项并查看解读")
            if decision.revision != payload.expected_revision or decision.status not in {"interpreted", "confirmed"}:
                conflict("stale_decision", "请先查看最新解读再确认")
            decision.status = "confirmed"
            return decision


business_store = BusinessStore(sqlite_repository)
# Provider assembly is centralised in main.py via resolve_provider().
business_service = BusinessService(business_store)
