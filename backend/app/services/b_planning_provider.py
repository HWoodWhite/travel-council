"""B: PlanningProvider implementation and A data integration.

Confirmed boundaries (do not widen without team agreement):
- B returns data only. C publishes versions, Trip status and business state.
- Frozen inputs come from PlanningInput; A supplies POI evidence and stable IDs.
- poi_id always comes from A's catalog; costs are per member in CNY.
- Missing non-blocking facts are surfaced in Plan.warnings, never invented.
- Failures raise PlannerError; C's execute_run marks the run failed. B never
  retries, writes business state, or registers itself in main.py.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date
from typing import Any

from ..agents.review_agent import ReviewAgent
from ..repositories import sqlite_repository
from ..repositories.catalog_repository import CatalogRepository
from ..schemas import Plan
from ..schemas.business import DecisionQuestion
from ..schemas.catalog import normalize_city
from ..schemas.planning_data import LegQuery, PlanningDataBundle, PlanningDataRequest, PlaceQuery
from .b_llm_client import DeepSeekClient, PlannerError
from .planning_data_service import PlanningDataService, normalized_name
from .planning_port import PlanningInput

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是旅行行程规划助手。只输出一个 JSON 对象，不要 Markdown 或解释文字。\n"
    "顶层字段：name(str)、score(int 0-100)、estimated_cost_per_member(number，人均 CNY)、"
    "pace(relaxed|balanced|packed)、summary(str)、days(array)。\n"
    "每个 day：day(int，从 1 连续)、city(str)、theme(str)、nodes(array)。\n"
    "每个 node：id(str 全行程唯一)、poi_id(只能用给定地点 ID，或 null)、"
    "type(poi|meal|rest|intercity_transport)、city(str)、title(str)、"
    "start_time(HH:mm)、end_time(HH:mm)、estimated_cost(number，人均 CNY)、description(str)。\n"
    "要求：天数与旅行一致；同日节点时间不重叠且结束晚于开始；"
    "人均总额不小于各节点费用之和；只包含给定城市；"
    "不要编造未提供的门票、营业时间或交通数据；未知字段留 0 或 null 并在 summary 说明。"
)


class DeterministicPlanner:
    """Offline, reproducible planner. Reads preferences; no network and no key."""

    name = "b-deterministic"

    def plan(self, spec: dict) -> dict:
        return self._compose(spec, None, [])

    def repair(self, spec: dict, plan: dict, issues: list[dict]) -> dict:
        adjusted = dict(spec)
        constraints = dict(adjusted.get("constraints") or {})
        codes = {item.get("code") for item in issues}
        if codes & {"schedule_overlap", "invalid_time_range", "insufficient_transfer_time"}:
            constraints["pace"] = "relaxed"
        if codes & {"budget_exceeded", "underestimated_cost"} and constraints.get("budget_per_member"):
            constraints["budget_per_member"] = float(constraints["budget_per_member"]) * 0.9
        adjusted["constraints"] = constraints
        return self._compose(adjusted, plan, issues)

    @staticmethod
    def _clock(minutes: int) -> str:
        return f"{min(23, minutes // 60):02d}:{minutes % 60:02d}"

    def _compose(self, spec: dict, previous: dict | None, issues: list[dict]) -> dict:
        trip = spec.get("trip") or {}
        constraints = spec.get("constraints") or {}
        pois = list(spec.get("pois") or [])
        days_count = max(1, int(trip.get("days") or 1))
        cities = list(trip.get("cities") or [""])
        pace = constraints.get("pace") or "balanced"
        budget = constraints.get("budget_per_member")
        avoid = set(constraints.get("avoid") or [])
        must = list(constraints.get("must_visit") or [])
        usable = [p for p in pois if p.get("name") not in avoid]
        usable.sort(key=lambda p: (0 if any(m in str(p.get("name")) or str(p.get("name")) in m for m in must) else 1,
                                   str(p.get("id"))))
        slots = {"relaxed": 1, "balanced": 2, "packed": 3}.get(pace, 2)
        duration = 90 if pace == "packed" else 120
        gap = 60
        start = 9 * 60 + 30
        index, total = 0, 0.0
        days = []
        for day_no in range(1, days_count + 1):
            city = cities[(day_no - 1) % len(cities)]
            nodes = []
            for slot in range(slots):
                if index >= len(usable):
                    break
                poi = usable[index]
                index += 1
                cost = float(poi.get("ticket_cny") or 0)
                if budget is not None and total + cost > float(budget):
                    continue
                total += cost
                begin = start + slot * (duration + gap)
                node_id = f"n{day_no}-{slot + 1}"
                nodes.append({
                    "id": node_id,
                    "poi_id": poi.get("id"),
                    "type": "poi",
                    "city": city,
                    "title": poi.get("name"),
                    "start_time": self._clock(begin),
                    "end_time": self._clock(begin + duration),
                    "estimated_cost": cost,
                    "description": f"地点来自 A 官方目录 {poi.get('id')}；未核实字段以提示为准。",
                })
            if not nodes:
                begin = start
                nodes.append({
                    "id": f"n{day_no}-1",
                    "poi_id": None,
                    "type": "rest",
                    "city": city,
                    "title": "自由活动",
                    "start_time": self._clock(begin),
                    "end_time": self._clock(begin + duration),
                    "estimated_cost": 0,
                    "description": "在成员预算内未安排收费地点，保留自由活动时间。",
                })
            days.append({
                "day": day_no,
                "city": city,
                "theme": {"relaxed": "轻松慢游", "balanced": "均衡体验", "packed": "紧凑打卡"}.get(pace, "均衡体验"),
                "nodes": nodes,
            })
        label = f"人均预算 {budget} CNY" if budget is not None else "未设定预算上限"
        return {
            "name": f"按成员需求生成的行程 V{spec.get('target_version', 1)}（{pace}）",
            "score": 80,
            "estimated_cost_per_member": round(total, 2),
            "pace": pace if pace in {"relaxed", "balanced", "packed"} else "balanced",
            "summary": f"依据 {len(pois)} 个目录地点与聚合约束生成；{label}；"
                       f"必去 {len(must)} 项、避开 {len(avoid)} 项。",
            "warnings": [],
            "days": days,
        }


class DeepSeekPlanner:
    name = "b-deepseek"

    def __init__(self, client: DeepSeekClient | None = None):
        self.client = client or DeepSeekClient()

    def plan(self, spec: dict) -> dict:
        return self.client.chat_json(SYSTEM_PROMPT, json.dumps(spec, ensure_ascii=False))

    def repair(self, spec: dict, plan: dict, issues: list[dict]) -> dict:
        prompt = SYSTEM_PROMPT + "\n下面是上一版行程和 C 的校验问题，请返回修正后的完整行程 JSON。"
        payload = {"spec": spec, "plan": plan, "validation_issues": issues}
        return self.client.chat_json(prompt, json.dumps(payload, ensure_ascii=False))


class BPlanningProvider:
    """Implements services/planning_port.py PlanningProvider without touching C files."""

    def __init__(self, planner=None, *, bind_run: bool = True, data_service=None,
                 repository=None, catalog=None, review_agent=None):
        self.planner = planner or DeterministicPlanner()
        self.name = self.planner.name
        self.bind_run = bind_run
        self.data_service = data_service
        self.repository = repository or sqlite_repository
        self.catalog = catalog or CatalogRepository(self.repository)
        self.review = review_agent or ReviewAgent()

    def _data(self):
        # A asks for one service instance per planning task.
        return self.data_service or PlanningDataService(self.repository)

    @staticmethod
    def _trip_brief(context: PlanningInput) -> dict:
        trip = context.trip
        return {
            "start_date": trip.start_date,
            "start_time": trip.start_time,
            "end_date": trip.end_date,
            "end_time": trip.end_time,
            "days": trip.days,
            "cities": [city.city for city in trip.cities],
        }

    @staticmethod
    def _constraints(context: PlanningInput) -> dict:
        preferences = list(context.preferences or [])
        budgets = [p.budget for p in preferences if p.budget is not None]
        walks = [p.walking_limit_minutes for p in preferences if p.walking_limit_minutes is not None]
        paces = [p.pace for p in preferences if p.pace]
        return {
            "currency": "CNY",
            "budget_per_member": min(budgets) if budgets else None,
            "pace": max(set(paces), key=paces.count) if paces else "balanced",
            "must_visit": sorted({x for p in preferences for x in p.must_visit}),
            "avoid": sorted({x for p in preferences for x in p.avoid}),
            "walking_limit_minutes": min(walks) if walks else None,
            "text_constraints": [note for p in preferences
                                 for note in (p.dietary_note, p.accessibility_needs, p.note) if note],
        }

    def _build_request(self, context: PlanningInput) -> PlanningDataRequest:
        if not context.trip.cities:
            raise PlannerError("冻结旅行没有城市，无法构造供数请求")
        city = normalize_city(context.trip.cities[0].city)
        must = list(dict.fromkeys(x for p in context.preferences for x in p.must_visit))
        chosen = []
        for term in must[:10]:
            hits = self.catalog.list_pois(city, keyword=term, limit=8)
            exact = [p for p in hits if normalized_name(p.name) == normalized_name(term)]
            if exact or hits:
                chosen.append((exact or hits)[0])
        if len(chosen) < 3:
            for poi in self.catalog.list_pois(city, limit=20):
                if poi.id not in {p.id for p in chosen}:
                    chosen.append(poi)
                if len(chosen) >= 3:
                    break
        if not chosen:
            raise PlannerError("目录中找不到该城市的可用地点")
        places = []
        for index, poi in enumerate(chosen[:10]):
            hits = self.catalog.list_pois(city, keyword=poi.name, limit=8)
            exact = [p for p in hits if p.name == poi.name]
            # Explicit selection is required offline: A only auto-resolves POIs
            # that have coordinates, and the shipped catalog has none.
            places.append(PlaceQuery(
                key=f"p{index}",
                city=city,
                query=poi.name,
                categories=[poi.category],
                selected_poi_id=poi.id if len(exact) == 1 else None,
                required_fields=[],
            ))
        return PlanningDataRequest(
            visit_date=date.fromisoformat(context.trip.start_date),
            places=places,
            allow_online=False,
            max_requests=12,
        )

    def _prepare(self, context: PlanningInput, request: PlanningDataRequest) -> PlanningDataBundle:
        service = self._data()
        try:
            if self.bind_run:
                if not context.run_id:
                    raise PlannerError("规划上下文缺少 run_id，无法绑定任务供数")
                return service.prepare_for_run(context.trip.id, context.run_id, request)
            return service.prepare(request)
        except PlannerError:
            raise
        except ValueError as error:
            raise PlannerError(f"A 供数服务拒绝请求：{error}") from error

    def _with_legs(self, context: PlanningInput, request: PlanningDataRequest,
                   first_bundle: PlanningDataBundle) -> PlanningDataBundle:
        """A_DELIVERY 4.2: resolve places first, then bounded directed legs.

        An explicit revision bump is a separate evidence request; A keys bundles
        by (trip_id, run_id, request_hash), so this never overwrites the first.
        """
        keys = [place.key for place in first_bundle.places if place.selected is not None]
        if len(keys) < 2:
            return first_bundle
        legs = [LegQuery(from_key=left, to_key=right, mode="transit")
                for left, right in zip(keys, keys[1:])][:30]
        payload = request.model_dump(mode="json")
        payload["revision"] = min(100, request.revision + 1)
        payload["legs"] = [leg.model_dump(mode="json") for leg in legs]
        return self._prepare(context, PlanningDataRequest.model_validate(payload))

    @staticmethod
    def _questions(bundle: PlanningDataBundle) -> list[DecisionQuestion]:
        questions = []
        for place in bundle.places:
            if place.status != "ambiguous":
                continue
            candidates = list(place.candidates or [])[:6]
            options = []
            for poi in candidates:
                label = poi.name
                if getattr(poi, "district", None):
                    label = f"{label}（{poi.district}）"
                options.append(label[:120])
            if len(options) >= 2:
                questions.append(DecisionQuestion(
                    question=f"「{place.query}」匹配到多个候选地点，请确认本次安排哪一个？",
                    options=options,
                ))
        return questions[:10]

    @staticmethod
    def _warnings(bundle: PlanningDataBundle) -> list[str]:
        # Blocking items first, then de-duplicate; otherwise repeated per-place
        # notes can push the leg issues out of the capped warning list.
        ordered = sorted(bundle.issues, key=lambda item: not item.blocking)
        result, seen = [], set()
        for issue in ordered:
            label = "供数阻塞项" if issue.blocking else "供数提示"
            text = f"{label}：{issue.message}"
            if text not in seen:
                seen.add(text)
                result.append(text)
        return result[:20]

    def _spec(self, context: PlanningInput, bundle: PlanningDataBundle, pois: list) -> dict:
        entries = []
        for poi in pois:
            entries.append({
                "id": poi.id,
                "name": poi.name,
                "city": poi.city,
                "category": poi.category,
                "ticket_cny": getattr(poi, "ticket_cny", None),
                "suggested_minutes": getattr(poi, "suggested_minutes", None),
            })
        return {
            "trip": self._trip_brief(context),
            "target_version": context.target_version,
            "constraints": self._constraints(context),
            "pois": entries,
            "legs": [
                {
                    "index": leg.index,
                    "status": leg.status,
                    "duration_minutes": getattr(leg.route, "duration_minutes", None) if leg.route else None,
                    "walking_minutes": getattr(leg.route, "walking_minutes", None) if leg.route else None,
                }
                for leg in bundle.legs
            ],
            "unverified_notes": [issue.message for issue in bundle.issues],
            "previous_plan": context.previous_plan.model_dump(mode="json") if context.previous_plan else None,
            "feedback": [{"decision": f.decision, "content": f.content, "node_id": f.node_id}
                         for f in context.feedback],
            "decisions": [{"question": d.question, "interpretation": d.interpretation}
                          for d in context.decisions],
        }

    def _finalize(self, context: PlanningInput, raw: Any, allowed: dict[str, str],
                  extra_warnings: list[str]) -> Plan:
        if not isinstance(raw, dict):
            raise PlannerError("模型输出格式错误，顶层应为对象")
        data = dict(raw)
        data["id"] = f"{context.trip.id}-v{context.target_version}"
        data["trip_id"] = context.trip.id
        data["version"] = context.target_version
        if not isinstance(data.get("days"), list):
            raise PlannerError("模型输出缺少 days 数组")
        try:
            data["score"] = int(data.get("score") or 80)
            data["estimated_cost_per_member"] = float(data.get("estimated_cost_per_member") or 0)
            for day in data["days"]:
                day["day"] = int(day["day"])
                for node in day["nodes"]:
                    node["estimated_cost"] = float(node.get("estimated_cost") or 0)
        except (TypeError, ValueError, KeyError, AttributeError) as error:
            raise PlannerError("模型输出字段类型不符合 Plan 结构") from error
        for day in data["days"]:
            for node in day["nodes"]:
                poi_id = node.get("poi_id")
                if poi_id is None:
                    continue
                if poi_id not in allowed:
                    raise PlannerError("模型返回了非 A 目录的地点 ID")
                # C's Validator matches must_visit against the exact node title
                # or the POI ID. Use the catalog name instead of a paraphrase.
                node["title"] = allowed[poi_id]
        data["warnings"] = list(dict.fromkeys(list(data.get("warnings") or []) + extra_warnings))
        try:
            return Plan.model_validate(data)
        except Exception as error:
            raise PlannerError("模型输出不符合 Plan 结构") from error

    def generate(self, context: PlanningInput):
        request = self._build_request(context)
        bundle = self._prepare(context, request)
        if bundle.status == "needs_clarification" and context.previous_plan is None:
            questions = self._questions(bundle)
            if questions:
                return questions
        if not [place for place in bundle.places if place.selected is not None]:
            raise PlannerError("供数不可用：没有可核实的目录地点")
        bundle = self._with_legs(context, request, bundle)
        pois = [place.selected for place in bundle.places if place.selected is not None]
        if not pois:
            raise PlannerError("供数不可用：二次取证后没有可核实的目录地点")
        spec = self._spec(context, bundle, pois)
        raw = self.planner.plan(spec)
        return self._finalize(context, raw, {poi.id: poi.name for poi in pois}, self._warnings(bundle))

    def repair(self, context: PlanningInput, plan: Plan, issues):
        problem = [item.model_dump() if hasattr(item, "model_dump") else dict(item) for item in issues]
        pois = [{"id": node.poi_id, "name": node.title, "city": node.city,
                 "category": "attraction", "ticket_cny": node.estimated_cost,
                 "suggested_minutes": None}
                for day in plan.days for node in day.nodes if node.poi_id]
        spec = {
            "trip": self._trip_brief(context),
            "target_version": context.target_version,
            "constraints": self._constraints(context),
            "pois": pois,
        }
        raw = self.planner.repair(spec, plan.model_dump(mode="json"), problem)
        return self._finalize(context, raw, {p["id"]: p["name"] for p in pois}, [])

    def interpret(self, question, content: str) -> str:
        text = self.review.interpret_consensus(question, content)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise PlannerError("协商解读结果为空或超过 4000 字符")
        return text.strip()


def build_provider(backend: str | None = None, *, bind_run: bool = True, client=None,
                   data_service=None, repository=None, catalog=None, review_agent=None):
    """B's assembly entry. Nothing imports it from main.py until C agrees."""
    name = (backend or os.getenv("B_PLANNER_BACKEND") or "deterministic").strip().lower()
    if name == "deepseek":
        planner = DeepSeekPlanner(client)
    elif name == "deterministic":
        planner = DeterministicPlanner()
    else:
        raise PlannerError(f"未知的 B_PLANNER_BACKEND：{name}")
    return BPlanningProvider(planner=planner, bind_run=bind_run, data_service=data_service,
                             repository=repository, catalog=catalog, review_agent=review_agent)
