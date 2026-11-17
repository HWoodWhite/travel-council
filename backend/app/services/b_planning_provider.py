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
from datetime import date
from typing import Any

from ..agents.review_agent import ReviewAgent
from ..repositories import sqlite_repository
from ..repositories.catalog_repository import CatalogRepository
from ..schemas import Plan
from ..schemas.business import DecisionQuestion
from ..schemas.catalog import normalize_city
from ..schemas.planning_data import DataIssue, LegQuery, PlanningDataBundle, PlanningDataRequest, PlaceQuery
from .b_llm_client import DeepSeekClient, PlannerError
from .planning_data_service import PlanningDataService, normalized_name
from .planning_port import PlanningInput
from .decision_constraints import effective_preferences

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
HARD_BLOCK_CODES = frozenset({"place_closed", "no_reliable_match", "no_route"})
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
    "不要编造未提供的门票、营业时间或交通数据；票价未知时 estimated_cost 填 0（服务端会按目录票价与各节点费用之和重算总额，并标注未知与估算费用）。"
    "每个节点的 city 必须与该节点 poi_id 在目录中的城市一致；无 poi_id 的节点城市只能是行程城市之一。"
    "给定地点中 id=null 的条目是用户指定但未核实的地点，必须按原名称和给定城市保留，"
    "poi_id=null，不得伪造地点ID、地址、票价、营业时间或声称该安排可实际执行。"
    "用餐节点（type=meal）应优先使用给定地点中 category=meal 的餐馆（用其 id 与名称），"
    "其 reference_cost_cny 是有来源的参考人均消费、不代表确定账单；ticket_cny 不用于餐饮。"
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

        slots = {"relaxed": 1, "balanced": 2, "packed": 3}.get(pace, 2)
        duration = 90 if pace == "packed" else 120
        gap, start = 60, 9 * 60 + 30
        cursor = {city: 0 for city in by_city}
        total, unknown_nodes = 0.0, 0
        days = []
        for day_number in range(1, days_count + 1):
            city = city_for_day(day_number)
            local = by_city.get(city, [])
            nodes = []
            for slot in range(min(slots, len(local))):
                poi = local[cursor[city] % len(local)]
                cursor[city] += 1
                ticket = poi.get("reference_cost_cny") if poi.get("category") == "meal" else poi.get("ticket_cny")
                cost = float(ticket) if ticket is not None else 0.0
                if ticket is None:
                    unknown_nodes += 1
                if budget is not None and total + cost > float(budget):
                    continue
                total += cost
                begin = start + slot * (duration + gap)
                nodes.append({
                    "id": f"n{day_number}-{slot + 1}",
                    "poi_id": poi.get("id"),
                    "type": "meal" if poi.get("category") == "meal" else "poi",
                    "city": city,
                    "title": poi.get("name"),
                    "start_time": self._clock(begin),
                    "end_time": self._clock(begin + duration),
                    "estimated_cost": cost,
                    "description": (f"地点来自 A 目录 {poi.get('id')}；未核实字段以提示为准。"
                                    if poi.get('id') else "待核实地点安排：按成员原始要求保留，地点、费用、营业和交通尚未核实；时间仅为草稿预留。"),
                })
            if not nodes:
                nodes.append({
                    "id": f"n{day_number}-1",
                    "poi_id": None,
                    "type": "rest",
                    "city": city,
                    "title": "自由活动",
                    "start_time": self._clock(start),
                    "end_time": self._clock(start + duration),
                    "estimated_cost": 0,
                    "description": "该城市暂无可用目录地点或预算不足，保留自由活动时间。",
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
            "pace": max(set(paces), key=paces.count) if paces else "balanced",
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

        def add(city: str, query: str, *, categories=None, selected_poi_id=None):
            kwargs = {"key": f"p{len(places)}", "city": city, "query": query,
                      "selected_poi_id": selected_poi_id, "required_fields": []}
            if categories is not None:
                kwargs["categories"] = categories
            places.append(PlaceQuery(**kwargs))

        def selected_for(poi):
            # Online: a place without coordinates is re-resolved by A so it can
            # be matched to Amap and enriched; offline keeps the stable ID.
            if allow_online and getattr(poi, "longitude", None) is None:
                return None
            return poi.id

        # 1) Must-visit places: explicit selection, or leave ambiguous for A.
        for city in cities:
            for term in must[:10]:
                if len(places) >= 10:
                    break
                explicit = self.catalog.get_poi(term)
                hits = ([explicit] if explicit is not None and normalize_city(explicit.city or "") == city
                        else self.catalog.list_pois(city, keyword=term, limit=8))
                candidates = [p for p in hits
                              if p.id not in excluded and p.id not in used_ids]
                if not candidates:
                    # Query missing required places too. No directory hit is not
                    # proof of nonexistence and must never erase a user's need.
                    known_in_trip = (explicit is not None or any(
                        self.catalog.list_pois(other, keyword=term, limit=1) for other in cities))
                    required_city = assigned.get(term) or (cities[0] if len(cities) == 1 else None)
                    if not known_in_trip and required_city == city:
                        add(city, term)
                    continue
                picked = self._resolve_candidate(candidates, decision_ids, decision_text)
                if picked is not None:
                    used_ids.add(picked.id)
                    add(city, picked.name, categories=[picked.category],
                        selected_poi_id=selected_for(picked))
                    continue
                exact = [p for p in candidates if p.name == term or p.id == term]
                if len(exact) == 1:
                    used_ids.add(exact[0].id)
                    add(city, exact[0].name, categories=[exact[0].category],
                        selected_poi_id=selected_for(exact[0]))
                else:
                    # Ambiguous: keep the raw term and no selection so A returns
                    # candidates and B asks the organizer to choose explicitly.
                    add(city, term)

        # 2) Give every city at least `quota` places so a later city is not
        #    crowded out by the first one (C feedback #1). Leave slots for the
        #    per-city meal lookup added below.
        meal_slots = len(cities)
        quota = max(1, (10 - meal_slots) // len(cities))
        counts = {city: 0 for city in cities}
        for place in places:
            counts[place.city] = counts.get(place.city, 0) + 1
        for city in cities:
            for poi in self.catalog.list_pois(city, limit=20):
                if len(places) >= 10:
                    break
                if counts[city] >= quota:
                    break
                if poi.id in excluded or poi.id in used_ids or poi.category == "meal":
                    continue
                used_ids.add(poi.id)
                add(city, poi.name, categories=[poi.category], selected_poi_id=poi.id)
                counts[city] += 1

        # 3) One meal lookup per city so lunch/dinner can cite concrete places
        #    (C feedback). Offline/no result becomes "餐厅待选/自由安排".
        for city in cities:
            if len(places) >= 10:
                break
            add(city, "餐厅", categories=["meal"])

        if not places:
            raise PlannerError("目录中找不到这些城市的可用地点")
        return PlanningDataRequest(
            visit_date=date.fromisoformat(context.trip.start_date),
            places=places[:10],
            # Explicit opt-in; the local launcher clears map credentials and
            # therefore always remains offline. Existing A quotas/cache apply.
            allow_online=allow_online,
            max_requests=12,
        )

    def _prepare(self, context: PlanningInput, request: PlanningDataRequest) -> PlanningDataBundle:
        service = self._data()
        try:
            if self.bind_run:
                if not context.run_id:
                    raise PlannerError("规划上下文缺少 run_id，无法绑定任务供数")
                bundle = service.prepare_for_run(context.trip.id, context.run_id, request)
            else:
                bundle = service.prepare(request)
            if request.allow_online and any(i.code in SERVICE_ERROR_CODES for i in bundle.issues):
                offline = request.model_copy(update={"allow_online": False})
                bundle = (service.prepare_for_run(context.trip.id, context.run_id, offline)
                          if self.bind_run else service.prepare(offline))
                bundle = copy.deepcopy(bundle)
                bundle.issues.append(DataIssue(code="online_lookup_unavailable", blocking=False,
                    message="在线地点查询暂不可用；已改用本地资料和待核实安排，未将缺失数据视为已验证"))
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

    def _with_legs(self, context: PlanningInput, request: PlanningDataRequest,
                   first_bundle: PlanningDataBundle) -> PlanningDataBundle:
        """A_DELIVERY 4.2: resolve places first, then bounded directed legs."""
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
    def _warnings(bundle: PlanningDataBundle) -> list[str]:
        # Hard blockers are handled by generate(); only draft/prompt items
        # reach the plan. Verified-missing facts keep the shared prefix so C/D
        # can render them on the confirmation page.
        ordered = sorted(bundle.issues, key=lambda item: not item.blocking)
        result, seen = [], set()
        for issue in ordered:
            if issue.code in HARD_BLOCK_CODES or issue.code in SERVICE_ERROR_CODES:
                continue
            # Unify cost wording (C feedback): an unknown price is never "0".
            if getattr(issue, "field", None) == "cost_cny":
                message = "该路段费用待核实，未计入当前合计"
            else:
                message = issue.message
            prefix = UNVERIFIED_PREFIX if issue.code in DRAFT_CODES else "供数提示｜"
            text = f"{prefix}{message}"
            if text not in seen:
                seen.add(text)
                result.append(text)
        return result[:20]

    @staticmethod
    def _poi_entry(poi) -> dict:
        source = getattr(poi, "reference_cost_source", None)
        stamp = getattr(poi, "reference_cost_observed_at", None)
        return {
            "id": poi.id,
            "name": poi.name,
            "city": poi.city,
            "category": poi.category,
            "address": getattr(poi, "address", None),
            "ticket_cny": getattr(poi, "ticket_cny", None) if poi.category != "meal" else None,
            "reference_cost_cny": getattr(poi, "reference_cost_cny", None) if poi.category == "meal" else None,
            "reference_cost_observed_at": stamp.isoformat() if stamp else None,
            "reference_cost_source": source.model_dump(mode="json") if hasattr(source, "model_dump") else source,
            "suggested_minutes": getattr(poi, "suggested_minutes", None),
        }

    def _spec(self, context: PlanningInput, bundle: PlanningDataBundle, pois: list) -> dict:
        entries = [self._poi_entry(poi) for poi in pois] + self._unverified_entries(context, bundle)
        meal_seen = {p["id"] for p in entries}
        for place in bundle.places:
            for poi in list(place.candidates or []):
                if poi.category == "meal" and poi.id not in meal_seen:
                    meal_seen.add(poi.id)
                    entries.append(self._poi_entry(poi))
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

    def _finalize(self, context: PlanningInput, raw: Any, allowed: dict[str, dict],
                  extra_warnings: list[str], unverified_entries=()) -> Plan:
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
            for day in data["days"]:
                day["day"] = int(day["day"])
                for node in day["nodes"]:
                    node["estimated_cost"] = float(node.get("estimated_cost") or 0)
        except (TypeError, ValueError, KeyError, AttributeError) as error:
            raise PlannerError("模型输出字段类型不符合 Plan 结构") from error

        verified_total = 0.0
        estimated_items: list[tuple[str, float]] = []
        reference_items: list[tuple[str, float]] = []
        unknown_poi = 0
        pending = {(p["name"], p["city"]) for p in unverified_entries}
        pending_warnings = []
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
                    node["cost_status"] = ("estimated" if cost > 0 else
                                           "not_assessed" if node.get("type") == "rest" else "unknown")
                    # meal / intercity_transport etc. have no catalog price
                    # source; their cost is an AI estimate, not a verified fact.
                    if cost > 0 and node.get("type") != "rest":
                        estimated_items.append((node.get("title") or "未命名项目", cost))
                    continue
                if poi_id not in allowed:
                    raise PlannerError("模型返回了非 A 目录的地点 ID")
                # C's Validator matches must_visit against the exact node title
                # or the POI ID. Use the catalog name/city instead of a
                # paraphrase, so the model cannot relabel a place's city.
                meta = allowed[poi_id]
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
                        source = meta.get("reference_cost_source") or {}
                        stamp = meta.get("reference_cost_observed_at") or "未提供"
                        note = f"参考人均约 {float(ref):.2f} 元/人；来源：{source.get('note', '参考消费数据')} {source.get('url', '')}；查询时间：{stamp}；非确定账单。"
                        node["description"] = (node.get("description") or "") + "\n" + note
                    continue
                ticket = meta.get("ticket_cny")
                if ticket is None:
                    node["estimated_cost"] = 0.0
                    node["cost_status"] = "unknown"
                    unknown_poi += 1
                else:
                    node["estimated_cost"] = float(ticket)
                    node["cost_status"] = "verified"
                    verified_total += float(ticket)

        total = round(sum(float(n.get("estimated_cost") or 0)
                          for d in data["days"] for n in d["nodes"]), 2)
        data["estimated_cost_per_member"] = total

        warnings = [w for w in (list(data.get("warnings") or []) + list(extra_warnings))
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
    def _blocked_ids(bundle: PlanningDataBundle, codes: frozenset) -> set[str]:
        blocked_keys = {issue.place_key for issue in bundle.issues
                        if issue.code in codes and issue.place_key}
        return {place.selected.id for place in bundle.places
                if place.selected is not None and place.key in blocked_keys}

    @staticmethod
    def _raise_on_service_or_hard(bundle: PlanningDataBundle, *, allow_replace: bool = False):
        service = [i for i in bundle.issues if i.code in SERVICE_ERROR_CODES]
        if service:
            raise PlannerError(f"供数服务失败：{service[0].message}")
        hard = [i for i in bundle.issues if i.code in HARD_BLOCK_CODES]
        if hard:
            raise PlannerError(f"数据阻塞，需替换地点或调整路线：{hard[0].message}")

    def generate(self, context: PlanningInput):
        context = replace(context, preferences=effective_preferences(
            context.preferences, context.decisions, context.target_version))
        if questions := self._hard_conflicts(context):
            return questions
        if questions := self._city_questions(context):
            return questions
        excluded: set[str] = set()
        request, bundle = None, None
        for attempt in range(2):
            request = self._build_request(context, excluded)
            bundle = self._prepare(context, request)
            if bundle.status == "needs_clarification":
                questions = self._questions(bundle, context.target_version)
                if questions:
                    return questions
            service = [i for i in bundle.issues if i.code in SERVICE_ERROR_CODES]
            if service:
                raise PlannerError(f"供数服务失败：{service[0].message}")
            hard = [i for i in bundle.issues if i.code in HARD_BLOCK_CODES]
            if hard:
                blocked = self._blocked_ids(bundle, HARD_BLOCK_CODES)
                if attempt == 0 and blocked:
                    excluded |= blocked
                    continue
                raise PlannerError(f"数据阻塞，需替换地点或调整路线：{hard[0].message}")
            break
        pending = self._unverified_entries(context, bundle)
        if not [place for place in bundle.places if place.selected is not None] and not pending:
            raise PlannerError("供数不可用：没有可核实的目录地点")
        bundle = self._with_legs(context, request, bundle)
        self._raise_on_service_or_hard(bundle)
        pois = [place.selected for place in bundle.places if place.selected is not None]
        if not pois and not pending:
            raise PlannerError("供数不可用：二次取证后没有可核实的目录地点")
        spec = self._spec(context, bundle, pois)
        raw = self.planner.plan(spec)
        allowed = {poi.id: self._poi_entry(poi) for poi in pois}
        for place in bundle.places:
            for poi in list(place.candidates or []):
                if poi.category == "meal" and poi.id not in allowed:
                    allowed[poi.id] = self._poi_entry(poi)
        return self._finalize(context, raw, allowed, self._warnings(bundle), pending)

    def repair(self, context: PlanningInput, plan: Plan, issues):
        context = replace(context, preferences=effective_preferences(
            context.preferences, context.decisions, context.target_version))
        problem = [item.model_dump() if hasattr(item, "model_dump") else dict(item) for item in issues]
        # Reuse the same supply path as generate so expired/unknown prices stay
        # normalized instead of being re-read from the raw catalog (C feedback #2).
        pois: list[dict] = []
        pending = []
        try:
            request = self._build_request(context)
            bundle = self._prepare(context, request)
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
        spec = {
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
        raw = self.planner.repair(spec, plan.model_dump(mode="json"), problem)
        allowed = {p["id"]: p for p in pois}
        return self._finalize(context, raw, allowed, list(plan.warnings), pending)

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
            text = ("【协商结论解读（待发起人确认）】\n"
                    f"待决策事项：{question.question}\n"
                    f"发起人提交的群聊结论：{content}\n"
                    f"本次明确选择：{question.options[selected]}\n"
                    "确认后生效的取舍：" + "；".join(changes) + "。\n"
                    "以上取舍仅在确认这版解读后用于规划和校验；原始需求记录不变，"
                    "其余预算、可参与时间、步行及其他地点要求保持不变。")
            if len(text) > 4000:
                raise PlannerError("协商解读超过 4000 字符，请缩短讨论结论")
            return text
        # Free-text branch: prefer the real model's analysis, fall back to a
        # plain, developer-jargon-free summary if the model is unavailable.
        if isinstance(self.planner, DeepSeekPlanner):
            try:
                text = self._interpret_with_model(question, content)
                if len(text) > 4000:
                    raise PlannerError("协商解读超过 4000 字符，请缩短讨论结论")
                return text
            except PlannerError:
                pass
        text = self.review.interpret_consensus(question, content)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise PlannerError("协商解读结果为空或超过 4000 字符")
        return text.strip()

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
