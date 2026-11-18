import math
import re
from datetime import datetime, timedelta

from ..schemas import Plan, ValidationIssue
from ..schemas.catalog import normalize_city
from ..schemas.validation import ValidationFacts, walking_limit_exceeded


def normalize_plan_costs(plan: Plan, facts: ValidationFacts, *, preserve_source_warnings: bool = False) -> None:
    """Replace model/client price claims with trusted quotes or estimates.

    Zero without a fresh quote is unknown. Refresh warnings after manual edits
    so positive personal estimates are not described as omitted from the total.
    """
    # Generated itineraries have scoped route and completeness warnings whose
    # missing evidence remains useful even when it contains a price reference.
    scoped_prefixes = ("待核实｜行程交通：", "待核实｜行程完整性：")
    previous = {warning for warning in plan.cost_warnings
                if not (preserve_source_warnings and warning.startswith(scoped_prefixes))}
    plan.warnings = [w for w in plan.warnings if w not in previous]
    unknown = estimated = 0
    for day in plan.days:
        for node in day.nodes:
            quote = facts.node_ticket_cny.get(node.id) if node.poi_id else None
            if quote is not None and abs(node.estimated_cost - quote) <= 0.01:
                node.cost_status = "verified"
            elif node.estimated_cost > 0:
                node.cost_status = "estimated"
                estimated += 1
            elif node.type == "rest" and node.estimated_cost == 0:
                node.cost_status = "not_assessed"
            else:
                node.cost_status = "unknown"
                unknown += 1
        for leg in day.transfers:
            selected = leg.selected
            if selected is None or selected.reference_cost_per_member_cny is None:
                unknown += 1
            elif selected.reference_cost_per_member_cny > 0:
                estimated += 1
    if unknown:
        plan.warnings.append(f"待核实｜费用待核实，未计入当前合计：{unknown} 项安排。预算结论待核实。")
    if estimated:
        plan.warnings.append(f"待核实｜当前费用合计包含 {estimated} 项估算费用，不是核实价格，预算结论待核实")


def _minutes(value: str) -> int:
    if not re.fullmatch(r"\d{2}:\d{2}", value):
        raise ValueError("时间格式须为 HH:mm")
    parsed = datetime.strptime(value, "%H:%M")
    return parsed.hour * 60 + parsed.minute


def _transfer_time_message(day, left, right, gap, duration):
    return (f"第 {day} 天「{left} → {right}」只留了 {max(0, gap)} 分钟，"
            f"已知路线需要 {duration} 分钟。请补足接驳时间或调整相邻安排。")


def validate_plan(plan: Plan, trip=None, preferences=(), facts: ValidationFacts | None = None):
    """Costs are per person in one currency. Missing facts stay unverified.

    must_visit accepts exact POI IDs or legacy exact titles, not fuzzy matching.
    Free-text constraints need B/A structured facts; never infer a pass.
    """
    issues = []
    facts = facts or ValidationFacts()

    def issue(code, message, node=None, severity="error"):
        issues.append(ValidationIssue(code=code, severity=severity, message=message, node_id=node))

    days = [day.day for day in plan.days]
    if not days or days != list(range(1, len(days) + 1)):
        issue("invalid_days", "行程必须按连续的天数从第 1 天排列")
    if trip and days != list(range(1, trip.days + 1)):
        issue("trip_days_mismatch", "行程天数与旅行日期不一致")
    if not math.isfinite(plan.estimated_cost_per_member) or plan.estimated_cost_per_member < 0:
        issue("invalid_total_cost", "人均预算必须是非负有限数值")
    if plan.cost_status == "unverified":
        issue("cost_unverified", "费用信息不完整，不能判断整趟行程未超预算", severity="warning")

    seen, names, identifiers = set(), set(), set()
    visited_names, visited_identifiers = set(), set()
    total_cost = plan.transport_cost_per_member
    intervals, walking_checks = [], []
    start_date = datetime.strptime(trip.start_date, "%Y-%m-%d") if trip else None
    for day in plan.days:
        if not day.nodes:
            issue("empty_day", f"第 {day.day} 天没有行程节点")
        previous_end, latest_activity, previous_stop = None, None, None
        unknown_legs = False
        transfer_edges = {(transfer.from_node_id, transfer.to_node_id) for transfer in day.transfers}
        verified_edges = set()
        failed_transfer_edges = set()
        date = start_date + timedelta(days=day.day - 1) if start_date and 1 <= day.day <= 5 else None
        for node in day.nodes:
            if (walk := facts.node_walking_minutes.get(node.id)) is not None:
                walking_checks.append((node.id, [(walk, walk)]))
            if not node.id.strip() or node.id in seen:
                issue("duplicate_node_id", "行程节点 ID 不能为空或重复", node.id)
            seen.add(node.id)
            names.add(node.title.strip())
            if node.type in {"poi", "meal"}:
                visited_names.add(node.title.strip())
                if node.poi_id:
                    visited_identifiers.add(node.poi_id)
            if trip and node.type in {"poi", "meal"} and not node.poi_id:
                issue("location_unverified", f"「{node.title}」为待核实地点安排；地点、地址及实际可用性未确认", node.id, "warning")
            if trip and node.cost_status == "unknown":
                issue("cost_unverified", f"「{node.title}」费用待核实，未计入当前合计。", node.id, "warning")
            elif trip and node.cost_status == "estimated":
                issue("cost_unverified", f"「{node.title}」费用为估算且已计入当前合计，价格与预算结论仍待核实", node.id, "warning")
            if node.poi_id:
                identifiers.add(node.poi_id)
            if trip and normalize_city(node.city) not in {normalize_city(city.city) for city in trip.cities}:
                issue("city_outside_trip", "行程包含未选择的城市", node.id)
            if not math.isfinite(node.estimated_cost) or node.estimated_cost < 0:
                issue("negative_cost", "节点费用必须是非负有限数值", node.id)
            else:
                total_cost += node.estimated_cost
            try:
                start, end = _minutes(node.start_time), _minutes(node.end_time)
            except (ValueError, TypeError):
                issue("invalid_time_format", "时间必须使用有效的 HH:mm 格式", node.id)
                previous_stop = None
                continue
            if end <= start:
                issue("invalid_time_range", "节点结束时间必须晚于开始时间；跨日活动应拆成两天", node.id)
            if previous_end is not None and start < previous_end:
                issue("schedule_overlap", f"第 {day.day} 天「{latest_activity.title}」结束于 {latest_activity.end_time}，"
                      f"与「{node.title}」的开始时间 {node.start_time} 重叠。", node.id)
            if node.type != "rest" or node.poi_id:
                if previous_stop and (not previous_stop.poi_id or previous_stop.poi_id != node.poi_id):
                    edge = (previous_stop.id, node.id)
                    leg = facts.legs.get(f"{previous_stop.id}->{node.id}")
                    if leg:
                        verified_edges.add(edge)
                        walking_checks.append((node.id, [(leg.max_continuous_walking_minutes, leg.walking_minutes)]))
                        gap = start - previous_end
                        if gap < leg.duration_minutes:
                            failed_transfer_edges.add(edge)
                            issue("insufficient_transfer_time", _transfer_time_message(
                                day.day, previous_stop.title, node.title, gap, leg.duration_minutes), node.id)
                    elif edge not in transfer_edges:
                        walking_checks.append((node.id, [(None, None)]))
                        unknown_legs = True
                previous_stop = node
            if date:
                intervals.append((date + timedelta(minutes=start), date + timedelta(minutes=end), node))
                if node.type in {"poi", "meal"}:
                    place = facts.places.get(node.poi_id or "")
                    windows = place.opening_hours.get(date.date().isoformat()) if place else None
                    if windows is None:
                        note = facts.node_opening_notes.get(node.id) or "缺少该日期的营业时间，尚未验证"
                        issue("opening_hours_unverified", f"「{node.title}」营业信息待核实：{note}", node.id, "warning")
                    else:
                        try:
                            inside = any(_minutes(a) <= start and end <= _minutes(b) for a, b in windows)
                            if not inside:
                                opening = "、".join(f"{a}–{b}" for a, b in windows)
                                limit = f"已知营业时间为 {opening}" if opening else "当天已知关闭"
                                issue("outside_opening_hours",
                                      f"第 {day.day} 天「{node.title}」安排在 {node.start_time}–{node.end_time}，{limit}。",
                                      node.id)
                        except ValueError:
                            issue("invalid_opening_hours", "营业时间数据格式有误", node.id)
            if previous_end is None or end > previous_end:
                previous_end, latest_activity = end, node
        # Online route estimates may not qualify as verified ValidationFacts,
        # but a known duration still constrains the schedule. Never downgrade
        # a known conflict to a missing-data warning.
        positions = {node.id: index for index, node in enumerate(day.nodes)}
        for transfer in day.transfers:
            left = positions.get(transfer.from_node_id)
            right = positions.get(transfer.to_node_id)
            if left is None or right is None or left >= right:
                issue("invalid_transfer", "交通路段与当天行程顺序不一致", transfer.to_node_id)
                continue
            try:
                departure = max(_minutes(n.end_time) for n in day.nodes[left:right])
                gap = _minutes(day.nodes[right].start_time) - departure
            except (ValueError, TypeError):
                continue  # Node time validation reports the original error.
            selected = transfer.selected
            options = [selected] if selected else transfer.options if not transfer.selected_mode else []
            if (transfer.from_node_id, transfer.to_node_id) not in verified_edges:
                walking_checks.append((transfer.to_node_id,
                                       [(option.continuous_walking_minutes, option.walking_minutes)
                                        for option in options] or [(None, None)]))
                if (not selected or selected.duration_minutes is None
                        or selected.continuous_walking_minutes is None and selected.walking_minutes is None):
                    unknown_legs = True
            durations = [option.duration_minutes for option in options
                         if option is not None and option.duration_minutes is not None]
            edge = (transfer.from_node_id, transfer.to_node_id)
            if durations and min(durations) > gap and edge not in failed_transfer_edges:
                issue("insufficient_transfer_time", _transfer_time_message(
                    day.day, day.nodes[left].title, day.nodes[right].title, gap, min(durations)), transfer.to_node_id)
        if trip and unknown_legs:
            issue("transport_unverified", f"第 {day.day} 天部分交通耗时、步行量缺少数据", severity="warning")

    if math.isfinite(plan.estimated_cost_per_member) and total_cost > plan.estimated_cost_per_member + 0.01:
        issue("underestimated_cost", "总人均费用低于各节点与已计入交通的人均费用合计")
    if trip:
        start_at = start_date + timedelta(minutes=_minutes(trip.start_time))
        end_at = datetime.strptime(trip.end_date, "%Y-%m-%d") if trip.end_date else start_date + timedelta(days=trip.days - 1)
        end_at += timedelta(minutes=_minutes(trip.end_time or "23:59"))
        for a, b, node in intervals:
            if a < start_at or b > end_at:
                day_number = (a.date() - start_at.date()).days + 1
                bound = f"旅行开始时间为 {trip.start_time}" if a < start_at else f"旅行结束时间为 {trip.end_time or '23:59'}"
                issue("outside_trip_window",
                      f"第 {day_number} 天「{node.title}」安排在 {node.start_time}–{node.end_time}，{bound}。", node.id)
    for pref in preferences:
        if not pref.submitted:
            continue
        if pref.budget is not None and max(total_cost, plan.estimated_cost_per_member) > pref.budget:
            issue("budget_exceeded", "行程超出成员的预算上限")
        if any(place.strip() not in visited_names | visited_identifiers for place in pref.must_visit):
            issue("missing_required_place", "行程未覆盖成员指定的必去地点（按 ID 或完整名称核对）")
        if any(place.strip() in names | identifiers for place in pref.avoid):
            issue("avoided_place", "行程包含成员明确排除的地点")
        if any(place.strip() not in names | identifiers for place in pref.avoid):
            issue("avoid_unverified", "未命中具体地点的避开事项需要语义或标签检查", severity="warning")
        try:
            lower = datetime.fromisoformat(pref.available_from) if pref.available_from else None
            upper = datetime.fromisoformat(pref.available_until) if pref.available_until else None
            if any((lower and a < lower) or (upper and b > upper) for a, b, _ in intervals):
                issue("outside_member_window", "行程超出成员可参与的时间范围")
        except (ValueError, TypeError):
            issue("invalid_availability", "成员可用时间格式有误")
        if pref.walking_limit_minutes is not None:
            walking_unknown = False
            for node_id, options in walking_checks:
                assessments = [walking_limit_exceeded(longest, total, pref.walking_limit_minutes)
                               for longest, total in options]
                if all(result is True for result in assessments):
                    issue("walking_limit_exceeded", "单次连续步行时长超出成员上限", node_id)
                elif False not in assessments and None in assessments:
                    walking_unknown = True
            missing_attraction_walk = any(n.id not in facts.node_walking_minutes
                                          for d in plan.days for n in d.nodes if n.type in {"poi", "meal"})
            if walking_unknown or missing_attraction_walk:
                issue("walking_unverified", "部分路段或地点的单次连续步行时长待核实", severity="warning")
        if pref.dietary_restrictions or pref.dietary_note or pref.accessibility_needs or pref.note:
            issue("text_constraints_unverified", "饮食、无障碍或补充文字要求需进一步核实", severity="warning")
    return list({(i.code, i.node_id, i.message): i for i in issues}.values())
