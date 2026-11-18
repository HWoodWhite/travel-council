"""B module tests. No network, no API key, no new test dependency."""
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from app.agents.review_agent import ReviewAgent
from app.schemas import CityStop, Member, Plan, Trip
from app.schemas.agent import ValidationIssue
from app.schemas.business import DecisionQuestion, DecisionRecord, FeedbackRecord
from app.schemas.plan import PlanTransfer, TimelineNode, TransferOption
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


@pytest.mark.parametrize("suffix", ["东门收票处", "验票点", "检票口", "自助取票机"])
def test_map_ticketing_facility_cannot_become_a_sightseeing_stop(suffix):
    from app.services.itinerary_candidates import visit_candidate
    from app.services.planning_data_service import is_required_visit_candidate

    actual = poi("amap:real-attraction", "佛山市祖庙博物馆", category="museum")
    facility = poi("amap:ticket-facility", "佛山市祖庙博物馆" + suffix, category="museum")
    facility.provider, facility.provider_typecode = "amap", "140100"
    assert visit_candidate(actual, [])
    assert not visit_candidate(facility, [])
    assert not is_required_visit_candidate(facility)

    provider = _provider(None, bind_run=False, planner=None)
    raw = provider.generate(context()).model_dump(mode="json")
    raw["days"][0]["nodes"][0].update(poi_id=facility.id, type="poi")
    allowed = {p.id: provider._poi_entry(p) for p in [*POIS, facility]}
    with pytest.raises(PlannerError, match="游客配套设施"):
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
    plan = provider._finalize(context(preferences=[preference(dietary_restrictions=["素食", "不吃辣"],
                                                               dietary_note="这句个性化的饮食备注只给自己看")]),
                              raw, allowed, [])
    meal = plan.days[0].nodes[0]
    assert meal.title == "普通粤菜馆" and meal.estimated_cost == 80 and meal.cost_status == "estimated"
    assert "有素食菜品" not in meal.description and "完全满足" not in meal.description
    assert "素食" not in meal.description and "不吃辣" not in meal.description
    assert "这句个性化的饮食备注只给自己看" not in meal.description
    assert "小队饮食要求尚未核实" in meal.description and "交叉接触" in meal.description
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
    assert set(result["dietary_restrictions"]) == {"素食", "不吃辣"}
    assert result["interests"] == ["博物馆"]
    assert "不吃辣" not in result["text_constraints"]
    assert result["requires_dietary_confirmation"]


def test_unstructured_dietary_answer_only_sends_verification_flag_to_planner():
    private = "只用于本人的合成饮食备注"
    provider = _provider(None, bind_run=False, planner=None)
    ctx = context(preferences=[preference(dietary_note=private, dietary_restrictions=[private])])
    spec = provider._spec(ctx, bundle(POIS), POIS)
    assert spec["constraints"]["requires_dietary_confirmation"]
    assert spec["constraints"]["dietary_restrictions"] == []
    assert private not in str(spec)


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


@pytest.mark.parametrize("has_transit", [False, True])
def test_repair_supplies_sourced_route_conflict_and_walk_cap(has_transit):
    captured = {}

    class CapturePlanner(DeterministicPlanner):
        def repair(self, spec, plan, issues):
            captured.update(spec)
            assert all("transfers" not in day for day in plan["days"])
            return super().repair(spec, plan, issues)

    first, second = POIS[:2]
    ctx = context(preferences=[preference(walking_limit_minutes=60, must_visit=[first.id])])
    provider = _provider(None, bind_run=False, planner=CapturePlanner())
    draft = provider.generate(ctx)
    draft.days[0].nodes = [
        TimelineNode(id="from", poi_id=first.id, title=first.name, city=first.city, type="poi",
                     start_time="09:00", end_time="10:00", description=""),
        TimelineNode(id="to", poi_id=second.id, title=second.name, city=second.city, type="poi",
                     start_time="10:00", end_time="11:00", description=""),
    ]
    options = [TransferOption(mode="walking", duration_minutes=62, walking_minutes=62)]
    if has_transit:
        options.extend([TransferOption(mode="driving"),
                        TransferOption(mode="transit", duration_minutes=28, walking_minutes=17,
                                       max_continuous_walking_minutes=8)])
    draft.days[0].transfers = [PlanTransfer(from_node_id="from", to_node_id="to", from_title=first.name,
                                            to_title=second.name, departure_time="10:00", options=options,
                                            selected_mode="walking" if has_transit else None)]

    issues = validate_plan(draft, ctx.trip, ctx.preferences)
    assert any(issue.code == "walking_limit_exceeded" and issue.node_id == "to" for issue in issues)
    result = provider.repair(ctx, draft, issues)
    repair = captured["walking_repair"]
    assert repair["walking_limit_minutes"] == 60
    case, = repair["transfers"]
    assert case["from"] == {"node_id": "from", "poi_id": first.id, "name": first.name}
    assert case["to"] == {"node_id": "to", "poi_id": second.id, "name": second.name}
    assert case["minimum_known_over_limit_walk_minutes"] == 62
    assert case["known_within_limit"] == ([{"mode": "transit", "duration_minutes": 28,
                                            "continuous_walking_minutes": 8, "total_walking_minutes": 17}]
                                          if has_transit else [])
    assert "替换非必去地点" in repair["action"] and "不得编造接驳" in repair["action"]
    assert any(node.poi_id == first.id for day in result.days for node in day.nodes)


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


def test_unsourced_meal_price_leaves_budget_undetermined():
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
    meal = next(node for node in result.days[0].nodes if node.id == "n0-meal")
    assert meal.title == "餐厅待选" and meal.cost_status == "unknown"
    assert meal.estimated_cost == 0 and result.budget_status == "undetermined"
    assert "AI 估算" not in text and "餐厅待选" in text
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


@pytest.mark.parametrize("replace_required", [False, True])
def test_deepseek_fallback_drops_only_optional_unknown_visits(replace_required):
    import json

    class Client:
        attempts = 0

        def chat_json(self, system_prompt, user_prompt):
            self.attempts += 1
            payload = json.loads(user_prompt)
            spec = payload.get("spec", payload)
            original = DeterministicPlanner().plan(spec)
            original["summary"] = "未经核实的虚构乐园"
            nodes = original["days"][0]["nodes"]
            required = next(i for i, node in enumerate(nodes) if node["poi_id"] == "gz-gd-museum")
            fake = {**nodes[required], "id": "optional-fake", "poi_id": "outside-approved-catalog", "title": "虚构乐园"}
            if replace_required:
                nodes[required] = fake
            else:
                nodes.append(fake)
            return original

    client = Client()
    provider = _provider(None, bind_run=False, planner=DeepSeekPlanner(client))
    ctx = context(preferences=[preference(must_visit=["gz-gd-museum"])])
    if replace_required:
        with pytest.raises(PlannerError, match="必去要求.*城市加完整景点名称"):
            provider.generate(ctx)
    else:
        plan = provider.generate(ctx)
        assert any(node.poi_id == "gz-gd-museum" for day in plan.days for node in day.nodes)
        assert "虚构乐园" not in plan.model_dump_json()
        assert any("候选地点校对" in warning for warning in plan.warnings)
    assert client.attempts == 2


@pytest.mark.parametrize("scenario", ["free_time", "keep_rest", "lost_city", "different_city", "original_empty"])
def test_deepseek_fallback_preserves_trip_coverage_on_sparse_day(scenario):
    import json

    def stop(ident, city, title, *, poi_id=None, kind="poi"):
        return {"id": ident, "poi_id": poi_id, "type": kind, "city": city, "title": title,
                "start_time": "09:00", "end_time": "10:00", "estimated_cost": 30,
                "description": "虚构景点详情"}

    class Client:
        attempts = 0

        def chat_json(self, system_prompt, user_prompt):
            self.attempts += 1
            payload = json.loads(user_prompt)
            raw = DeterministicPlanner().plan(payload.get("spec", payload))
            raw["summary"] = "建议游览虚构景点"
            first = [stop("must", "广州", POIS[0].name, poi_id=POIS[0].id)]
            second = [stop("optional", "佛山" if scenario == "different_city" else "广州", "虚构景点")]
            third = [stop("scope", "佛山", FS_POIS[0].name, poi_id=FS_POIS[0].id)]
            if scenario == "keep_rest":
                second.append(stop("original-rest", "广州", "自由活动预留", kind="rest"))
            if scenario == "lost_city":
                third = [stop("optional-foshan", "佛山", "另一个虚构景点")]
            if scenario == "original_empty":
                first += second
                second = []
            raw["days"] = [{"day": index, "city": city, "theme": "虚构景点", "nodes": nodes}
                           for index, (city, nodes) in enumerate(
                               [("广州", first), ("广州", second), ("佛山", third)], 1)]
            return raw

    client = Client()
    locations = POIS + FS_POIS
    provider = _provider(bundle(locations), bind_run=False, planner=DeepSeekPlanner(client), pois=locations)
    itinerary = trip([CityStop(city="广州", theme="文化"), CityStop(city="佛山", theme="文化")])
    itinerary = itinerary.model_copy(update={"days": 3, "end_date": "2026-11-19"})
    ctx = context(trip=itinerary, preferences=[preference(must_visit=[POIS[0].id])])
    if scenario in {"free_time", "keep_rest"}:
        result = provider.generate(ctx)
        assert {node.poi_id for day in result.days for node in day.nodes if node.poi_id} == {POIS[0].id, FS_POIS[0].id}
        [kept] = result.days[1].nodes
        assert kept.city == "广州" and kept.type == "rest"
        assert kept.start_time == "09:00" and kept.end_time == "10:00"
        assert kept.title == ("自由活动" if scenario == "free_time" else "自由活动预留")
        assert "虚构景点" not in result.model_dump_json()
        assert any("第2天未排入可核对的游览地点" in warning for warning in result.warnings)
    else:
        with pytest.raises(PlannerError, match="地点校对未通过"):
            provider.generate(ctx)
    assert client.attempts == 2


def test_missing_destination_reports_city_and_actual_map_limit(monkeypatch):
    from app.schemas.planning_data import DataIssue

    class UnavailableRegionalSupply:
        def prepare(self, request):
            result = bundle([])
            if request.revision == 4 and request.allow_online:
                result.issues.append(DataIssue(code="project_budget", message="项目高德额度已用完",
                                               place_key="city-visits"))
            return result

    class NeverCallModel:
        name = "no-model"

        def plan(self, spec):
            raise AssertionError("No eligible candidate should stop before model calls")

    monkeypatch.setenv("B_PLANNER_ALLOW_ONLINE", "1")
    monkeypatch.setenv("AMAP_WEB_SERVICE_KEY", "not-a-live-key")
    provider = BPlanningProvider(planner=NeverCallModel(), catalog=FakeCatalog([]),
                                 data_service=UnavailableRegionalSupply(), bind_run=False)
    ctx = context(trip=trip([CityStop(city="延吉", theme="文化")]))
    with pytest.raises(PlannerError, match="延吉.*项目高德额度已用完.*景点全名"):
        provider.generate(ctx)


def test_catalog_city_alias_keeps_trip_label_in_generated_editor_fields():
    local = poi("bian-forest", "森林公园", category="park", city="西双版纳")
    selected_label = "西双版纳傣族自治州"
    ctx = context(trip=trip([CityStop(city=selected_label, theme="自然")]))
    result = _provider(bundle([local]), bind_run=False, planner=None, pois=[local]).generate(ctx)
    assert {day.city for day in result.days} == {selected_label}
    assert {node.city for day in result.days for node in day.nodes} == {selected_label}


def test_open_meal_slot_reuses_only_close_same_city_candidate_and_sourced_cost():
    from datetime import timezone

    from app.schemas.catalog import Poi

    def located(item, longitude):
        return Poi(**vars(item), longitude=longitude, latitude=23.11, coordinate_system="GCJ-02",
                   sources=[{"url": "https://example.com/catalog", "checked_on": "2026-11-18", "note": "测试目录"}])

    west, east = (located(POIS[0], 113.30), located(POIS[1], 113.31))
    near = located(poi("meal:near", "本地餐馆", category="meal"), 113.305)
    distant = located(poi("meal:distant", "偏远餐馆", category="meal"), 113.40)
    other = located(poi("meal:other-city", "另一城市餐馆", category="meal", city="佛山"), 113.305)
    avoided = located(poi("meal:avoid", "需避开的餐馆", category="meal"), 113.305)
    for restaurant, price in [(near, 24), (distant, 5), (other, 2), (avoided, 1)]:
        restaurant.reference_cost_cny = price
        restaurant.reference_cost_source = restaurant.sources[0]
        restaurant.reference_cost_observed_at = datetime.now(timezone.utc)

    class MealPlanner:
        name = "meal"

        def plan(self, spec):
            raw = DeterministicPlanner().plan(spec)
            left, right = raw["days"][0]["nodes"][:2]
            left.update(start_time="09:00", end_time="10:00")
            right.update(start_time="14:00", end_time="15:00")
            raw["days"][0]["nodes"] = [left, {
                "id": "meal-slot", "poi_id": None, "type": "meal", "city": "广州",
                "title": "编造餐馆名称", "description": "编造菜品", "estimated_cost": 1,
                "start_time": "12:00", "end_time": "13:00",
            }, right]
            return raw

    known = [west, east, near, distant, other, avoided]
    provider = _provider(bundle(known), bind_run=False, planner=MealPlanner(), pois=known)
    plan = provider.generate(context(preferences=[preference(avoid=["避开的餐馆"])]))
    meal = next(node for node in plan.days[0].nodes if node.id == "meal-slot")
    assert (meal.poi_id, meal.title, meal.estimated_cost, meal.cost_status) == (near.id, near.name, 24, "estimated")
    assert "来源：" in meal.description and "编造" not in meal.description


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
