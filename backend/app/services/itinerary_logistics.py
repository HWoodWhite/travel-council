"""Attach sourced transport estimates to a planned itinerary."""
from datetime import date, datetime, timedelta
from math import ceil
import re
from time import monotonic

from ..schemas.plan import PlanTransfer, TransferOption
from ..schemas.planning_data import LegQuery, PlaceQuery, PlanningDataRequest
from .opening_service import opening_for_date


MODES = ("walking", "transit", "driving")
MODE_LABELS = {"walking": "步行", "transit": "公交地铁", "driving": "驾车"}
ROUTE_NOTICE = "待核实｜行程交通："
ROUTE_REQUEST_LIMIT = 36
ROUTE_PAIR_LIMIT = 12
DAILY_END = re.compile(r"(?:每天|每日|两天|各天)(?:所有安排)?[^。；，]{0,10}?(?:最晚|不晚于|不得晚于)\s*([0-2]\d[:：][0-5]\d)")


def minutes(text):
    if text and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
        hour, minute = map(int, text.split(":"))
        return hour * 60 + minute
    return None


def clock(value):
    return f"{value // 60:02d}:{value % 60:02d}"


def has_coordinates(poi):
    return (poi is not None and getattr(poi, "coordinate_system", None) == "GCJ-02"
            and poi.longitude is not None and poi.latitude is not None)


def lookup_place(catalog, node):
    return catalog.get_poi(node.poi_id) if node.poi_id else None


def endpoint(key, poi, day):
    return PlaceQuery(key=key, city=poi.city, query=poi.name, selected_poi_id=poi.id,
                      categories=[poi.category], required_fields=[], visit_date=day, enrich_details=False)


def _latest_activity_end(context, service_day):
    trip = context.trip
    limits = [23 * 60 + 59]
    if service_day.isoformat() == (trip.end_date or trip.start_date):
        limits.append(minutes(trip.end_time or "23:59"))
    for preference in context.preferences:
        if preference.available_until:
            try:
                end = datetime.fromisoformat(preference.available_until)
            except ValueError:
                continue  # The business Validator reports malformed input.
            if end.date() == service_day:
                limits.append(end.hour * 60 + end.minute)
            elif end.date() < service_day:
                limits.append(0)
    return min(limit for limit in limits if limit is not None)


def _shift_suffix(context, catalog, day, index, delta, service_day):
    if delta <= 0:
        return []
    latest = _latest_activity_end(context, service_day)
    confirmed_ends = [minutes(match[1].replace("：", ":")) for d in context.decisions
                      if d.status == "confirmed" and d.kind == "revision"
                      for match in DAILY_END.finditer(d.content or "")]
    daily_limit = min((x for x in confirmed_ends if x is not None), default=latest)
    changes = []
    for node in day.nodes[index:]:
        start, end = minutes(node.start_time), minutes(node.end_time)
        limit = min(latest, daily_limit)
        if start is None or end is None or end <= start or end + delta > limit:
            return None
        start, end = start + delta, end + delta
        poi = lookup_place(catalog, node)
        if node.type in {"poi", "meal"} and poi is not None:
            opening = opening_for_date(poi, service_day)
            if opening.status == "closed" or (opening.windows is not None and not any(
                    clock(start) >= a and clock(end) <= b for a, b in opening.windows)):
                return None
            if opening.last_entry is not None and clock(start) > opening.last_entry:
                return None
        changes.append((node, clock(start), clock(end)))
    return changes


def _options(context, supply, endpoints, service_day, leave, limit, online):
    start, stop = endpoints
    data = supply(context, PlanningDataRequest(visit_date=service_day, revision=2, allow_online=online, max_requests=limit,
        places=[endpoint("start", start, service_day), endpoint("stop", stop, service_day)],
        legs=[LegQuery(from_key="start", to_key="stop", mode=mode, service_date=service_day,
                       departure_time=clock(leave) if mode == "transit" else None) for mode in MODES]))
    legs = {l.index: l for l in data.legs}
    options = []
    for index, mode in enumerate(MODES):
        leg = legs.get(index)
        route = leg.route if leg and leg.status == "available" else None
        if not route:
            reason = next((i.message for i in data.issues if i.leg_index == index), "本轮未获得路线")
            options.append(TransferOption(mode=mode, note=reason))
            continue
        note = None
        cost = route.cost_cny
        vehicle = route.taxi_cost_per_vehicle_cny
        if mode == "driving":
            members = len(context.trip.members) or 1
            cost = ceil(members / 4) * vehicle / members if vehicle is not None else None
            note = "打车参考，每车最多 4 人并按小队人数均摊；实际车费和用车条件待核实"
        options.append(TransferOption(mode=mode, duration_minutes=route.duration_minutes,
            walking_minutes=route.walking_minutes, reference_cost_per_member_cny=round(cost, 2) if cost is not None else None,
            taxi_cost_per_vehicle_cny=vehicle, note=note))
    return options, data.external_requests


def _rank(option, gap, remaining_cost, remaining_walk):
    duration = option.duration_minutes
    walk = option.walking_minutes
    cost = option.reference_cost_per_member_cny
    return (
        remaining_walk is not None and walk is not None and walk > remaining_walk,
        remaining_cost is not None and cost is not None and cost > remaining_cost,
        max(0, duration - gap),
        0 if option.mode == "walking" and duration <= 20 else 1 if option.mode == "transit" else 2 if option.mode == "driving" else 3,
        duration,
    )


def _plan_transfers(context, plan, catalog, supply, constraints):
    first = date.fromisoformat(context.trip.start_date)
    remaining_cost = constraints["budget_per_member"]
    if remaining_cost is not None:
        remaining_cost -= sum(node.estimated_cost for day in plan.days for node in day.nodes)
    remaining_requests, remaining_pairs = ROUTE_REQUEST_LIMIT, ROUTE_PAIR_LIMIT
    external_deadline = min(monotonic() + 65, getattr(context, "evidence_deadline", None) or float("inf"))
    for day in plan.days:
        if not 1 <= day.day <= context.trip.days:
            continue
        service_day = first + timedelta(days=day.day - 1)
        previous = None
        rest_until = None
        walking_limit = constraints["walking_limit_minutes"]
        remaining_walk = walking_limit
        for index, node in enumerate(day.nodes):
            if node.type == "rest":
                rest_until = minutes(node.end_time)
                continue
            left, previous = previous, node
            rest_end, rest_until = rest_until, None
            if not left or (left.poi_id and left.poi_id == node.poi_id):
                continue
            label = f"第{day.day}天「{left.title} → {node.title}」"
            arrival = minutes(node.start_time)
            departure = rest_end if rest_end is not None else minutes(left.end_time)
            if departure is None or arrival is None or departure > arrival:
                continue  # The business Validator catches malformed clocks and overlap.
            endpoints = (lookup_place(catalog, left), lookup_place(catalog, node))
            if not all(has_coordinates(p) for p in endpoints) or not remaining_pairs:
                reason = ("缺少路线端点坐标" if not all(has_coordinates(p) for p in endpoints) else "本次比较达到查询上限")
                plan.warnings.append(f"{ROUTE_NOTICE}{label}{reason}，交通耗时及费用待核实。")
                day.transfers.append(PlanTransfer(from_node_id=left.id, to_node_id=node.id, from_title=left.title,
                    to_title=node.title, departure_time=clock(departure), requires_review=True,
                    options=[TransferOption(mode=mode, note=reason) for mode in MODES]))
                continue
            online = remaining_requests > 0 and monotonic() < external_deadline
            options, used = _options(context, supply, endpoints, service_day, departure, max(1, min(3, remaining_requests)), online)
            remaining_requests -= used
            remaining_pairs -= 1
            summary = PlanTransfer(from_node_id=left.id, to_node_id=node.id, from_title=left.title,
                to_title=node.title, departure_time=clock(departure), options=options)
            day.transfers.append(summary)
            gap = arrival - departure
            available = sorted((o for o in options if o.duration_minutes is not None),
                               key=lambda o: _rank(o, gap, remaining_cost, remaining_walk))
            for option in available:
                if remaining_walk is not None and option.walking_minutes is not None and option.walking_minutes > remaining_walk:
                    continue
                delta = max(0, option.duration_minutes - gap)
                changes = _shift_suffix(context, catalog, day, index, delta, service_day)
                if changes is None:
                    continue
                for stop, start, end in changes:
                    stop.start_time, stop.end_time = start, end
                summary.selected_mode = option.mode
                summary.adjusted_minutes = delta
                if remaining_cost is not None and option.reference_cost_per_member_cny is not None:
                    remaining_cost -= option.reference_cost_per_member_cny
                if remaining_walk is not None and option.walking_minutes is not None:
                    remaining_walk -= option.walking_minutes
                summary.requires_review = option.reference_cost_per_member_cny is None
                if summary.requires_review:
                    plan.warnings.append(f"{ROUTE_NOTICE}{label}{MODE_LABELS[option.mode]}费用待核实，未计入当前合计。")
                break
            if not summary.selected_mode:
                summary.requires_review = True
                reason = "未获得可用路线" if not available else "在营业时间、步行上限或结束时间内无法自动排入现有方案"
                reasons = list(dict.fromkeys(o.note for o in options if o.duration_minutes is None and o.note))
                details = ("（" + "；".join(reasons) + "）") if not available and reasons else ""
                plan.warnings.append(f"{ROUTE_NOTICE}{label}{reason}{details}，交通待核实。")
    plan.estimated_cost_per_member = round(sum(n.estimated_cost for d in plan.days for n in d.nodes)
                                          + plan.transport_cost_per_member, 2)


def add_logistics(context, plan, catalog, supply, constraints, online):
    plan.warnings = [w for w in plan.warnings if not w.startswith(ROUTE_NOTICE)]
    for day in plan.days:
        day.transfers = []
    if online:
        _plan_transfers(context, plan, catalog, supply, constraints)
    return plan


def preserve_manual_logistics(current, updated):
    """Clients edit nodes. Keep route evidence only for the unchanged schedule."""
    def signature(day):
        return [(n.id, n.type, n.poi_id, n.start_time, n.end_time, n.city, n.title) for n in day.nodes]

    previous_days = {day.day: day for day in current.days}
    route_change = False
    for day in updated.days:
        old = previous_days.get(day.day)
        unchanged = old is not None and signature(old) == signature(day)
        day.transfers = list(old.transfers) if unchanged else []
        route_change |= bool(old and old.transfers and not unchanged)
    if route_change:
        updated.warnings = [w for w in updated.warnings if not w.startswith(ROUTE_NOTICE)]
        updated.warnings.append(f"{ROUTE_NOTICE}人工修改涉及的路段与参考费用待核实，原路段费用已从小计移除。")
    if any(day.transfers for day in current.days):
        updated.estimated_cost_per_member = round(sum(n.estimated_cost for d in updated.days for n in d.nodes)
                                                 + updated.transport_cost_per_member, 2)
