"""B: PlanningProvider implementation and A data integration.

Confirmed boundaries (team decisions 2026-11-16, updated for C's feedback):
- PLANNING_PROVIDER: mock -> C's original provider, b -> B planner, empty -> 503.
  B_PLANNER_BACKEND only applies inside mode b.
- Costs: None means price unknown, 0 means confirmed free. The top-level
  estimated_cost_per_member is recomputed from node costs (never the model's
  invented total). Catalog ticket prices are "verified", meal/transport costs
  are "AI estimated", and missing prices stay unknown and are called out in
  warnings; B never concludes "under budget" when prices are missing.
- Node city is enforced from the catalog by poi_id, so the model cannot relabel
  a Guangzhou place as Foshan.
- Data issues: hard blockers are replaced or failed, ambiguous places return
  DecisionQuestion, missing facts produce a clearly marked draft.
- Ambiguous must-visit places are never auto-picked: without an explicit catalog
  ID in the confirmed decision, B keeps asking instead of taking the first hit.
- B returns data only. C publishes versions, Trip status and business state.
"""
from __future__ import annotations

import json
import copy
import logging
import os
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from math import hypot
from typing import Any

from ..agents.review_agent import ReviewAgent
from ..repositories import sqlite_repository
from ..repositories.catalog_repository import CatalogRepository
from ..schemas import Plan
from ..schemas.business import DecisionQuestion
from ..schemas.catalog import Poi, normalize_city
from ..schemas.plan import without_lodging_summary
from ..schemas.planning_data import DataIssue, PlanningDataBundle, PlanningDataRequest, PlaceQuery
from .b_llm_client import DeepSeekClient, PlannerError
from .planning_data_service import PlanningDataService, SIGHTSEEING_CATEGORIES, normalized_name, is_required_visit_candidate
from .planning_port import PlanningInput
from .decision_constraints import effective_preferences
from .opening_service import opening_for_date
from .itinerary_logistics import add_logistics, minutes
from .itinerary_candidates import expand_candidates, visit_candidate
from .map_usage import MapUsage

logger = logging.getLogger(__name__)

# C/D can filter these on the confirmation page; a draft may be confirmed only
# after showing them and a second acknowledgement (team decision 3-1).
UNVERIFIED_PREFIX = "待核实｜"
# Keep catalog IDs visible in option labels for review. New decisions use
# structured effects plus an explicitly confirmed option index for both B and
# C. Marker parsing remains for the older provider's selection adapter only;
# free text never grants a validator waiver.
OPTION_ID_MARK = "〔目录ID:{}〕"
OPTION_ID_PATTERN = re.compile(r"〔目录ID:([A-Za-z0-9:_-]+)〕")
HARD_BLOCK_CODES = frozenset({"place_closed", "no_reliable_match"})
SERVICE_ERROR_CODES = frozenset({
    "network_error", "permission_denied", "quota_exceeded",
    "project_budget", "request_budget", "time_budget",
})
DRAFT_CODES = frozenset({
    "missing_field", "offline_route_missing", "transport_estimate",
    "entrance_unverified", "entrance_access_unverified",
    "unresolved_endpoint", "unsupported_mode",
    "unverified_required_place", "online_lookup_unavailable",
})
PRICE_CLAIM = re.compile(r"票价|门票|费用|免费|人均|价格|预算|账单|[¥￥]|\d+\s*元|(?:按|记|计)\s*[0０]\s*(?:元|计|入|处理)")


def _without_model_prices(value):
    clauses = re.split(r"(?<=[，。；！？\n,;])", value or "")
    return "".join(clause for clause in clauses if not PRICE_CLAIM.search(clause)).strip(" \n，,；;")


def _meal_reference_note(place):
    source = place.get("reference_cost_source") or {}
    stamp = place.get("reference_cost_observed_at") or "未提供"
    return (f"参考人均约 {place['reference_cost_cny']:.2f} 元；来源：{source.get('note', '参考消费数据')} "
            f"{source.get('url', '')}；查询时间：{stamp}；非确定账单。")

SYSTEM_PROMPT = (
    "你是旅行行程规划助手。只输出一个 JSON 对象，不要 Markdown 或解释文字。\n"
    "顶层字段：name(str)、score(int 0-100)、estimated_cost_per_member(number，人均 CNY)、"
    "pace(relaxed|balanced|packed)、summary(str)、days(array)。\n"
    "每个 day：day(int，从 1 连续)、city(str)、theme(str)、nodes(array)。\n"
    "每个 node：id(str 全行程唯一)、poi_id(只能用给定地点 ID，或 null)、"
    "type(poi|meal|rest|intercity_transport)、city(str)、title(str)、"
    "start_time(HH:mm)、end_time(HH:mm)、estimated_cost(number，人均 CNY)、description(str)。\n"
    "要求：天数与旅行一致；同日节点时间不重叠且结束晚于开始；"
    "人均总额不小于各节点费用之和；只包含给定城市，且节点城市必须与该地点在目录中的城市一致；"
    "不要编造未提供的门票、营业时间或交通数据。未知费用在 JSON 的 estimated_cost 字段填 0 供程序识别；"
    "description、summary、主题与提醒内禁止写‘按0计’或声称免费、给出金额、判断未超预算，费用由系统显示。"
    "按旅行起始日期计算每个 day 的日期，遵守地点 opening_by_date。某日 closed 时改排其他可用日期；"
    "known 时活动必须落在营业窗口内，并在停止入场前开始。unknown 时明确待核实。"
    "opening_source_text 只供说明来源；不得把含假日例外或未能解析的原文自行变成已核实的日期规则。"
    "相邻地点之间预留合理交通时间，交通耗时由服务端查询；不要编造具体分钟数。"
    "同城地点之间的移动用节点之间的时间间隔表示，不要另建‘前往某地’节点；intercity_transport 仅用于跨城交通。"
    "规划范围为各日的游览、用餐、休息和交通。请勿安排住宿或选择酒店。"
    "每个节点的 city 必须与该节点 poi_id 在目录中的城市一致；无 poi_id 的节点城市只能是行程城市之一。"
    "给定地点中 id=null 的条目是用户指定但未核实的地点，必须按原名称和给定城市保留，"
    "poi_id=null，不得伪造地点ID、地址、票价、营业时间或声称该安排可实际执行。"
    "用餐节点（type=meal）应优先使用给定地点中 category=meal 的餐馆（用其 id 与名称），"
    "其 reference_cost_cny 是有来源的参考人均消费、不代表确定账单；ticket_cny 不用于餐饮。"
    "餐馆类别、名称和参考人均不能证明它提供素食、清真或符合过敏限制。"
    "未提供饮食核实证据时，只能列为待确认的餐饮候选，不得声称已满足成员饮食要求或编造具体菜品。"
    "budget_per_member 是本次允许的已计入人均费用上限。请逐项按餐馆 reference_cost_cny 和景点 ticket_cny 加总校验，"
    "为交通待估留余量；不能自行把候选餐馆的参考金额写低来通过预算。优先改用同区域更经济的餐馆。"
    "near_place_ids 是直线邻近的景点。优先选择与当天相邻景点匹配的餐馆，避免单为用餐跨区。"
    "有共同结论时遵循已确认的结论，保留其要求的景点、用餐、休息及结束时间。"
    "根据 daily_visit_capacity 的可用时间和建议站数取舍；regions 区分必去、推荐景点和附近餐馆。"
    "同一天优先在同一游览区域活动；尤其午餐优先使用所在区域的候选。没有当地餐馆时请留餐厅待选，勿跨远距离凑餐。"
    "整趟旅行同一景点只安排一次；没有足够合适的候选时留出自由活动时间。"
    "parent_poi_id 表示所属场所；同一景区及园内展览应作为连续园内游览安排，勿当成跨区独立景点凑站数，也勿安排打车。"
    "没有可用餐馆时 title 用「餐厅待选」或「用餐自由安排」，"
    "poi_id=null 且 estimated_cost=0。"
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
        cities = [normalize_city(city) for city in (trip.get("cities") or [""]) if city]
        stops = trip.get("city_stops") or []
        pace = constraints.get("pace") or "balanced"
        budget = constraints.get("budget_per_member")
        avoid = set(constraints.get("avoid") or [])
        must = list(constraints.get("must_visit") or [])
        usable = [p for p in pois if p.get("name") not in avoid and p.get("id") not in avoid]
        usable.sort(key=lambda p: (0 if any(m == p.get("id") or m in str(p.get("name")) or str(p.get("name")) in m
                                           for m in must) else 1, str(p.get("id"))))
        by_city = {}
        for poi in usable:
            by_city.setdefault(normalize_city(poi.get("city") or ""), []).append(poi)

        def city_for_day(day_number: int) -> str:
            for stop in stops:
                start, end = stop.get("day_start"), stop.get("day_end")
                if isinstance(start, int) and isinstance(end, int) and start <= day_number <= end:
                    return normalize_city(stop.get("city") or "")
            return cities[(day_number - 1) % len(cities)] if cities else ""

        default_slots = {"relaxed": 1, "balanced": 2, "packed": 3}.get(pace, 2)
        duration = 75 if pace == "packed" else 120
        gap = 45 if pace == "packed" else 60
        by_day = {d["day"]: d for d in spec.get("daily_visit_capacity", [])}
        codes = {item.get("code") for item in issues}
        visited = set()
        total, unknown_nodes = 0.0, 0
        days = []
        for day_number in range(1, days_count + 1):
            capacity = by_day.get(day_number, {})
            city = capacity.get("city") or city_for_day(day_number)
            slots = capacity.get("visit_slots", default_slots)
            if codes & {"schedule_overlap", "invalid_time_range", "insufficient_transfer_time"}:
                slots = min(slots, default_slots)
            start = minutes(capacity.get("start")) if capacity else 9 * 60 + 30
            limit = minutes(capacity.get("end")) if capacity else 21 * 60
            start, limit = start or 0, limit if limit is not None else 23 * 60 + 59
            nodes, cursor = [], start
            local = by_city.get(city, [])
            regions = [region for region in spec.get("regions", []) if region["city"] == city]
            if regions:
                city_days = [index for index, day in by_day.items() if day["city"] == city and day["visit_slots"]]
                region_index = sum(index < day_number for index in city_days) % len(regions)
                region = regions[region_index]
                local_ids = set(region["must_visit_ids"] + region["recommended_ids"] + region["meal_ids"])
                later = regions[region_index + 1:len(city_days)]
                reserved = {p for r in later for p in r["must_visit_ids"]}
                local = sorted((p for p in local if p.get("id") not in reserved),
                               key=lambda p: (p.get("id") not in local_ids, p.get("id") not in region["must_visit_ids"]))
            sightseeing = [poi for poi in local if poi.get("category") != "meal"]
            choices = sightseeing or local
            for poi in choices:
                if len(nodes) >= slots:
                    break
                identity = poi.get("id") or (city, poi.get("name"))
                if identity in visited:
                    continue
                assessment = poi.get("opening_by_date", {}).get(capacity.get("date"), {})
                if assessment.get("status") == "closed":
                    continue
                begin = cursor
                length = min(poi.get("suggested_minutes") or duration, duration, limit - begin)
                if length < 45:
                    continue
                if assessment.get("status") == "known" and assessment.get("windows"):
                    begin = next((max(cursor, minutes(a)) for a, b in assessment["windows"]
                                  if max(cursor, minutes(a)) + length <= min(limit, minutes(b))
                                  and (not assessment.get("last_entry") or max(cursor, minutes(a)) <= minutes(assessment["last_entry"]))), None)
                    if begin is None:
                        continue
                ticket = poi.get("reference_cost_cny") if poi.get("category") == "meal" else poi.get("ticket_cny")
                cost = float(ticket) if ticket is not None else 0.0
                if budget is not None and total + cost > float(budget):
                    continue
                total += cost
                unknown_nodes += int(ticket is None)
                visited.add(identity)
                cursor = begin + length + gap
                nodes.append({
                    "id": f"n{day_number}-{len(nodes) + 1}",
                    "poi_id": poi.get("id"),
                    "type": "meal" if poi.get("category") == "meal" else "poi",
                    "city": city,
                    "title": poi.get("name"),
                    "start_time": self._clock(begin),
                    "end_time": self._clock(begin + length),
                    "estimated_cost": cost,
                    "description": ("地点来自 A 目录，未核实字段以提示为准。"
                                    if poi.get("id") else "待核实地点安排：按成员原始要求保留，地点、费用、营业和交通尚未核实。"),
                })
            if not nodes:
                fallback_start = min(start, max(0, limit - 1))
                nodes.append({
                    "id": f"n{day_number}-1",
                    "poi_id": None,
                    "type": "rest",
                    "city": city,
                    "title": "自由活动",
                    "start_time": self._clock(fallback_start),
                    "end_time": self._clock(max(fallback_start + 1, min(limit, fallback_start + duration))),
                    "estimated_cost": 0,
                    "description": "保留可自由安排的时段。",
                })
            days.append({
                "day": day_number,
                "city": city,
                "theme": {"relaxed": "轻松慢游", "balanced": "均衡体验", "packed": "紧凑打卡"}.get(pace, "均衡体验"),
                "nodes": nodes,
            })
        budget_note = f"人均预算 {budget} CNY" if budget is not None else "未设定预算上限"
        cost_note = f"已知费用合计 {round(total, 2)} CNY"
        if unknown_nodes:
            cost_note += f"，另有 {unknown_nodes} 个节点费用待核实，不能据此判断整趟行程未超预算"
        return {
            "name": f"按成员需求生成的行程 V{spec.get('target_version', 1)}（{pace}）",
            "score": 80,
            "estimated_cost_per_member": round(total, 2),
            "pace": pace if pace in {"relaxed", "balanced", "packed"} else "balanced",
            "summary": f"依据 {len(pois)} 个目录地点与聚合约束生成；{budget_note}；{cost_note}；"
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
            "city_stops": [{"city": city.city, "day_start": city.day_start, "day_end": city.day_end}
                           for city in trip.cities],
        }

    @staticmethod
    def _constraints(context: PlanningInput) -> dict:
        preferences = effective_preferences(context.preferences or [], context.decisions,
                                            context.target_version)
        budgets = [p.budget for p in preferences if p.budget is not None]
        walks = [p.walking_limit_minutes for p in preferences if p.walking_limit_minutes is not None]
        paces = [p.pace for p in preferences if p.pace]
        return {
            "currency": "CNY",
            "budget_per_member": min(budgets) if budgets else None,
            "pace": max(dict.fromkeys(paces), key=paces.count) if paces else "balanced",
            "must_visit": sorted({x for p in preferences for x in p.must_visit}),
            "avoid": sorted({x for p in preferences for x in p.avoid}),
            "walking_limit_minutes": min(walks) if walks else None,
            "member_availability": [
                {"available_from": p.available_from, "available_until": p.available_until}
                for p in preferences if p.available_from or p.available_until
            ],
            "dietary_restrictions": sorted({x for p in preferences for x in p.dietary_restrictions}),
            "interests": sorted({x for p in preferences for x in p.interests}),
            "text_constraints": [note for p in preferences
                                 for note in (p.dietary_note, p.accessibility_needs, p.note) if note],
        }

    @staticmethod
    def _decision_text(context: PlanningInput) -> str:
        """Only the organizer's own words count; interpretation/options list
        every candidate and would match all of them."""
        parts = [(getattr(decision, "content", "") or "")
                 for decision in context.decisions or []
                 if getattr(decision, "status", None) == "confirmed"]
        return normalized_name(" ".join(parts))

    @staticmethod
    def _decision_ids(context: PlanningInput) -> list[str]:
        """Catalog IDs from the organizer's confirmed conclusion (option marker)."""
        found = []
        for decision in context.decisions or []:
            if getattr(decision, "status", None) != "confirmed":
                continue
            found.extend(OPTION_ID_PATTERN.findall(getattr(decision, "content", "") or ""))
        return list(dict.fromkeys(found))

    @staticmethod
    def _resolve_candidate(candidates, decision_ids: list[str], decision_text: str):
        """Return the one candidate the organizer explicitly confirmed, else None.

        None means "still ambiguous": the caller keeps the raw term and leaves
        selected_poi_id empty so A returns candidates and B asks again, instead
        of silently taking hits[0].
        """
        for poi_id in decision_ids:
            match = next((p for p in candidates if p.id == poi_id), None)
            if match is not None:
                return match
        if decision_text:
            for poi in candidates:
                if normalized_name(poi.name) in decision_text:
                    return poi
        return None

    @staticmethod
    def _assigned_cities(context: PlanningInput) -> dict[str, str]:
        """Only trusted effects of an explicitly selected, confirmed decision apply."""
        cities = {normalize_city(city.city) for city in context.trip.cities}
        result = {}
        for decision in context.decisions or []:
            selected = getattr(decision, "selected_option_index", None)
            effects = getattr(decision, "option_effects", [])
            if (getattr(decision, "status", None) != "confirmed"
                    or getattr(decision, "kind", None) != "place_selection"
                    or getattr(decision, "target_version", 1) > context.target_version
                    or not isinstance(selected, int) or isinstance(selected, bool)
                    or len(effects) != len(decision.options) or not 0 <= selected < len(effects)):
                continue
            effect = effects[selected]
            assignments = (effect.get("assign_must_visit_city", {}) if isinstance(effect, dict)
                           else getattr(effect, "assign_must_visit_city", {}))
            for term, city in assignments.items():
                if normalize_city(city) in cities:
                    result[term] = normalize_city(city)
        return result

    def _city_questions(self, context: PlanningInput) -> list[DecisionQuestion]:
        cities = list(dict.fromkeys(normalize_city(c.city) for c in context.trip.cities))
        if len(cities) < 2:
            return []
        assigned = self._assigned_cities(context)
        questions = []
        for term in self._constraints(context)["must_visit"]:
            if term in assigned or self.catalog.get_poi(term) is not None:
                continue
            if any(self.catalog.list_pois(city, keyword=term, limit=1) for city in cities):
                continue
            questions.append(DecisionQuestion(
                kind="place_selection", target_version=context.target_version,
                question=f"「{term}」尚未匹配到目录地点，请确认它属于本次哪座城市；确认后将先保留为待核实安排。",
                options=[f"在{city}安排「{term}」（地点及费用待核实）" for city in cities],
                option_effects=[{"assign_must_visit_city": {term: city}} for city in cities],
            ))
        return questions[:10]

    def _build_request(self, context: PlanningInput, excluded: set[str] | None = None) -> PlanningDataRequest:
        context = replace(context, preferences=effective_preferences(
            context.preferences, context.decisions, context.target_version))
        if not context.trip.cities:
            raise PlannerError("冻结旅行没有城市，无法构造供数请求")
        excluded = excluded or set()
        cities = [normalize_city(city.city) for city in context.trip.cities]
        decision_text = self._decision_text(context)
        decision_ids = self._decision_ids(context)
        must = list(dict.fromkeys(x for p in context.preferences for x in p.must_visit))
        assigned = self._assigned_cities(context)
        allow_online = (os.getenv("B_PLANNER_ALLOW_ONLINE", "").strip() == "1"
                        and bool(os.getenv("AMAP_WEB_SERVICE_KEY", "").strip()))
        places: list[PlaceQuery] = []
        used_ids: set[str] = set()

        def add(city: str, query: str, *, categories=None, selected_poi_id=None, nearby_place_keys=None):
            kwargs = {"key": f"p{len(places)}", "city": city, "query": query,
                      "selected_poi_id": selected_poi_id, "required_fields": []}
            if categories is not None:
                kwargs["categories"] = categories
            if nearby_place_keys:
                kwargs["nearby_place_keys"] = nearby_place_keys
            places.append(PlaceQuery(**kwargs))

        # 1) Must-visit places: explicit selection, or leave ambiguous for A.
        for city in cities:
            for term in must[:10]:
                if len(places) >= 10:
                    break
                explicit = self.catalog.get_poi(term)
                hits = ([explicit] if explicit is not None and normalize_city(explicit.city or "") == city
                        else self.catalog.list_pois(city, keyword=term, limit=200))
                candidates = [p for p in hits
                              if p.id not in excluded and p.id not in used_ids and is_required_visit_candidate(p)]
                if not candidates:
                    # Query missing required places too. No directory hit is not
                    # proof of nonexistence and must never erase a user's need.
                    known_in_trip = (explicit is not None and is_required_visit_candidate(explicit) or any(
                        any(is_required_visit_candidate(p) for p in self.catalog.list_pois(other, keyword=term, limit=200))
                        for other in cities))
                    required_city = assigned.get(term) or (cities[0] if len(cities) == 1 else None)
                    if not known_in_trip and required_city == city:
                        add(city, term)
                    continue
                picked = self._resolve_candidate(candidates, decision_ids, decision_text)
                if picked is not None:
                    used_ids.add(picked.id)
                    add(city, picked.name, categories=[picked.category],
                        selected_poi_id=picked.id)
                    continue
                exact = [p for p in candidates if p.name == term or p.id == term]
                if len(exact) == 1:
                    used_ids.add(exact[0].id)
                    add(city, exact[0].name, categories=[exact[0].category],
                        selected_poi_id=exact[0].id)
                else:
                    # Ambiguous: keep the raw term and no selection so A returns
                    # candidates and B asks the organizer to choose explicitly.
                    add(city, term)

        # Restaurant discovery runs before optional sightseeing consumes the budget.
        for city in cities:
            if len(places) < 10:
                add(city, "餐厅", categories=["meal"],
                    nearby_place_keys=[p.key for p in places if p.city == city][:3])

        # A base place anchors each city without a required stop. Additional
        # recommendations are collected separately so they cannot consume
        # the ten slots in the initial, identity-sensitive supply request.
        avoid = self._constraints(context)["avoid"]
        cities_with_visits = {p.city for p in places if p.categories != ["meal"]}
        for city in cities:
            if city in cities_with_visits or len(places) >= 10:
                continue
            candidates = sorted(self.catalog.list_pois(city, limit=100),
                                key=lambda p: getattr(p, "longitude", None) is None)
            seed = next((p for p in candidates if p.id not in excluded and p.id not in used_ids
                         and visit_candidate(p, avoid)), None)
            if seed:
                used_ids.add(seed.id)
                add(city, seed.name, categories=[seed.category], selected_poi_id=seed.id)

        return PlanningDataRequest(
            visit_date=date.fromisoformat(context.trip.start_date),
            places=places[:10],
            # Explicit opt-in; the local launcher clears map credentials and
            # therefore always remains offline. Existing A quotas/cache apply.
            allow_online=allow_online,
            max_requests=12,
        )

    def _supply(self, context: PlanningInput, request: PlanningDataRequest) -> PlanningDataBundle:
        service = self._data()
        if not self.bind_run:
            return service.prepare(request)
        if not context.run_id:
            raise PlannerError("规划上下文缺少 run_id，无法绑定任务供数")
        if request.legs:
            return service.prepare_for_run(context.trip.id, context.run_id, request, current_attempts_only=True)
        return service.prepare_for_run(context.trip.id, context.run_id, request)

    def _prepare(self, context: PlanningInput, request: PlanningDataRequest) -> PlanningDataBundle:
        try:
            bundle = self._supply(context, request)
            errors = [i for i in bundle.issues if i.code in SERVICE_ERROR_CODES or i.code == "missing_key"]
            explicit = {p.key for p in request.places if p.selected_poi_id}
            unmatched = [i for i in bundle.issues if i.code == "no_reliable_match" and i.place_key in explicit]
            if request.allow_online and unmatched:
                # A's match failure is about the map identity. The already
                # selected local place can still be used with unverified travel.
                errors.extend(unmatched)
            if request.allow_online and errors:
                # Keep successful online facts. Consult the local catalog only
                # for queries affected by a provider or request-budget failure.
                keys = {i.place_key for i in errors}
                missing = [p for p in request.places if p.key in keys or None in keys]
                bundle = copy.deepcopy(bundle)
                if missing:
                    missing_keys = {p.key for p in missing}
                    missing = [p.model_copy(update={"nearby_place_keys": [key for key in p.nearby_place_keys if key in missing_keys]})
                               for p in missing]
                    offline = request.model_copy(update={"allow_online": False, "places": missing, "legs": []})
                    fallback = self._supply(context, offline)
                    retained = {p.key: p for p in bundle.places if p.status in {"resolved", "ambiguous"}}
                    replacements = {p.key: p for p in fallback.places if p.key not in retained}
                    retained.update(replacements)
                    original = {p.key: p for p in bundle.places}
                    original.update(retained)
                    bundle.places = [original[p.key] for p in request.places if p.key in original]
                    bundle.issues = [i for i in bundle.issues if i.place_key not in replacements and i not in errors]
                    bundle.issues.extend(i for i in fallback.issues if i.place_key in replacements)
                bundle.issues.append(DataIssue(code="online_lookup_unavailable", blocking=False,
                    message=("部分地点未匹配到可靠的地图记录，已保留选定的目录地点；坐标与交通待核实。"
                             if errors == unmatched else
                             f"部分在线地点查询暂不可用（{errors[0].message}）。已保留可用结果，缺失项待核实。")))
            # A reports missing entities truthfully. B may retain ONLY exact
            # user-specified requirements as explicitly unverified draft nodes.
            pending = self._unverified_entries(context, bundle)
            pending_keys = {p.key for p in bundle.places
                            if any(p.query == x["name"] and p.city == x["city"] for x in pending)}
            if pending_keys:
                bundle = copy.deepcopy(bundle)
                bundle.issues = [DataIssue(code="unverified_required_place", place_key=i.place_key,
                    blocking=False, message="必去地点未匹配可靠目录记录，将按原要求保留为待核实安排")
                    if i.code == "no_reliable_match" and i.place_key in pending_keys else i
                    for i in bundle.issues]
            # Meal lookups are reference candidates: "no match" is a normal
            # outcome (餐厅待选/自由安排), never a hard blocker or a warning.
            meal_keys = {p.key for p in request.places if "meal" in p.categories}
            if meal_keys and any(i.place_key in meal_keys for i in bundle.issues):
                bundle = copy.deepcopy(bundle)
                bundle.issues = [i for i in bundle.issues if i.place_key not in meal_keys]
            return bundle
        except PlannerError:
            raise
        except ValueError as error:
            raise PlannerError(f"A 供数服务拒绝请求：{error}") from error

    def _unverified_entries(self, context: PlanningInput, bundle) -> list[dict]:
        required = set(self._constraints(context)["must_visit"])
        return [{"id": None, "name": p.query, "city": p.city,
                 "category": "attraction", "ticket_cny": None, "suggested_minutes": None}
                for p in bundle.places
                if p.status in {"not_found", "unavailable"} and p.query in required]

    def _check_transfers(self, context: PlanningInput, plan: Plan, request: PlanningDataRequest) -> Plan:
        map_requests_available = None
        if request.allow_online:
            self._refresh_selected_details(context, plan)
            map_requests_available = MapUsage(self.repository).remaining("lbs")
        return add_logistics(context, plan, self.catalog, self._supply, self._constraints(context),
                             request.allow_online, map_requests_available=map_requests_available)

    def _refresh_selected_details(self, context, plan):
        """Only enrich final stops, with a separate bounded acquisition budget.

        Candidate searches are not detail checks. Details persist through A and
        C's normal facts adapter validates known closures/hours before publishing.
        """
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        first = date.fromisoformat(context.trip.start_date)
        selected, seen = [], set()
        for day in plan.days:
            for node in day.nodes:
                if not node.poi_id or node.poi_id in seen or node.type not in {"poi", "meal"}:
                    continue
                seen.add(node.poi_id)
                poi = self.catalog.get_poi(node.poi_id)
                if not isinstance(poi, Poi) or poi.provider != "amap" or not poi.provider_id:
                    continue
                stamp = poi.details_observed_at
                if stamp and 0 <= (now - stamp).total_seconds() <= 86400:
                    continue
                selected.append((node, poi, first + timedelta(days=day.day - 1)))
        # Prefer meals: initial supply already checks required sightseeing stops.
        selected.sort(key=lambda item: item[0].type != "meal")
        for node, _, _ in selected[8:]:
            plan.warnings.append(f"待核实｜查询未完成｜「{node.title}」本轮详情查询达到上限，营业和其他资料仍需确认")
        selected = selected[:8]
        if not selected:
            return
        request = PlanningDataRequest(visit_date=first, revision=3, allow_online=True, max_requests=8,
            places=[PlaceQuery(key=f"detail{i}", city=p.city, query=p.name, selected_poi_id=p.id,
                               categories=[p.category], required_fields=[], visit_date=day, enrich_details=True)
                    for i, (_, p, day) in enumerate(selected)])
        try:
            bundle = self._supply(context, request)
        except (PlannerError, ValueError):
            for node, _, _ in selected:
                plan.warnings.append(f"待核实｜查询未完成｜「{node.title}」详情补查未成功，请重试或另行确认")
            return
        for issue in bundle.issues:
            if issue.code in SERVICE_ERROR_CODES or issue.code == "missing_key":
                title = next((p.query for p in request.places if p.key == issue.place_key), "选中地点")
                plan.warnings.append(f"待核实｜查询未完成｜「{title}」详情查询失败，不能据此判断信息不存在")
        plan.warnings.extend(self._warnings(bundle, {p.id for _, p, _ in selected}))
        by_id = {p.selected.id: p.selected for p in bundle.places if p.selected is not None}
        for day in plan.days:
            for node in day.nodes:
                poi = by_id.get(node.poi_id)
                if poi is None:
                    continue
                assessed = opening_for_date(poi, first + timedelta(days=day.day - 1))
                if assessed.status == "known":
                    clauses = re.split(r"(?<=[，。；\n])", node.description)
                    node.description = "".join(c for c in clauses if not (
                        re.search("营业|开放", c) and re.search("待核实|未核实|未知", c)))
                    hours = "、".join(a + "–" + b for a, b in assessed.windows)
                    note = f"营业参考：{hours}"
                    if assessed.last_entry:
                        note += f"；最晚入场 {assessed.last_entry}"
                    node.description += "\n" + note + "（按本次出行日期解析；供应商资料，非实时保证）。"
                elif assessed.status == "unknown":
                    node.description += "\n营业资料待确认：" + assessed.reason
                if node.type != "meal":
                    continue
                # Refresh reference cost too; a disappeared price stays unknown.
                price = poi.reference_cost_cny
                node.estimated_cost = float(price) if price is not None else 0.0
                node.cost_status = "estimated" if price is not None else "unknown"
                lines = [line for line in node.description.splitlines() if not line.startswith("参考人均约 ")]
                if price is not None:
                    lines.append(_meal_reference_note(self._poi_entry(poi)))
                node.description = "\n".join(lines)
        # Rebuild aggregate price notes after refreshing so old search quotes
        # cannot contradict the final detail response. C recalculates warnings.
        plan.warnings = [w for w in plan.warnings if not (w.startswith("供数提示｜用餐参考人均：")
                                                         or w.startswith(f"{UNVERIFIED_PREFIX}费用待核实"))]
        unknown = sum(n.cost_status == "unknown" for d in plan.days for n in d.nodes)
        if unknown:
            plan.warnings.append(f"{UNVERIFIED_PREFIX}费用待核实，未计入当前合计：{unknown} 项安排。预算结论待核实。")
        meals = [n for d in plan.days for n in d.nodes if n.type == "meal" and n.cost_status == "estimated"]
        if meals:
            plan.warnings.append("供数提示｜用餐参考人均：" + "、".join(f"{n.title} 约 {n.estimated_cost:g} 元/人" for n in meals) + "（参考数据，非确定账单）")

    def _fit_meal_budget(self, context, plan, allowed, transport_reserve=0):
        constraints = self._constraints(context)
        limit = constraints["budget_per_member"]
        if limit is None or plan.estimated_cost_per_member + transport_reserve <= limit:
            return
        required = set(constraints["must_visit"])
        meals = [n for day in plan.days for n in day.nodes if n.type == "meal" and n.poi_id
                 and n.poi_id not in required and n.title not in required]
        changed = False
        for meal in sorted(meals, key=lambda n: -n.estimated_cost):
            if plan.estimated_cost_per_member + transport_reserve <= limit:
                break
            origin = self.catalog.get_poi(meal.poi_id)
            if not origin or getattr(origin, "longitude", None) is None:
                continue
            alternatives = []
            for item in allowed.values():
                price = item.get("reference_cost_cny")
                if (item['category'] != 'meal' or item['city'] != meal.city or price is None
                        or price >= meal.estimated_cost or item['id'] in constraints['avoid'] or item['name'] in constraints['avoid']):
                    continue
                nearby = self.catalog.get_poi(item['id'])
                if nearby and getattr(nearby, "longitude", None) is not None and hypot(
                        (nearby.longitude - origin.longitude) * 100_000, (nearby.latitude - origin.latitude) * 111_000) <= 1800:
                    alternatives.append(item)
            if not alternatives:
                continue
            replacement = min(alternatives, key=lambda item: item["reference_cost_cny"])
            amount = replacement["reference_cost_cny"]
            plan.estimated_cost_per_member = round(plan.estimated_cost_per_member - meal.estimated_cost + amount, 2)
            plan.summary = plan.summary.replace(meal.title, replacement["name"])
            meal.poi_id, meal.title = replacement["id"], replacement["name"]
            meal.description = "为预留交通预算，选用同区域的用餐候选。口味与实际账单待核实。\n" + _meal_reference_note(replacement)
            meal.estimated_cost, meal.cost_status = amount, "estimated"
            changed = True
        if changed:
            plan.warnings = [w for w in plan.warnings if not w.startswith("供数提示｜用餐参考人均：")]

    @staticmethod
    def _questions(bundle: PlanningDataBundle, target_version=1) -> list[DecisionQuestion]:
        questions = []
        for place in bundle.places:
            if place.status != "ambiguous":
                continue
            if place.candidates and any(c.category == "meal" for c in place.candidates):
                continue  # 餐馆是参考候选，不要求发起人精确选择
            options = []
            for poi in list(place.candidates or [])[:6]:
                label = poi.name
                if getattr(poi, "district", None):
                    label = f"{label}（{poi.district}）"
                if getattr(poi, "address", None):
                    label += f" · {poi.address}"
                options.append(f"{label[:100]}{OPTION_ID_MARK.format(poi.id)}")
            if options:
                questions.append(DecisionQuestion(
                    question=(f"「{place.query}」找到以下候选地点，请明确确认本次安排哪一个；候选名称不代表营业和费用已核实。"),
                    options=options,
                    kind="place_selection", target_version=target_version,
                    option_effects=[{"replace_must_visit": {place.query: poi.id}}
                                    for poi in list(place.candidates or [])[:6]],
                ))
        return questions[:10]

    def _hard_conflicts(self, context: PlanningInput) -> list[DecisionQuestion]:
        """Ask for an explicit place-level tradeoff before attempting repair.

        Match exact submitted terms or unambiguous catalog IDs/names/aliases.
        Do not infer semantic equivalence for arbitrary free text, or expose
        which member supplied a requirement in the shareable question.
        """
        cities = {normalize_city(city.city) for city in context.trip.cities}
        cache = {}

        def identity(term):
            term = term.strip()
            if term in cache:
                return cache[term]
            poi = self.catalog.get_poi(term)
            if poi is None:
                matches = {}
                for city in cities:
                    for candidate in self.catalog.list_pois(city, keyword=term, limit=200):
                        names = [candidate.name, *getattr(candidate, "aliases", [])]
                        if any(normalized_name(name) == normalized_name(term) for name in names):
                            matches[candidate.id] = candidate
                if len(matches) == 1:
                    poi = next(iter(matches.values()))
            if poi is not None and normalize_city(poi.city or "") in cities:
                result = ("poi:" + poi.id, poi.name, poi.id)
            else:
                result = ("term:" + normalized_name(term), term, None)
            cache[term] = result
            return result

        must, avoid = {}, {}
        for pref in context.preferences:
            if not pref.submitted:
                continue
            for collection, terms in ((must, pref.must_visit), (avoid, pref.avoid)):
                for term in terms:
                    key, label, poi_id = identity(term)
                    entry = collection.setdefault(key, {"terms": set(), "label": label, "poi_id": poi_id})
                    entry["terms"].add(term.strip())
        questions = []
        for key in sorted(must.keys() & avoid.keys())[:10]:
            required, excluded = must[key], avoid[key]
            must_terms, avoid_terms = sorted(required["terms"]), sorted(excluded["terms"])
            keep = {"waive_avoid": avoid_terms}
            if required["poi_id"]:
                keep["replace_must_visit"] = {term: required["poi_id"] for term in must_terms}
            label = required["label"]
            questions.append(DecisionQuestion(
                kind="hard_conflict", target_version=context.target_version,
                question=f"「{label}」同时被要求必去和避开，请小队讨论后明确选择本次取舍。",
                options=[f"安排「{label}」，本次放宽该地点的避开要求",
                         f"不安排「{label}」，本次放宽该地点的必去要求"],
                option_effects=[keep, {"waive_must_visit": must_terms}],
            ))
        return questions

    @staticmethod
    def _warnings(bundle: PlanningDataBundle, used_poi_ids: set[str] | None = None) -> list[str]:
        # Hard blockers are handled by generate(); only draft/prompt items
        # reach the plan. Verified-missing facts keep the shared prefix so C/D
        # can render them on the confirmation page.
        ordered = sorted(bundle.issues, key=lambda item: not item.blocking)
        result, seen = [], set()
        places = {place.key: place for place in bundle.places}
        for issue in ordered:
            if issue.code in HARD_BLOCK_CODES or issue.code in SERVICE_ERROR_CODES:
                continue
            # Unify cost wording (C feedback): an unknown price is never "0".
            if getattr(issue, "field", None) == "cost_cny":
                message = "该路段费用待核实，未计入当前合计"
            else:
                message = issue.message
            if issue.code == "missing_field" and message == "缺少可靠数据，未填写0或由模型推断":
                label = {"coordinates": "地点坐标", "ticket": "门票价格",
                         "reference_cost": "餐饮参考人均", "walking": "地点内部步行耗时",
                         "indoor_walking": "地点内部步行耗时", "suggested_minutes": "建议游玩时长",
                         "dietary": "饮食供应", "accessibility": "无障碍条件", "reservation": "预约要求"}.get(getattr(issue, "field", None))
                if label:
                    message = f"{label}缺少可靠数据，仍待核实"
            place = places.get(issue.place_key)
            if place is not None:
                # Candidate collection is broader than the final itinerary.
                # Do not show a discarded candidate's missing facts as a trip problem.
                identities = {p.id for p in [place.selected, *place.candidates] if p is not None}
                if used_poi_ids is not None and identities and not identities.intersection(used_poi_ids):
                    continue
                message = f"「{place.query}」{message}"
            prefix = UNVERIFIED_PREFIX if issue.code in DRAFT_CODES else "供数提示｜"
            if issue.code == "missing_field":
                assessment = getattr(place, "opening", None) if place else None
                has_source = bool(place and place.selected and (
                    getattr(place.selected, "opening_hours_text", None) or getattr(place.selected, "opening_hours_today_text", None)))
                category = ("已有资料待确认" if getattr(issue, "field", None) == "opening" and (has_source or (assessment and assessment.exception_review_required))
                            else "信息缺失")
                prefix += category + "｜"
            text = f"{prefix}{message}"
            if text not in seen:
                seen.add(text)
                result.append(text)
        return result

    @staticmethod
    def _poi_entry(poi) -> dict:
        source = getattr(poi, "reference_cost_source", None)
        stamp = getattr(poi, "reference_cost_observed_at", None)
        return {
            "id": poi.id,
            "name": poi.name,
            "city": poi.city,
            "category": poi.category,
            "provider_typecode": getattr(poi, "provider_typecode", None),
            "parent_poi_id": getattr(poi, "parent_poi_id", None),
            "address": getattr(poi, "address", None),
            "opening_source_text": getattr(poi, "opening_hours_text", None),
            "opening_today_source_text": getattr(poi, "opening_hours_today_text", None),
            "details_observed_at": (poi.details_observed_at.isoformat()
                                    if getattr(poi, "details_observed_at", None) else None),
            "ticket_cny": getattr(poi, "ticket_cny", None) if poi.category != "meal" else None,
            "reference_cost_cny": getattr(poi, "reference_cost_cny", None) if poi.category == "meal" else None,
            "reference_cost_observed_at": stamp.isoformat() if stamp else None,
            "reference_cost_source": source.model_dump(mode="json") if hasattr(source, "model_dump") else source,
            "suggested_minutes": getattr(poi, "suggested_minutes", None),
        }

    def _spec(self, context: PlanningInput, bundle: PlanningDataBundle, pois: list, recommendations=None) -> dict:
        entries = [self._poi_entry(poi) for poi in pois] + self._unverified_entries(context, bundle)
        coordinates = [p for p in pois if getattr(p, "coordinate_system", None) == "GCJ-02"
                       and p.longitude is not None and p.latitude is not None]
        meal_seen = {p["id"] for p in entries}
        for place in bundle.places:
            for poi in list(place.candidates or []):
                if poi.category == "meal" and poi.id not in meal_seen:
                    meal_seen.add(poi.id)
                    entry = self._poi_entry(poi)
                    if getattr(poi, "coordinate_system", None) == "GCJ-02" and poi.longitude is not None and poi.latitude is not None:
                        entry["near_place_ids"] = [p.id for p in coordinates if p.city == poi.city
                            and hypot((p.longitude - poi.longitude) * 100_000, (p.latitude - poi.latitude) * 111_000) <= 1800]
                    entries.append(entry)
        start = date.fromisoformat(context.trip.start_date)
        by_id = {p.id: p for place in bundle.places for p in (place.candidates or [])}
        by_id.update({p.id: p for p in pois})
        for entry in entries:
            poi = by_id.get(entry["id"])
            if isinstance(poi, Poi):
                assessments = [opening_for_date(poi, start + timedelta(days=offset))
                               for offset in range(context.trip.days)]
                entry["opening_by_date"] = {item.visit_date.isoformat():
                    {"status": item.status, "windows": item.windows, "last_entry": item.last_entry,
                     "quality": item.quality, "reason": item.reason,
                     "exception_review_required": item.exception_review_required}
                    for item in assessments}
        return {
            "trip": self._trip_brief(context),
            "target_version": context.target_version,
            "constraints": self._constraints(context),
            "pois": entries,
            **(recommendations or {}),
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
            "decisions": [{"question": d.question, "conclusion": d.content, "interpretation": d.interpretation}
                          for d in context.decisions if d.status == "confirmed"],
        }

    def _finalize(self, context: PlanningInput, raw: Any, allowed: dict[str, dict],
                  extra_warnings: list[str], unverified_entries=()) -> Plan:
        if not isinstance(raw, dict):
            raise PlannerError("模型输出格式错误，顶层应为对象")
        data = dict(raw)
        data["id"] = f"{context.trip.id}-v{context.target_version}"
        data["trip_id"] = context.trip.id
        data["version"] = context.target_version
        if isinstance(data.get("summary"), str):
            data["summary"] = without_lodging_summary(_without_model_prices(data["summary"]))
        if not isinstance(data.get("days"), list):
            raise PlannerError("模型输出缺少 days 数组")
        try:
            data["score"] = int(data.get("score") or 80)
            for day in data["days"]:
                day["day"] = int(day["day"])
                day.pop("transfers", None)
                for node in day["nodes"]:
                    if node.get("type") not in {"poi", "meal", "rest", "intercity_transport"}:
                        raise ValueError("不支持的行程节点类型")
                    node["estimated_cost"] = float(node.get("estimated_cost") or 0)
                    node["description"] = _without_model_prices(node.get("description"))
        except (TypeError, ValueError, KeyError, AttributeError) as error:
            raise PlannerError("模型输出字段类型不符合 Plan 结构") from error

        estimated_items: list[tuple[str, float]] = []
        reference_items: list[tuple[str, float]] = []
        unknown_poi = 0
        pending = {(p["name"], p["city"]) for p in unverified_entries}
        pending_warnings = []
        self._remove_repeated_visits(data["days"], allowed, pending)
        for day in data["days"]:
            for node in day["nodes"]:
                if (node.get("title"), node.get("city")) in pending:
                    # A model cannot hide an unresolved required location by
                    # relabelling it as a rest/meal or claiming a verified price.
                    node["poi_id"], node["type"] = None, "poi"
                poi_id = node.get("poi_id")
                cost = float(node.get("estimated_cost") or 0)
                if poi_id is None:
                    if node.get("type") == "poi":
                        if (node.get("title"), node.get("city")) not in pending:
                            raise PlannerError("模型返回了未提供的自定义地点，不能将它冒充用户指定地点")
                        node["estimated_cost"] = 0.0
                        node["cost_status"] = "unknown"
                        node["description"] = "待核实地点安排：按成员原始要求保留，地点、地址、费用、营业时间和交通尚未确认；时间仅为草稿预留。"
                        unknown_poi += 1
                        pending_warnings.append(f"{UNVERIFIED_PREFIX}「{node['title']}」尚无可靠地点记录；当前仅为需求安排草稿，不能视为已核实可游览，费用未知且未计入已知费用合计")
                        continue
                    if node.get("type") == "rest":
                        node["estimated_cost"] = 0.0
                        node["cost_status"] = "not_assessed"
                        continue
                    node["cost_status"] = "estimated" if cost > 0 else "unknown"
                    # meal / intercity_transport etc. have no catalog price
                    # source; their cost is an AI estimate, not a verified fact.
                    if cost > 0:
                        estimated_items.append((node.get("title") or "未命名项目", cost))
                    continue
                if poi_id not in allowed:
                    raise PlannerError("模型返回了非 A 目录的地点 ID")
                # C's Validator matches must_visit against the exact node title
                # or the POI ID. Use the catalog name/city instead of a
                # paraphrase, so the model cannot relabel a place's city.
                meta = allowed[poi_id]
                if node.get("type") == "poi" and (
                        str(meta.get("provider_typecode") or "").startswith("19")
                        or meta.get("category") in {"transport", "hotel"}):
                    raise PlannerError("模型把地址、交通设施或住宿地点当成游览景点，请重新选择景点实体")
                node["title"] = meta["name"]
                node["city"] = meta["city"]
                if meta.get("category") == "meal":
                    node["type"] = "meal"
                    node["description"] = "\n".join(line for line in (node.get("description") or "").splitlines()
                                                       if not line.startswith("参考人均约 "))
                    ref = meta.get("reference_cost_cny")
                    if ref is None:
                        node["estimated_cost"] = 0.0
                        node["cost_status"] = "unknown"
                        unknown_poi += 1
                    else:
                        node["estimated_cost"] = float(ref)
                        node["cost_status"] = "estimated"
                        reference_items.append((node["title"], float(ref)))
                        node["description"] = (node.get("description") or "") + "\n" + _meal_reference_note(meta)
                    continue
                ticket = meta.get("ticket_cny")
                if ticket is None:
                    node["estimated_cost"] = 0.0
                    node["cost_status"] = "unknown"
                    unknown_poi += 1
                else:
                    node["estimated_cost"] = float(ticket)
                    node["cost_status"] = "verified"

        # Catalog POIs have no verified menu/allergen evidence. Do not let the
        # model's prose turn an ordinary restaurant into a verified diet match.
        dietary = list(dict.fromkeys(x for p in context.preferences if p.submitted
                       for x in [*p.dietary_restrictions, p.dietary_note]
                       if x and x != "无特殊要求"))
        if dietary:
            diet_note = "饮食要求（" + "、".join(dietary) + "）尚未核实，请向餐馆确认后再决定是否用餐。"
            has_meals = False
            for day in data["days"]:
                for node in day["nodes"]:
                    if node.get("type") != "meal":
                        continue
                    has_meals = True
                    meta = allowed.get(node.get("poi_id"), {})
                    parts = ["餐饮候选；" + diet_note]
                    if meta.get("address"):
                        parts.append("地址：" + meta["address"])
                    if meta.get("reference_cost_cny") is not None:
                        parts.append(_meal_reference_note(meta))
                    node["description"] = "\n".join(parts)
            if has_meals:
                # Apply the same boundary to the visible summary, not just nodes.
                diet_terms = [*dietary, "素食", "素菜", "清真", "过敏", "不辣", "不吃辣", "饮食"]
                clauses = re.split(r"(?<=[，。；！？\n,;])", data.get("summary") or "")
                summary = "".join(c for c in clauses if not any(term in c for term in diet_terms))
                data["summary"] = summary.rstrip(" \n，,；;") + " 餐馆仅为候选，饮食要求尚未核实。"

        total = round(sum(float(n.get("estimated_cost") or 0)
                          for d in data["days"] for n in d["nodes"]), 2)
        data["estimated_cost_per_member"] = total

        warnings = [w for w in ([w for w in (data.get("warnings") or []) if not PRICE_CLAIM.search(w)] + list(extra_warnings))
                    if not (w.startswith("供数提示｜费用含 AI 估算")
                            or w.startswith(f"{UNVERIFIED_PREFIX}费用待核实")
                            or w.startswith("供数提示｜用餐参考人均："))]
        if estimated_items:
            detail = "、".join(f"{name} {cost:.2f} 元" for name, cost in estimated_items[:5])
            if len(estimated_items) > 5:
                detail += f" 等共 {len(estimated_items)} 项"
            warnings.append(f"供数提示｜费用含 AI 估算：{detail}，非目录核实价格")
        if reference_items:
            detail = "、".join(f"{name} 约 {cost:.0f} 元/人" for name, cost in reference_items[:5])
            warnings.append(f"供数提示｜用餐参考人均：{detail}（参考数据，非确定账单）")
        if unknown_poi:
            warnings.append(
                f"{UNVERIFIED_PREFIX}费用待核实，未计入当前合计：{unknown_poi} 个节点费用未知；"
                f"不能据此判断整趟行程未超预算")
        data["warnings"] = list(dict.fromkeys(pending_warnings + warnings))
        try:
            return Plan.model_validate(data)
        except Exception as error:
            raise PlannerError("模型输出不符合 Plan 结构") from error

    @staticmethod
    def _remove_repeated_visits(days, allowed, pending):
        seen = set()
        for day in days:
            nodes = []
            for node in day["nodes"]:
                identity = node.get("poi_id")
                place = allowed.get(identity)
                text = (node.get("title"), node.get("city"))
                if text in pending or (place and place["category"] in SIGHTSEEING_CATEGORIES) or (
                    place and place["category"] != "meal" and node.get("type") == "poi"
                ):
                    key = text if text in pending else identity
                    if key in seen:
                        continue
                    seen.add(key)
                nodes.append(node)
            if not nodes and day["nodes"]:
                nodes.append({**day["nodes"][0], "poi_id": None, "type": "rest", "title": "自由活动",
                              "estimated_cost": 0, "cost_status": "not_assessed", "inspirations": [],
                              "description": "保留可自由安排的时段。"})
            day["nodes"] = nodes

    def _screen_supply(self, context, request, bundle):
        bundle = copy.deepcopy(bundle)
        required = set(self._constraints(context)["must_visit"])
        selected_queries = {p.key: p for p in request.places}
        required_keys = {p.key for p in request.places if p.query in required or p.selected_poi_id in required}
        start = date.fromisoformat(context.trip.start_date)
        closed = set()
        for place in bundle.places:
            poi = place.selected
            affected = next((i for i in bundle.issues if i.code == "place_closed" and i.place_key == place.key), None)
            if not affected:
                continue
            if (isinstance(poi, Poi) and context.trip.days > 1 and any(
                    opening_for_date(poi, start + timedelta(days=n)).status != "closed"
                    for n in range(context.trip.days))):
                bundle.issues.remove(affected)
            elif place.key in required_keys:
                raise PlannerError(f"数据阻塞：「{place.query}」在本次旅行可安排日期内关闭，请更换日期或地点。")
            else:
                closed.add(place.key)
        optional = {p.key for p in bundle.places if p.key in selected_queries and p.key not in required_keys
                    and selected_queries[p.key].categories != ["meal"] and p.status != "resolved"}
        removed = closed | optional
        bundle.places = [p for p in bundle.places if p.key not in removed]
        bundle.issues = [i for i in bundle.issues if i.place_key not in removed]
        return bundle

    def generate(self, context: PlanningInput):
        context = replace(context, preferences=effective_preferences(
            context.preferences, context.decisions, context.target_version))
        if questions := self._hard_conflicts(context):
            return questions
        if questions := self._city_questions(context):
            return questions
        request = self._build_request(context)
        bundle = self._screen_supply(context, request, self._prepare(context, request))
        if questions := self._questions(bundle, context.target_version):
            return questions
        service = [i for i in bundle.issues if i.code in SERVICE_ERROR_CODES]
        if service:
            raise PlannerError(f"供数服务失败：{service[0].message}")
        hard = [i for i in bundle.issues if i.code in HARD_BLOCK_CODES or i.code == "invalid_selection"]
        if hard:
            raise PlannerError(f"数据阻塞，需替换地点或调整路线：{hard[0].message}")
        bundle, recommendations = expand_candidates(context, request, bundle, self.catalog, self._supply, self._constraints(context))
        pending = self._unverified_entries(context, bundle)
        pois = [place.selected for place in bundle.places if place.selected is not None]
        if not pois and not pending:
            raise PlannerError("供数不可用：没有可核实的目录地点")
        spec = self._spec(context, bundle, pois, recommendations)
        raw = self.planner.plan(spec)
        allowed = {poi.id: self._poi_entry(poi) for poi in pois}
        for place in bundle.places:
            for poi in list(place.candidates or []):
                if poi.category == "meal" and poi.id not in allowed:
                    allowed[poi.id] = self._poi_entry(poi)
        warnings = []  # Supply warnings are scoped to the final chosen places below.
        try:
            plan = self._finalize(context, raw, allowed, warnings, pending)
        except PlannerError as error:
            if not isinstance(self.planner, DeepSeekPlanner) or not isinstance(raw, dict):
                raise
            # A proposed node can be structurally valid JSON but have no
            # trustworthy catalog identity. Give the real model one attempt to
            # correct its output within the same frozen candidate list.
            revised = self.planner.repair(spec, raw, [{"code": "invalid_model_output", "message": str(error)}])
            plan = self._finalize(context, revised, allowed, warnings, pending)
        self._fit_meal_budget(context, plan, allowed)
        plan.warnings = list(dict.fromkeys(plan.warnings + self._warnings(
            bundle, {node.poi_id for day in plan.days for node in day.nodes if node.poi_id})))
        return self._check_transfers(context, plan, request)

    def repair(self, context: PlanningInput, plan: Plan, issues):
        context = replace(context, preferences=effective_preferences(
            context.preferences, context.decisions, context.target_version))
        problem = [item.model_dump() if hasattr(item, "model_dump") else dict(item) for item in issues]
        # Reuse the same supply path as generate so expired/unknown prices stay
        # normalized instead of being re-read from the raw catalog (C feedback #2).
        pois: list[dict] = []
        pending = []
        request = None
        bundle = None
        recommendations = None
        try:
            request = self._build_request(context)
            bundle = self._screen_supply(context, request, self._prepare(context, request))
            bundle, recommendations = expand_candidates(context, request, bundle, self.catalog, self._supply, self._constraints(context))
            pending = self._unverified_entries(context, bundle)
            pois = [self._poi_entry(p)
                    for place in bundle.places if place.selected is not None
                    for p in [place.selected]]
            meal_seen = {p["id"] for p in pois}
            for place in bundle.places:
                for p in list(place.candidates or []):
                    if p.category == "meal" and p.id not in meal_seen:
                        meal_seen.add(p.id)
                        pois.append(self._poi_entry(p))
        except PlannerError:
            pois = []
        if not pois:
            # Fallback: reuse plan nodes. A zero/absent price stays unknown;
            # never re-read the raw catalog price into the planning view.
            pois = [{"id": node.poi_id, "name": node.title, "city": node.city,
                     "category": "meal" if node.type == "meal" else "attraction",
                     "ticket_cny": node.estimated_cost if node.type == "poi" and node.cost_status == "verified" else None,
                     "reference_cost_cny": None,
                     "suggested_minutes": None}
                    for day in plan.days for node in day.nodes if node.poi_id]
        spec = self._spec(context, bundle, [p.selected for p in bundle.places if p.selected is not None], recommendations) if bundle and bundle.places else {
            "trip": self._trip_brief(context),
            "target_version": context.target_version,
            "constraints": self._constraints(context),
            "pois": pois + pending,
            "feedback": [{"decision": f.decision, "content": f.content, "node_id": f.node_id}
                         for f in context.feedback],
            "decisions": [{"question": d.question, "interpretation": d.interpretation}
                          for d in context.decisions],
            "previous_plan": plan.model_dump(mode="json"),
        }
        if not spec["pois"]:
            spec["pois"] = pois + pending
        spec["previous_plan"] = None  # DeepSeek repair receives the current draft separately.
        if any(item.get("code") == "budget_exceeded" for item in problem):
            spec["budget_repair"] = {
                "current_included_cost_per_member": plan.estimated_cost_per_member,
                "transport_reference_per_member": plan.transport_cost_per_member,
                "action": "保留必去地点和用餐需求，按候选真实参考金额更换较贵餐馆，留出已计入交通费用。",
            }
        draft = plan.model_dump(mode="json", exclude={"days": {"__all__": {"transfers": True}}})
        raw = self.planner.repair(spec, draft, problem)
        allowed = {p["id"]: p for p in pois}
        repaired = self._finalize(context, raw, allowed, list(plan.warnings), pending)
        self._fit_meal_budget(context, repaired, allowed, plan.transport_cost_per_member)
        return self._check_transfers(context, repaired, request) if request else repaired

    def interpret(self, question, content: str) -> str:
        effects = getattr(question, "option_effects", [])
        selected = getattr(question, "selected_option_index", None)
        if effects and isinstance(selected, int) and not isinstance(selected, bool) and 0 <= selected < len(effects):
            effect = effects[selected]
            changes = [f'必去“{term}”将按目录地点 ID {poi_id} 核对'
                       for term, poi_id in effect.replace_must_visit.items()]
            changes += [f'本次放宽“{term}”的必去要求' for term in effect.waive_must_visit]
            changes += [f'本次放宽“{term}”的避开要求' for term in effect.waive_avoid]
            changes += [f'“{term}”按成员要求安排在{city}，地点及费用仍待核实'
                        for term, city in effect.assign_must_visit_city.items()]
            matching = "确认后生效的取舍：" + "；".join(changes) + "。"
            analysis = self._try_model_interpretation(question, content)
            lead = analysis or f"发起人提交的群聊结论：{content}"
            text = f"{lead}\n\n{matching}\n其他原始硬约束保持不变。"
            if len(text) > 4000:
                raise PlannerError("协商解读超过 4000 字符，请缩短讨论结论")
            return text
        # Free-text branch: prefer the real model's analysis, fall back to a
        # plain, developer-jargon-free summary if the model is unavailable.
        if analysis := self._try_model_interpretation(question, content):
            return analysis
        text = self.review.interpret_consensus(question, content)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise PlannerError("协商解读结果为空或超过 4000 字符")
        return text.strip()

    def _try_model_interpretation(self, question, content):
        if isinstance(self.planner, DeepSeekPlanner):
            try:
                text = self._interpret_with_model(question, content).strip()
                if 0 < len(text) <= 2500:
                    return text
            except PlannerError:
                pass
        return None

    def _interpret_with_model(self, question, content: str) -> str:
        data = question.model_dump() if hasattr(question, "model_dump") else dict(question or {})
        system = (
            "你是旅行规划协商助手。把发起人提交的群聊结论用简洁、可确认的中文复述，"
            "并说明它对行程安排的影响。用纯文本输出，不要 Markdown。"
            "不添加任何新要求，不修改或放宽成员的预算、必去/避开地点、可参与时间等硬约束，"
            "不泄露成员个人隐私。"
        )
        user = (
            f"待决策事项：{data.get('question', '')}\n"
            f"可选方向：{'、'.join(data.get('options') or [])}\n"
            f"发起人提交的群聊结论：{content}"
        )
        return self.planner.client.chat_text(system, user)


def build_provider(backend: str | None = None, *, bind_run: bool = True, client=None,
                   data_service=None, repository=None, catalog=None, review_agent=None):
    """Build B's planner according to B_PLANNER_BACKEND (only used in mode b)."""
    name = (backend or os.getenv("B_PLANNER_BACKEND") or "deterministic").strip().lower()
    if name == "deepseek":
        planner = DeepSeekPlanner(client)
    elif name == "deterministic":
        planner = DeterministicPlanner()
    else:
        raise PlannerError(f"未知的 B_PLANNER_BACKEND：{name}")
    return BPlanningProvider(planner=planner, bind_run=bind_run, data_service=data_service,
                             repository=repository, catalog=catalog, review_agent=review_agent)


def resolve_provider(mode: str | None = None):
    """Single switch for C's tests and A+B+C integration.

    PLANNING_PROVIDER=mock -> C's original LegacyMockProvider;
    PLANNING_PROVIDER=b   -> B planner (B_PLANNER_BACKEND picks deterministic/deepseek);
    anything else         -> None, so real planning returns 503.
    """
    value = (mode if mode is not None else os.getenv("PLANNING_PROVIDER", "")).strip().lower()
    if value == "mock":
        from .planning_port import LegacyMockProvider
        return LegacyMockProvider()
    if value == "b":
        return build_provider()
    return None
