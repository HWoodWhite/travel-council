"""B module tests. No network, no API key, no new test dependency."""
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from app.agents.review_agent import ReviewAgent
from app.schemas import CityStop, Member, Plan, Trip
from app.schemas.agent import ValidationIssue
from app.schemas.business import DecisionQuestion, DecisionRecord, FeedbackRecord
from app.schemas.preference import PreferenceRecord
from app.services.b_llm_client import DeepSeekClient, PlannerError
from app.services.b_planning_provider import (
    BPlanningProvider, DeepSeekPlanner, DeterministicPlanner, UNVERIFIED_PREFIX, resolve_provider,
)
from app.services.planning_port import PlanningInput
from app.validators.business_validator import validate_plan


def poi(poi_id, name, *, ticket=0.0, category="museum", city="广州", district="天河区"):
    return SimpleNamespace(id=poi_id, name=name, city=city, district=district,
                           category=category, ticket_cny=ticket, suggested_minutes=120)


POIS = [poi("gz-gd-museum", "广东省博物馆"), poi("gz-chen-clan", "陈家祠", ticket=10.0),
        poi("gz-library", "广州图书馆", category="other")]
FS_POIS = [poi("fs-zumiao", "佛山祖庙", ticket=5.0, city="佛山", district="禅城区")]


class FakeCatalog:
    def __init__(self, pois):
        self.pois = pois

    def list_pois(self, city=None, *, keyword=None, limit=100, **kwargs):
        found = [p for p in self.pois
                 if (city is None or p.city == city) and (keyword is None or keyword in p.name)]
        return found[:limit]

    def get_poi(self, poi_id):
        return next((p for p in self.pois if p.id == poi_id), None)


def issue(message, blocking=False, code="missing_field", place_key=None):
    return SimpleNamespace(code=code, message=message, blocking=blocking,
                           place_key=place_key, leg_index=None)


def bundle(pois, *, status="ready", issues=()):
    places = [SimpleNamespace(key=f"p{i}", query=p.name, city=p.city, status="resolved",
                              candidates=[p], selected=p, opening=None, field_quality={})
              for i, p in enumerate(pois)]
    return SimpleNamespace(status=status, places=places, legs=[], issues=list(issues), external_requests=0,
                           request_hash="probe-hash")


class FakeDataService:
    def __init__(self, result):
        self.result = result

    def prepare(self, request):
        return self.result

    def prepare_for_run(self, trip_id, run_id, request, *, current_attempts_only=False):
        return self.result


def trip(cities=None):
    return Trip(id="b-test-trip", title="B 测试", start_date="2026-11-17", start_time="09:00",
                end_date="2026-11-18", end_time="18:00", days=2, status="planning",
                cities=cities or [CityStop(city="广州", theme="文化")],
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


def _provider(result, *, bind_run, planner, catalog=None, pois=None):
    known = pois or POIS
    return BPlanningProvider(
        planner=planner or DeterministicPlanner(),
        bind_run=bind_run,
        data_service=FakeDataService(result or bundle(known, issues=[issue("营业时间尚未核实")])),
        catalog=catalog or FakeCatalog(known),
    )


def test_plan_is_valid_and_poi_ids_come_from_catalog():
    result = _provider(None, bind_run=False, planner=None).generate(context())
    assert isinstance(result, Plan)
    assert {node.poi_id for day in result.days for node in day.nodes if node.poi_id} <= {p.id for p in POIS}
    assert not [i.code for i in validate_plan(result, trip(), [preference()]) if i.severity == "error"]
    assert any(UNVERIFIED_PREFIX in warning for warning in result.warnings)


def test_supply_warnings_only_describe_selected_places_and_retain_global_uncertainty():
    supplied = bundle(POIS, issues=[issue("营业未知", place_key="p0"),
                                   issue("票价未知", place_key="p1"), issue("其他全局提醒")])
    warnings = BPlanningProvider._warnings(supplied, {POIS[0].id})
    assert any("广东省博物馆" in text and "营业未知" in text for text in warnings)
    assert not any("票价未知" in text for text in warnings)
    assert any("其他全局提醒" in text for text in warnings)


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


def test_required_place_ignores_cached_hotspot_and_station_before_selecting_local_attraction():
    invalid = [poi(f"amap:hotspot{i}", "陈家祠", category="other") for i in range(9)]
    for item in invalid:
        item.provider, item.provider_typecode = "amap", "190700"
    invalid += [poi("amap:legacy", "陈家祠", category="other"),
                poi("amap:station", "陈家祠", category="transport")]
    invalid[-2].provider = "amap"  # Old rows lack the original typecode.
    provider = _provider(None, bind_run=False, planner=None, pois=invalid + POIS)
    query = provider._build_request(context(preferences=[preference(must_visit=["陈家祠"])])).places[0]
    assert query.selected_poi_id == "gz-chen-clan" and query.categories == ["museum"]

    provider = _provider(None, bind_run=False, planner=None, pois=invalid)
    query = provider._build_request(context(preferences=[preference(must_visit=["陈家祠"])])).places[0]
    assert query.query == "陈家祠" and query.selected_poi_id is None
    assert "other" not in query.categories and "transport" not in query.categories


def test_model_cannot_turn_address_hotspot_into_a_sightseeing_stop():
    provider = _provider(None, bind_run=False, planner=None)
    raw = provider.generate(context()).model_dump(mode="json")
    node = raw["days"][0]["nodes"][0]
    node.update(poi_id="amap:hotspot", type="poi")
    allowed = {p.id: provider._poi_entry(p) for p in POIS}
    allowed["amap:hotspot"] = {"name": "陈家祠", "city": "广州", "category": "other",
                                "provider_typecode": "190700", "ticket_cny": None}
    with pytest.raises(PlannerError, match="地址、交通设施"):
        provider._finalize(context(), raw, allowed, [])


def test_meal_price_and_name_do_not_prove_vegetarian_suitability():
    provider = _provider(None, bind_run=False, planner=None)
    raw = provider.generate(context()).model_dump(mode="json")
    node = raw["days"][0]["nodes"][0]
    node.update(type="meal", poi_id="amap:meal", description="有素食菜品，完全满足素食要求。")
    raw["summary"] = "广州文化一日游。餐馆提供素食菜品。"
    allowed = {p.id: provider._poi_entry(p) for p in POIS}
    allowed["amap:meal"] = {"id": "amap:meal", "name": "普通粤菜馆", "city": "广州", "category": "meal",
                           "address": "中山七路1号", "reference_cost_cny": 80,
                           "reference_cost_source": {"note": "高德参考人均", "url": "https://example.com"}}
    plan = provider._finalize(context(preferences=[preference(dietary_restrictions=["素食", "不吃辣"])]),
                              raw, allowed, [])
    meal = plan.days[0].nodes[0]
    assert meal.title == "普通粤菜馆" and meal.estimated_cost == 80 and meal.cost_status == "estimated"
    assert "有素食菜品" not in meal.description and "完全满足" not in meal.description
    assert "素食、不吃辣" in meal.description and "尚未核实" in meal.description
    assert "中山七路1号" in meal.description and "高德参考人均" in meal.description
    assert "提供素食" not in plan.summary and "饮食要求尚未核实" in plan.summary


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
    result = SimpleNamespace(status="needs_clarification", places=[ambiguous], legs=[],
                             issues=[issue("需要选择候选", True)], request_hash="x")
    questions = _provider(result, bind_run=False, planner=None).generate(context())
    assert isinstance(questions, list) and all(isinstance(q, DecisionQuestion) for q in questions)
    assert 2 <= len(questions[0].options) <= 6
    assert "u1" not in questions[0].question and "预算" not in questions[0].question
    assert "gz-gd-museum" in " ".join(questions[0].options)


def test_no_reliable_place_fails_explicitly():
    empty = SimpleNamespace(key="p0", query="未知", city="广州", status="not_found",
                            candidates=[], selected=None, opening=None, field_quality={})
    result = SimpleNamespace(status="unavailable", places=[empty], legs=[],
                             issues=[issue("无可靠匹配", True)], request_hash="x")
    with pytest.raises(PlannerError, match="没有可核实的目录地点"):
        _provider(result, bind_run=False, planner=None).generate(context())


def test_run_binding_requires_run_id():
    with pytest.raises(PlannerError, match="run_id"):
        _provider(None, bind_run=True, planner=None).generate(context())


def test_repair_stays_within_catalog_ids_and_keeps_unverified_warnings():
    provider_instance = _provider(None, bind_run=False, planner=None)
    plan = provider_instance.generate(context())
    assert any(UNVERIFIED_PREFIX in warning for warning in plan.warnings)
    repaired = provider_instance.repair(
        context(), plan, [ValidationIssue(code="budget_exceeded", severity="error", message="超预算")])
    assert isinstance(repaired, Plan)
    assert {n.poi_id for d in repaired.days for n in d.nodes if n.poi_id} <= {p.id for p in POIS}
    assert any(UNVERIFIED_PREFIX in warning for warning in repaired.warnings)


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


def test_unknown_price_is_marked_as_unverified():
    unknown = [poi("gz-unknown", "待核实景点", ticket=None)]
    result = _provider(bundle(unknown), bind_run=False, planner=None,
                       catalog=FakeCatalog(unknown), pois=unknown).generate(context())
    text = " ".join(result.warnings) + result.summary
    assert "费用待核实" in text
    assert "不能据此判断整趟行程未超预算" in text
    assert any(w.startswith(UNVERIFIED_PREFIX) and "费用待核实" in w for w in result.warnings)


def test_multi_city_nodes_match_poi_city():
    all_pois = POIS + FS_POIS
    multi = trip([CityStop(city="广州", theme="文化"), CityStop(city="佛山", theme="岭南")])
    result = _provider(bundle(all_pois), bind_run=False, planner=None,
                       catalog=FakeCatalog(all_pois), pois=all_pois).generate(context(trip=multi))
    by_id = {p.id: p.city for p in all_pois}
    for day in result.days:
        for node in day.nodes:
            if node.poi_id:
                assert node.city == by_id[node.poi_id]
    assert any(node.poi_id == "fs-zumiao" for day in result.days for node in day.nodes if node.poi_id)


def test_confirmed_decision_maps_back_to_selected_poi():
    ambiguous = [poi("mct:1", "省博", district="天河区"), poi("amap:1", "省博", district="荔湾区")]
    catalog = FakeCatalog(ambiguous)
    q_bundle = SimpleNamespace(
        status="needs_clarification",
        places=[SimpleNamespace(key="p0", query="省博", city="广州", status="ambiguous",
                                candidates=ambiguous, selected=None, opening=None, field_quality={})],
        legs=[], issues=[], request_hash="x")
    probe = _provider(q_bundle, bind_run=False, planner=None, catalog=catalog, pois=ambiguous)
    questions = probe.generate(context(preferences=[preference(must_visit=["省博"])]))
    assert isinstance(questions, list)
    options = questions[0].options
    assert "〔目录ID:amap:1〕" in " ".join(options)

    decision = DecisionRecord(id="d1", question=questions[0].question, options=options,
                              status="confirmed", content=f"选 {options[1]}",
                              interpretation="已解读", revision=1)
    confirmed_ctx = context(preferences=[preference(must_visit=["省博"])], decisions=[decision])
    request = probe._build_request(confirmed_ctx)
    assert request.places and request.places[0].selected_poi_id == "amap:1"


def test_unresolved_decision_keeps_asking_instead_of_first_hit():
    ambiguous = [poi("mct:1", "省博"), poi("amap:1", "省博")]
    catalog = FakeCatalog(ambiguous)
    decision = DecisionRecord(id="d1", question="去哪一个？", options=["省博", "省博"],
                              status="confirmed", content="就按群里的结论办", interpretation="", revision=1)
    probe = _provider(bundle(ambiguous), bind_run=False, planner=None,
                      catalog=catalog, pois=ambiguous)
    request = probe._build_request(context(preferences=[preference(must_visit=["省博"])],
                                           decisions=[decision]))
    assert request.places[0].selected_poi_id is None


def test_hard_blocker_replaces_place_then_fails():
    closed = issue("已确认当天关闭", True, code="place_closed", place_key="p0")
    with pytest.raises(PlannerError, match="数据阻塞"):
        _provider(bundle(POIS, issues=[closed]), bind_run=False, planner=None).generate(
            context(preferences=[preference(must_visit=[POIS[0].name])]))


def test_service_error_fails_explicitly():
    error = issue("配额耗尽", True, code="quota_exceeded")
    with pytest.raises(PlannerError, match="供数服务失败"):
        _provider(bundle(POIS, issues=[error]), bind_run=False, planner=None).generate(context())


def test_constraints_carry_availability_dietary_and_interests():
    pref = preference(available_from="2026-11-17 10:00", available_until="2026-11-17 18:00",
                      dietary_restrictions=["素食"], interests=["博物馆"], dietary_note="不吃辣")
    result = _provider(None, bind_run=False, planner=None)._constraints(context(preferences=[pref]))
    assert result["member_availability"][0]["available_from"] == "2026-11-17 10:00"
    assert result["dietary_restrictions"] == ["素食"]
    assert result["interests"] == ["博物馆"]
    assert "不吃辣" in result["text_constraints"]


def test_repair_uses_feedback_and_decisions():
    captured = {}

    class CapturePlanner:
        name = "capture"

        def plan(self, spec):
            return DeterministicPlanner().plan(spec)

        def repair(self, spec, plan, issues):
            captured.update(spec)
            return DeterministicPlanner().repair(spec, plan, issues)

    provider_instance = _provider(None, bind_run=False, planner=CapturePlanner())
    plan = provider_instance.generate(context())
    feedback = FeedbackRecord(plan_id=plan.id, decision="needs_changes", content="希望少走路",
                              user_id="u1", version=1)
    provider_instance.repair(
        context(feedback=[feedback]), plan,
        [ValidationIssue(code="budget_exceeded", severity="error", message="超预算")])
    assert captured["feedback"][0]["content"] == "希望少走路"
    assert "member_availability" in captured["constraints"]


def test_resolve_provider_modes(monkeypatch):
    monkeypatch.setenv("B_PLANNER_BACKEND", "deterministic")
    assert resolve_provider("") is None
    assert resolve_provider("unknown") is None
    assert resolve_provider("mock").name == "mock-template"
    assert resolve_provider("b").name == "b-deterministic"


def test_model_wrong_city_is_corrected_by_poi_id():
    class WrongCityPlanner:
        name = "wrong-city"

        def plan(self, spec):
            raw = DeterministicPlanner().plan(spec)
            for day in raw["days"]:
                for node in day["nodes"]:
                    if node.get("poi_id"):
                        node["city"] = "佛山"
            return raw

    result = _provider(None, bind_run=False, planner=WrongCityPlanner()).generate(context())
    by_id = {p.id: p.city for p in POIS}
    for day in result.days:
        for node in day.nodes:
            if node.poi_id:
                assert node.city == by_id[node.poi_id]


def test_total_cost_equals_sum_of_node_costs():
    class TotalPlanner:
        name = "total"

        def plan(self, spec):
            raw = DeterministicPlanner().plan(spec)
            raw["estimated_cost_per_member"] = 9999.0
            return raw

    result = _provider(None, bind_run=False, planner=TotalPlanner()).generate(context())
    node_sum = round(sum(n.estimated_cost for d in result.days for n in d.nodes), 2)
    assert result.estimated_cost_per_member == node_sum
    assert result.estimated_cost_per_member != 9999.0


def test_estimated_and_verified_costs_are_distinguished():
    class MealPlanner:
        name = "meal"

        def plan(self, spec):
            raw = DeterministicPlanner().plan(spec)
            raw["days"][0]["nodes"].append({
                "id": "n0-meal", "poi_id": None, "type": "meal", "city": "广州",
                "title": "午餐", "start_time": "12:00", "end_time": "13:00",
                "estimated_cost": 80, "description": "AI 估算",
            })
            return raw

    result = _provider(None, bind_run=False, planner=MealPlanner()).generate(context())
    text = " ".join(result.warnings)
    assert "AI 估算" in text and "午餐" in text
    node_sum = round(sum(n.estimated_cost for d in result.days for n in d.nodes), 2)
    assert result.estimated_cost_per_member == node_sum


def test_multi_city_quota_keeps_later_cities():
    guangzhou = [poi(f"gz-{i}", f"广州景点{i}", city="广州") for i in range(12)]
    foshan = [poi("fs-zumiao", "佛山祖庙", city="佛山", ticket=5.0)]
    all_pois = guangzhou + foshan
    catalog = FakeCatalog(all_pois)
    multi = trip([CityStop(city="广州", theme="文化"), CityStop(city="佛山", theme="岭南")])
    provider = _provider(bundle(all_pois), bind_run=False, planner=None,
                         catalog=catalog, pois=all_pois)
    request = provider._build_request(context(trip=multi))
    guangzhou_places = [p for p in request.places if p.city == "广州"]
    foshan_places = [p for p in request.places if p.city == "佛山"]
    assert foshan_places, "第二个城市应有景点进入规划输入"
    assert len(guangzhou_places) <= 5


def test_repair_keeps_expired_price_unverified():
    raw = poi("gz-expired", "过期景点", ticket=10.0)
    normalized = poi("gz-expired", "过期景点", ticket=None)
    provider = _provider(bundle([normalized]), bind_run=False, planner=None,
                         catalog=FakeCatalog([raw]), pois=[normalized])
    plan = provider.generate(context())
    assert any("费用待核实" in w for w in plan.warnings)
    repaired = provider.repair(context(), plan,
                               [ValidationIssue(code="schedule_overlap", severity="error", message="时间重叠")])
    assert any("费用待核实" in w for w in repaired.warnings)
    assert all(n.estimated_cost == 0.0 for d in repaired.days for n in d.nodes if n.poi_id)


def test_generated_prose_cannot_override_structured_unknown_price():
    place = poi("museum:unknown", "未知费用博物馆", ticket=None)

    class OverconfidentPlanner(DeterministicPlanner):
        def plan(self, spec):
            raw = super().plan(spec)
            raw["summary"] = "文化两日游。全部费用均未超预算。"
            raw["warnings"] = ["票价按0计。"]
            raw["days"][0]["nodes"][0]["description"] = "参观常设展。票价未知按0计。"
            return raw

    plan = _provider(bundle([place]), bind_run=False, planner=OverconfidentPlanner(), pois=[place]).generate(context())
    assert plan.summary == "文化两日游。"
    assert plan.days[0].nodes[0].description == "参观常设展。"
    assert plan.days[0].nodes[0].cost_status == "unknown"
    assert not any("按0计" in w for w in plan.warnings)
    assert plan.budget_status == "undetermined"


def test_traffic_checks_use_only_scheduled_stops_and_actual_day(monkeypatch):
    from app.schemas.catalog import Poi
    from app.schemas.planning_data import PlaceQuery, PlanningDataRequest
    from datetime import date

    places = [Poi(id=f"place:{i}", name=f"场馆 {i}", city="广州", category="museum",
                  longitude=113.32 + i * 0.001, latitude=23.11, coordinate_system="GCJ-02",
                  sources=[{"url": "https://example.com/catalog", "checked_on": "2026-11-17", "note": "测试目录"}]) for i in range(5)]
    provider = _provider(bundle(places), bind_run=False, planner=None, pois=places)
    ctx = context()
    plan = provider.generate(ctx)
    plan.days[0].nodes = plan.days[0].nodes[:1]
    seen = []

    def no_route(context, request):
        if request.revision == 3:
            return SimpleNamespace(places=[])
        seen.append(request)
        return SimpleNamespace(legs=[SimpleNamespace(index=0, status="unavailable", route=None)],
                               issues=[SimpleNamespace(leg_index=0, message="该时段未返回路线")], external_requests=0)

    monkeypatch.setattr(provider, "_supply", no_route)
    request = PlanningDataRequest(visit_date=date(2026, 11, 17), allow_online=True,
                                  places=[PlaceQuery(key="candidate", city="广州", query="目录候选")])
    original_ids = [node.poi_id for node in plan.days[1].nodes]
    result = provider._check_transfers(ctx, plan, request)
    assert [place.selected_poi_id for place in seen[0].places] == original_ids
    assert all(p.visit_date == date(2026, 11, 18) for p in seen[0].places)
    assert {leg.mode for leg in seen[0].legs} == {"walking", "transit", "driving"}
    assert all(leg.service_date == date(2026, 11, 18) for leg in seen[0].legs)
    assert any("第2天" in warning and "该时段未返回路线" in warning for warning in result.warnings)


def test_deepseek_can_correct_an_unprovided_location_once_without_expanding_candidates():
    import json

    class Client:
        attempts = 0

        def chat_json(self, system_prompt, user_prompt):
            self.attempts += 1
            payload = json.loads(user_prompt)
            if self.attempts == 1:
                raw = DeterministicPlanner().plan(payload)
                raw["days"][0]["nodes"][0]["poi_id"] = "not-in-supply"
                return raw
            assert payload["validation_issues"][0]["code"] == "invalid_model_output"
            return DeterministicPlanner().plan(payload["spec"])

    client = Client()
    plan = _provider(None, bind_run=False, planner=DeepSeekPlanner(client)).generate(context())
    assert client.attempts == 2
    assert all(n.poi_id in {p.id for p in POIS} for d in plan.days for n in d.nodes if n.poi_id)


def test_ambiguous_questions_expose_structured_effects_for_the_original_query():
    candidates = [poi("park:1", "越秀公园", category="park"),
                  poi("park:2", "黄花岗公园", category="park")]
    ambiguous = SimpleNamespace(key="p0", query="公园", city="广州", status="ambiguous",
                                candidates=candidates, selected=None, opening=None, field_quality={})
    supply = SimpleNamespace(status="needs_clarification", places=[ambiguous], legs=[],
                             issues=[], request_hash="ambiguous")
    provider = _provider(supply, bind_run=False, planner=None, pois=candidates)
    questions = provider.generate(context(preferences=[preference(must_visit=["公园"])]))
    assert questions[0].kind == "place_selection" and questions[0].target_version == 1
    assert questions[0].option_effects[0].replace_must_visit == {"公园": "park:1"}
    assert questions[0].option_effects[1].replace_must_visit == {"公园": "park:2"}


def test_confirmed_structured_choice_is_shared_by_planner_request_and_validator():
    from app.services.decision_constraints import effective_preferences

    parks = [poi("park:1", "越秀公园", category="park"),
             poi("park:2", "黄花岗公园", category="park")]
    decision = DecisionRecord(
        id="park-decision", question="选择公园", options=[p.name for p in parks],
        kind="place_selection", target_version=1, status="confirmed", revision=2,
        selected_option_index=1,
        option_effects=[{"replace_must_visit": {"公园": p.id}} for p in parks],
    )
    ctx = context(preferences=[preference(must_visit=["公园"])], decisions=[decision])
    provider = _provider(bundle(parks), bind_run=False, planner=None,
                         catalog=FakeCatalog(parks), pois=parks)
    assert provider._build_request(ctx).places[0].selected_poi_id == "park:2"
    plan = provider.generate(ctx)
    assert plan.days[0].nodes[0].poi_id == "park:2"
    assert not [i for i in validate_plan(plan, ctx.trip, effective_preferences(
        ctx.preferences, ctx.decisions, ctx.target_version)) if i.severity == "error"]
    assert ctx.preferences[0].must_visit == ["公园"]


def test_hard_conflict_questions_do_not_expose_members_and_require_explicit_tradeoff():
    ctx = context(preferences=[preference(must_visit=["陈家祠"]),
                               preference(user_id="u2", must_visit=[], avoid=["陈家祠"])])
    provider = _provider(None, bind_run=False, planner=None)
    questions = provider.generate(ctx)
    assert len(questions) == 1 and questions[0].kind == "hard_conflict"
    assert "u1" not in questions[0].question and "u2" not in questions[0].question
    assert questions[0].option_effects[0].waive_avoid == ["陈家祠"]
    assert questions[0].option_effects[1].waive_must_visit == ["陈家祠"]


@pytest.mark.parametrize("selected", [0, 1])
def test_confirmed_hard_conflict_choice_can_generate_a_valid_plan(selected):
    from app.services.decision_constraints import effective_preferences

    prefs = [preference(must_visit=["陈家祠"]),
             preference(user_id="u2", must_visit=[], avoid=["陈家祠"])]
    ctx = context(preferences=prefs)
    provider = _provider(None, bind_run=False, planner=None)
    question = provider.generate(ctx)[0]
    decision = DecisionRecord(id="conflict", **question.model_dump(),
                              status="confirmed", selected_option_index=selected, revision=1)
    ctx.decisions = [decision]
    result = provider.generate(ctx)
    assert isinstance(result, Plan)
    ids = {n.poi_id for day in result.days for n in day.nodes}
    assert ("gz-chen-clan" in ids) == (selected == 0)
    assert not [i for i in validate_plan(result, ctx.trip, effective_preferences(
        prefs, ctx.decisions, ctx.target_version)) if i.severity == "error"]
    assert prefs[0].must_visit == ["陈家祠"] and prefs[1].avoid == ["陈家祠"]


def test_same_place_id_and_name_are_one_hard_conflict():
    ctx = context(preferences=[preference(must_visit=["gz-chen-clan"]),
                               preference(user_id="u2", must_visit=[], avoid=["陈家祠"])])
    questions = _provider(None, bind_run=False, planner=None).generate(ctx)
    assert questions[0].kind == "hard_conflict"
    assert questions[0].option_effects[0].replace_must_visit == {"gz-chen-clan": "gz-chen-clan"}


def test_unconfirmed_hard_choice_does_not_silently_waive_a_requirement():
    provider = _provider(None, bind_run=False, planner=None)
    ctx = context(preferences=[preference(must_visit=["陈家祠"]),
                               preference(user_id="u2", must_visit=[], avoid=["陈家祠"])])
    question = provider.generate(ctx)[0]
    ctx.decisions = [DecisionRecord(id="unconfirmed", **question.model_dump(),
                                    status="interpreted", selected_option_index=0, revision=1)]
    assert isinstance(provider.generate(ctx), list)


def test_place_selection_cannot_make_a_different_catalog_place_pass_validation():
    from app.services.decision_constraints import effective_preferences

    decision = DecisionRecord(
        id="selection", question="选择公园", options=["不存在", "其他"],
        kind="place_selection", status="confirmed", selected_option_index=0,
        option_effects=[{"replace_must_visit": {"公园": "invented:park"}}, {}],
    )
    ctx = context(preferences=[preference(must_visit=["公园"])], decisions=[decision])
    plan = _provider(None, bind_run=False, planner=None).generate(ctx)
    assert "missing_required_place" in [i.code for i in validate_plan(
        plan, ctx.trip, effective_preferences(ctx.preferences, ctx.decisions, 1))]


def test_confirmed_place_choice_does_not_relax_a_budget_error():
    from app.services.decision_constraints import effective_preferences

    decision = DecisionRecord(
        id="selection", question="选择场馆", options=["陈家祠", "省博"],
        kind="place_selection", status="confirmed", selected_option_index=0,
        option_effects=[{"replace_must_visit": {"场馆": "gz-chen-clan"}}, {}],
    )
    ctx = context(preferences=[preference(must_visit=["场馆"], budget=1)], decisions=[decision])
    plan = _provider(None, bind_run=False, planner=None).generate(
        context(preferences=[preference(must_visit=["陈家祠"], budget=100)]))
    assert "budget_exceeded" in [i.code for i in validate_plan(
        plan, ctx.trip, effective_preferences(ctx.preferences, ctx.decisions, 1))]
