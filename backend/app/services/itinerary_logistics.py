"""Attach sourced transport estimates to a planned itinerary."""
from datetime import date, timedelta
from math import ceil, cos, hypot, radians
import re
from time import monotonic

from ..schemas.catalog import project_poi_city
from ..schemas.plan import PlanTransfer, TransferOption
from ..schemas.planning_data import LegQuery, PlaceQuery, PlanningDataRequest
from ..schemas.validation import walking_limit_exceeded
from .opening_service import opening_for_date
from .planning_preflight import group_availability


MODES = ("walking", "transit", "driving")
MODE_LABELS = {"walking": "步行", "transit": "公交地铁", "driving": "驾车"}
ROUTE_NOTICE = "待核实｜行程交通："
ROUTE_REQUEST_LIMIT = 36
ROUTE_TIME_LIMIT_SECONDS = 65
PROJECT_ROUTE_LIMIT_NOTICE = "项目高德路线查询额度已用完"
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
    poi = catalog.get_poi(node.poi_id) if node.poi_id else None
    return project_poi_city(poi, node.city) if poi is not None else None


def endpoint(key, poi, day):
    return PlaceQuery(key=key, city=poi.city, query=poi.name, selected_poi_id=poi.id,
                      categories=[poi.category], required_fields=[], visit_date=day, enrich_details=False)


def _day_activity_bounds(context, service_day):
    start, end = group_availability(context.trip, context.preferences)
    if not start.date() <= service_day <= end.date():
        return 24 * 60, 0
    first = start.hour * 60 + start.minute if start.date() == service_day else 0
    last = end.hour * 60 + end.minute if end.date() == service_day else 23 * 60 + 59
    confirmed_ends = [minutes(match[1].replace("：", ":")) for d in context.decisions
                      if d.status == "confirmed" and d.kind == "revision"
                      for match in DAILY_END.finditer(d.content or "")]
    return first, min([last, *(value for value in confirmed_ends if value is not None)])


def _fit_activity_start(catalog, node, service_day, start, duration, arrival, limit):
    windows = [(0, limit)]
    last_entry = limit
    poi = lookup_place(catalog, node)
    if node.type in {"poi", "meal"} and poi is not None:
        opening = opening_for_date(poi, service_day)
        if opening.status == "closed":
            return None
        if opening.windows is not None:
            windows = [(minutes(a), minutes(b)) for a, b in opening.windows]
        if opening.last_entry is not None:
            last_entry = minutes(opening.last_entry)
    possible = []
    for opens, closes in windows:
        earliest = max(arrival, opens)
        latest = min(last_entry, min(limit, closes) - duration)
        if earliest <= latest:
            possible.append(min(max(start, earliest), latest))
    return min(possible, key=lambda value: abs(value - start), default=None)


def _fit_suffix(catalog, day, index, arrival, bounds, service_day):
    first, limit = bounds
    changes = []
    earliest = max(first, arrival)
    for offset, node in enumerate(day.nodes[index:]):
        start, end = minutes(node.start_time), minutes(node.end_time)
        if start is None or end is None or end <= start:
            return None
        if offset and earliest <= start:
            break  # Unallocated time absorbed the delay; later bookings can stay put.
        if node.type == "intercity_transport":
            return changes if earliest <= start and end <= limit else None
        duration = end - start
        fitted = _fit_activity_start(catalog, node, service_day, start, duration, earliest, limit)
        if fitted is None:
            return None
        if fitted != start:
            changes.append((node, clock(fitted), clock(fitted + duration)))
        earliest = fitted + duration
    return changes


def _separate_overlapping_activities(catalog, day, bounds, service_day):
    latest_end = 0
    for index, node in enumerate(day.nodes):
        start, end = minutes(node.start_time), minutes(node.end_time)
        if start is None or end is None or end <= start:
            continue  # The Validator reports invalid activity times.
        if start < latest_end:
            # Fix the activity overlap before routes are available. The route
            # comparison still checks real durations or marks the leg unknown.
            changes = _fit_suffix(catalog, day, index, latest_end, bounds, service_day)
            for activity, new_start, new_end in changes or []:
                activity.start_time, activity.end_time = new_start, new_end
            end = minutes(node.end_time)
        latest_end = max(latest_end, end)


def _options(context, supply, endpoints, service_day, leave, modes, limit, offline_reason):
    start, stop = endpoints
    data = supply(context, PlanningDataRequest(visit_date=service_day, revision=2, allow_online=not offline_reason,
        max_requests=max(1, limit),
        places=[endpoint("start", start, service_day), endpoint("stop", stop, service_day)],
        legs=[LegQuery(from_key="start", to_key="stop", mode=mode, service_date=service_day,
                       departure_time=clock(leave) if mode == "transit" else None) for mode in modes]))
    legs = {l.index: l for l in data.legs}
    issues = {i.leg_index: i for i in reversed(data.issues) if i.leg_index is not None}
    options = {}
    for index, mode in enumerate(modes):
        leg = legs.get(index)
        route = leg.route if leg and leg.status == "available" else None
        if not route:
            issue = issues.get(index)
            code = getattr(issue, "code", None)
            if code == "offline_route_missing" and offline_reason:
                reason = offline_reason
            elif code == "request_budget":
                reason = "本轮分配的该路段路线查询预算已用完"
            else:
                reason = issue.message if issue else "本轮未获得路线"
            options[mode] = TransferOption(mode=mode, note=reason)
            continue
        note = None
        cost = route.cost_cny
        vehicle = route.taxi_cost_per_vehicle_cny
        if mode == "driving":
            members = len(context.trip.members) or 1
            cost = ceil(members / 4) * vehicle / members if vehicle is not None else None
            note = "打车参考，每车最多 4 人并按小队人数均摊；实际车费和用车条件待核实"
        options[mode] = TransferOption(mode=mode, duration_minutes=route.duration_minutes,
            walking_minutes=route.walking_minutes,
            max_continuous_walking_minutes=getattr(route, "max_continuous_walking_minutes", None),
            reference_cost_per_member_cny=round(cost, 2) if cost is not None else None,
            taxi_cost_per_vehicle_cny=vehicle, note=note)
    quota_exhausted = any(getattr(issue, "code", None) == "project_budget" for issue in issues.values())
    return [options[mode] for mode in MODES if mode in options], data.external_requests, quota_exhausted


def _rank(option, gap, remaining_cost, walking_status):
    duration = option.duration_minutes
    cost = option.reference_cost_per_member_cny
    return (
        {False: 0, None: 1, True: 2}[walking_status],
        remaining_cost is not None and cost is not None and cost > remaining_cost,
        0 if option.mode == "walking" and duration <= 20 else 1 if option.mode == "transit" else 2 if option.mode == "driving" else 3,
        max(0, duration - gap),
        duration,
    )


def same_site(a, b):
    """Use explicit provider relationships, never a shared name/proximity alone."""
    if a is None or b is None or a.city != b.city:
        return False
    def identities(p):
        values = {p.id}
        if getattr(p, "provider", None) == "amap" and getattr(p, "provider_id", None):
            values.add("amap:" + p.provider_id.removeprefix("amap:"))
        return values
    left, right = getattr(a, "parent_poi_id", None), getattr(b, "parent_poi_id", None)
    return bool(left in identities(b) or right in identities(a) or (left and left == right))


def _departure(left, rest):
    rest_end = minutes(rest.end_time) if rest else None
    return rest_end if rest_end is not None else minutes(left.end_time)


def _day_pairs(day, catalog):
    pairs = []
    previous, rest = None, None
    for index, node in enumerate(day.nodes):
        if node.type == "rest" and not node.poi_id:
            rest = node
            continue
        left, previous = previous, node
        after_rest, rest = rest, None
        if not left or (left.poi_id and left.poi_id == node.poi_id):
            continue
        departure, arrival = _departure(left, after_rest), minutes(node.start_time)
        if departure is None or arrival is None or departure > arrival:
            continue  # The business Validator catches malformed clocks and overlap.
        endpoints = (lookup_place(catalog, left), lookup_place(catalog, node))
        pairs.append((index, left, node, after_rest, endpoints if all(has_coordinates(p) for p in endpoints) else None))
    return pairs


def _rounds_by_queryable_leg(pairs_by_day):
    rounds = []
    for day_index, pairs in enumerate(pairs_by_day):
        round_index = 0
        for pair in pairs:
            if round_index == len(rounds):
                rounds.append([])
            rounds[round_index].append((day_index, pair))
            if pair[-1] is not None:
                round_index += 1
    return rounds


def _mode_order(endpoints, internal):
    if internal:
        return ("walking",)
    start, stop = endpoints
    a = start.exit_location or start.entrance_location or (start.longitude, start.latitude)
    b = stop.entrance_location or (stop.longitude, stop.latitude)
    # Straight-line distance orders the online attempts. Route evidence still comes from A.
    longitude_scale = 111 * cos(radians((a[1] + b[1]) / 2))
    distance_km = hypot((a[0] - b[0]) * longitude_scale, (a[1] - b[1]) * 111)
    if start.city == stop.city and distance_km <= 1.5:
        return MODES
    return ("transit", "driving", "walking")


def _plan_transfers(context, plan, catalog, supply, constraints, map_requests_available, *, online):
    first = date.fromisoformat(context.trip.start_date)
    remaining_cost = constraints["budget_per_member"]
    if remaining_cost is not None:
        remaining_cost -= sum(node.estimated_cost for day in plan.days for node in day.nodes)
    external_deadline = min(monotonic() + ROUTE_TIME_LIMIT_SECONDS,
                            getattr(context, "evidence_deadline", None) or float("inf"))
    remaining_requests = ROUTE_REQUEST_LIMIT
    if map_requests_available is not None:
        remaining_requests = min(remaining_requests, map_requests_available)
    quota_limited = map_requests_available is not None and map_requests_available <= ROUTE_REQUEST_LIMIT
    days = [day for day in plan.days if 1 <= day.day <= context.trip.days]
    service_days = [first + timedelta(days=day.day - 1) for day in days]
    activity_bounds = [_day_activity_bounds(context, service_day) for service_day in service_days]
    for day, service_day, bounds in zip(days, service_days, activity_bounds):
        _separate_overlapping_activities(catalog, day, bounds, service_day)
    pairs_by_day = [_day_pairs(day, catalog) for day in days]
    remaining_pairs = sum(pair[-1] is not None for pairs in pairs_by_day for pair in pairs)
    walking_limit = constraints["walking_limit_minutes"]
    warnings_by_day = [[] for day in days]
    # Only queryable legs advance a day's round. Within-day ordering still
    # matters because an earlier leg can shift the next transit departure.
    for group in _rounds_by_queryable_leg(pairs_by_day):
        for day_index, pair in group:
            day = days[day_index]
            warnings = warnings_by_day[day_index]
            service_day = service_days[day_index]
            index, left, node, rest, endpoints = pair
            label = f"第{day.day}天「{left.title} → {node.title}」"
            departure = _departure(left, rest)
            summary = PlanTransfer(from_node_id=left.id, to_node_id=node.id, from_title=left.title,
                                   to_title=node.title, departure_time=clock(departure))
            day.transfers.append(summary)
            if endpoints is None:
                reason = "缺少路线端点坐标"
                warnings.append(f"{ROUTE_NOTICE}{label}{reason}，交通耗时及费用待核实。")
                summary.requires_review = True
                summary.options = [TransferOption(mode=mode, note=reason) for mode in MODES]
                continue
            internal = same_site(*endpoints)
            modes = _mode_order(endpoints, internal)
            offline_reason = None
            if not online:
                offline_reason = "本地目录没有当前日期及时段的有效路线，可联网后重试或手工核对"
            elif remaining_requests <= 0:
                offline_reason = PROJECT_ROUTE_LIMIT_NOTICE if quota_limited else "本次路线比较外部请求预算已用完"
            elif monotonic() >= external_deadline:
                offline_reason = "本次路线比较时间预算已用完"
            # Use at least one attempt per leg while quota allows, then use
            # spare attempts for more modes. Cache hits leave quota for later legs.
            allowance = min(len(modes), max(1, remaining_requests // remaining_pairs))
            remaining_pairs -= 1
            options, used, quota_exhausted = _options(context, supply, endpoints, service_day, departure,
                                                      modes, allowance, offline_reason)
            remaining_requests = 0 if quota_exhausted else remaining_requests - used
            quota_limited |= quota_exhausted
            summary.options = options
            scheduled_start = minutes(node.start_time)
            gap = scheduled_start - departure
            available = [(option, False if walking_limit is None else walking_limit_exceeded(
                option.continuous_walking_minutes, option.walking_minutes, walking_limit))
                for option in options if option.duration_minutes is not None]
            available.sort(key=lambda item: _rank(item[0], gap, remaining_cost, item[1]))
            if internal:
                # Roads to a scenic area's entrances do not prove that its
                # internal exhibition can be reached by taxi/public transit.
                note = "同一场所内移动，仅比较步行；园内通道和无障碍条件仍需确认"
                walking = options[0]
                walking.note = f"{note}；{walking.note}" if walking.note else note
            for option, walking_status in available:
                if walking_status is True:
                    continue
                changes = _fit_suffix(catalog, day, index, departure + option.duration_minutes,
                                      activity_bounds[day_index], service_day)
                if changes is None:
                    continue
                for stop, start, end in changes:
                    stop.start_time, stop.end_time = start, end
                summary.selected_mode = option.mode
                summary.adjusted_minutes = max(0, minutes(node.start_time) - scheduled_start)
                if remaining_cost is not None and option.reference_cost_per_member_cny is not None:
                    remaining_cost -= option.reference_cost_per_member_cny
                summary.requires_review = option.reference_cost_per_member_cny is None or walking_status is None
                if option.reference_cost_per_member_cny is None:
                    warnings.append(f"{ROUTE_NOTICE}{label}{MODE_LABELS[option.mode]}费用待核实，未计入当前合计。")
                if walking_status is None:
                    warnings.append(f"{ROUTE_NOTICE}{label}单次连续步行时长待核实。")
                break
            if not summary.selected_mode:
                summary.requires_review = True
                reason = ("园内步行路线未取得或不能满足时间/步行限制，请调整安排或确认园内接驳"
                          if internal else "未获得可用路线" if not available else "在营业时间、步行上限或结束时间内无法自动排入现有方案")
                reasons = list(dict.fromkeys(o.note for o in options if o.duration_minutes is None and o.note))
                details = ("（" + "；".join(reasons) + "）") if not available and reasons else ""
                warnings.append(f"{ROUTE_NOTICE}{label}{reason}{details}，交通耗时及费用待核实。")
    for warnings in warnings_by_day:
        plan.warnings.extend(warnings)
    plan.estimated_cost_per_member = round(sum(n.estimated_cost for d in plan.days for n in d.nodes)
                                          + plan.transport_cost_per_member, 2)


def add_logistics(context, plan, catalog, supply, constraints, online, *, map_requests_available=None):
    plan.warnings = [w for w in plan.warnings if not w.startswith(ROUTE_NOTICE)]
    for day in plan.days:
        day.transfers = []
    if online:
        # Models sometimes insert "前往某景点" as an unpriced transport node.
        # For local travel, its time gap already reserves the journey; query the
        # actual places and represent the route once in transfers. Keep paid,
        # identified and cross-city transport nodes rather than erase bookings.
        for day in plan.days:
            retained = []
            for index, node in enumerate(day.nodes):
                if node.type != "intercity_transport" or node.poi_id or node.estimated_cost != 0:
                    retained.append(node)
                    continue
                left = next((n for n in reversed(day.nodes[:index]) if n.type in {"poi", "meal"}), None)
                right = next((n for n in day.nodes[index + 1:] if n.type in {"poi", "meal"}), None)
                if left is None or right is None or not left.city == node.city == right.city:
                    retained.append(node)
                    continue
                clocks = [minutes(left.end_time), minutes(node.start_time),
                          minutes(node.end_time), minutes(right.start_time)]
                placeholder = all(t is not None for t in clocks) and clocks == sorted(clocks)
                if not placeholder:
                    retained.append(node)
            day.nodes = retained
    _plan_transfers(context, plan, catalog, supply, constraints, map_requests_available, online=online)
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
        # The submitted total can include personal estimates outside the nodes.
        # Only remove invalidated server-side fares; do not replace that total
        # with the known subtotal or silently hide an over-budget manual edit.
        updated.estimated_cost_per_member = round(updated.estimated_cost_per_member
                                                 - current.transport_cost_per_member
                                                 + updated.transport_cost_per_member, 2)
