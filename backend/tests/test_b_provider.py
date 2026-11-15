"""B module tests. No network, no API key, no new test dependency."""
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from app.agents.review_agent import ReviewAgent
from app.schemas import CityStop, Member, Plan, Trip
from app.schemas.business import DecisionQuestion
from app.schemas.preference import PreferenceRecord
from app.services.b_llm_client import DeepSeekClient, PlannerError
from app.services.b_planning_provider import BPlanningProvider, DeterministicPlanner
from app.services.planning_port import PlanningInput
from app.validators.business_validator import validate_plan


def poi(poi_id, name, *, ticket=0.0, category="museum"):
    return SimpleNamespace(id=poi_id, name=name, city="广州", district="天河区",
                           category=category, ticket_cny=ticket, suggested_minutes=120)


POIS = [poi("gz-gd-museum", "广东省博物馆"), poi("gz-chen-clan", "陈家祠", ticket=10.0),
        poi("gz-library", "广州图书馆", category="other")]


class FakeCatalog:
    def __init__(self, pois):
        self.pois = pois

    def list_pois(self, city=None, *, keyword=None, limit=100, **kwargs):
        found = [p for p in self.pois if keyword is None or keyword in p.name]
        return found[:limit]


def issue(message, blocking=False):
    return SimpleNamespace(code="missing_field", message=message, blocking=blocking)


def bundle(pois, *, status="ready", issues=()):
    places = [SimpleNamespace(key=f"p{i}", query=p.name, city=p.city, status="resolved",
                              candidates=[p], selected=p, opening=None, field_quality={})
              for i, p in enumerate(pois)]
    return SimpleNamespace(status=status, places=places, legs=[], issues=list(issues),
                           request_hash="probe-hash")


class FakeDataService:
    def __init__(self, result):
        self.result = result

    def prepare(self, request):
        return self.result

    def prepare_for_run(self, trip_id, run_id, request):
        return self.result


def trip():
    return Trip(id="b-test-trip", title="B 测试", start_date="2026-11-17", start_time="09:00",
                end_date="2026-11-18", end_time="18:00", days=2, status="planning",
                cities=[CityStop(city="广州", theme="文化")],
                members=[Member(id="u1", nickname="甲", submitted=True)])


def preference(**kwargs):
    values = {"trip_id": "b-test-trip", "user_id": "u1", "updated_at": datetime(2026, 11, 15),
              "budget": 100.0, "pace": "balanced", "must_visit": [], "avoid": [], "submitted": True}
    values.update(kwargs)
    return PreferenceRecord(**values)


def context(**kwargs):
    values = {"trip": trip(), "target_version": 1, "preferences": [preference()],
              "previous_plan": None, "feedback": [], "decisions": [], "run_id": None}
    values.update(kwargs)
    return PlanningInput(**values)


def _provider(result, *, bind_run, planner):
    return BPlanningProvider(
        planner=planner or DeterministicPlanner(),
        bind_run=bind_run,
        data_service=FakeDataService(result or bundle(POIS, issues=[issue("营业时间尚未核实")])),
        catalog=FakeCatalog(POIS),
    )


def test_plan_is_valid_and_poi_ids_come_from_catalog():
    result = _provider(None, bind_run=False, planner=None).generate(context())
    assert isinstance(result, Plan)
    assert {node.poi_id for day in result.days for node in day.nodes if node.poi_id} <= {p.id for p in POIS}
    assert not [i.code for i in validate_plan(result, trip(), [preference()]) if i.severity == "error"]
    assert any("供数提示" in warning for warning in result.warnings)


def test_changed_preferences_change_the_result():
    first = _provider(None, bind_run=False, planner=None).generate(context())
    changed = _provider(None, bind_run=False, planner=None).generate(
        context(preferences=[preference(budget=5.0, pace="relaxed", must_visit=["陈家祠"], avoid=["广东省博物馆"])]))
    assert first.model_dump() != changed.model_dump()
    assert "自由活动" in "".join(node.title for day in changed.days for node in day.nodes)


def test_unknown_poi_id_is_rejected():
    class BadPlanner:
        name = "bad"

        def plan(self, spec):
            raw = DeterministicPlanner().plan(spec)
            raw["days"][0]["nodes"][0]["poi_id"] = "invented:poi"
            return raw

    with pytest.raises(PlannerError, match="非 A 目录"):
        _provider(None, bind_run=False, planner=BadPlanner()).generate(context())


def test_malformed_model_output_is_explicit_error():
    class BadPlanner:
        name = "bad"

        def plan(self, spec):
            return []

    with pytest.raises(PlannerError, match="顶层应为对象"):
        _provider(None, bind_run=False, planner=BadPlanner()).generate(context())


def test_ambiguous_place_returns_shareable_questions_before_v1():
    ambiguous = SimpleNamespace(key="p0", query="博物馆", city="广州", status="ambiguous",
                                candidates=POIS, selected=None, opening=None, field_quality={})
    result = SimpleNamespace(status="needs_clarification", places=[ambiguous], legs=[], issues=[issue("需要选择候选", True)])
    questions = _provider(result, bind_run=False, planner=None).generate(context())
    assert isinstance(questions, list) and all(isinstance(q, DecisionQuestion) for q in questions)
    assert 2 <= len(questions[0].options) <= 6
    assert "u1" not in questions[0].question and "预算" not in questions[0].question


def test_no_reliable_place_fails_explicitly():
    empty = SimpleNamespace(key="p0", query="未知", city="广州", status="not_found",
                            candidates=[], selected=None, opening=None, field_quality={})
    result = SimpleNamespace(status="unavailable", places=[empty], legs=[], issues=[issue("无可靠匹配", True)])
    with pytest.raises(PlannerError, match="没有可核实的目录地点"):
        _provider(result, bind_run=False, planner=None).generate(context())


def test_run_binding_requires_run_id():
    with pytest.raises(PlannerError, match="run_id"):
        _provider(None, bind_run=True, planner=None).generate(context())


def test_repair_stays_within_catalog_ids():
    provider_instance = _provider(None, bind_run=False, planner=None)
    plan = provider_instance.generate(context())
    from app.schemas.agent import ValidationIssue
    repaired = provider_instance.repair(context(), plan, [ValidationIssue(code="budget_exceeded", severity="error", message="超预算")])
    assert isinstance(repaired, Plan)
    assert {n.poi_id for d in repaired.days for n in d.nodes if n.poi_id} <= {p.id for p in POIS}


def test_review_agent_items_trace_back_to_original_opinion():
    agent = ReviewAgent()
    items = agent.merge_feedback([
        {"decision": "needs_changes", "content": "希望少走路", "user_id": "u2", "version": 1, "node_id": "n1-1"},
        {"decision": "accept", "content": "", "user_id": "u3", "version": 1, "node_id": None},
    ])
    assert len(items) == 1 and items[0]["original_text"] == "希望少走路" and items[0]["source_user_id"] == "u2"
    explained = agent.explain_plan(_provider(None, bind_run=False, planner=None).generate(context()))
    assert explained["days"] and explained["estimated_cost_per_member_cny"] is not None


def test_interpret_is_bounded_and_never_relaxes_constraints():
    question = DecisionQuestion(question="去哪个博物馆？", options=["广东省博物馆", "陈家祠"])
    text = _provider(None, bind_run=False, planner=None).interpret(question, "大家同意去省博")
    assert 0 < len(text) <= 4000 and "大家同意去省博" in text and "未自动修改" in text


def test_deepseek_client_reports_connection_and_format_errors(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", offline)
    with pytest.raises(PlannerError, match="连接失败"):
        DeepSeekClient().chat_json("system", "user")

    monkeypatch.setattr(httpx, "post", lambda *a, **k: SimpleNamespace(
        status_code=200, json=lambda: {"choices": [{"message": {"content": "not-json"}}]}))
    with pytest.raises(PlannerError, match="返回格式错误"):
        DeepSeekClient().chat_json("system", "user")

    monkeypatch.setattr(httpx, "post", lambda *a, **k: SimpleNamespace(status_code=401, json=lambda: {}))
    with pytest.raises(PlannerError, match="HTTP 401"):
        DeepSeekClient().chat_json("system", "user")
