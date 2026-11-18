"""Detect deterministic conflicts before asking the planner to draft a trip."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from .b_llm_client import PlannerError
from .planning_data_service import is_required_visit_candidate, normalized_name


class PlanningRequirementsConflict(PlannerError):
    """Members need to amend the original requirements before trying again."""


def group_availability(trip, preferences):
    first = date.fromisoformat(trip.start_date)
    final = date.fromisoformat(trip.end_date) if trip.end_date else first + timedelta(days=trip.days - 1)
    start = datetime.combine(first, time.fromisoformat(trip.start_time))
    end = datetime.combine(final, time.fromisoformat(trip.end_time or "23:59"))
    for preference in preferences:
        if not preference.submitted:
            continue
        if preference.available_from:
            start = max(start, datetime.fromisoformat(preference.available_from))
        if preference.available_until:
            end = min(end, datetime.fromisoformat(preference.available_until))
    return start, end


def check_group_availability(context):
    start, end = group_availability(context.trip, context.preferences)
    if end <= start:
        raise PlanningRequirementsConflict(
            "已提交成员在旅行期间没有共同可参加的时段。"
            "请相关成员在「我的旅行需求」中调整最早参加或最晚离开时间，再重新生成。"
        )


def check_required_ticket_budget(context, bundle):
    preferences = [p for p in context.preferences if p.submitted]
    budgets = [Decimal(str(p.budget)) for p in preferences if p.budget is not None]
    required = {normalized_name(term) for p in preferences for term in p.must_visit if term.strip()}
    if not budgets or not required:
        return
    tickets = {}
    for place in bundle.places:
        poi = place.selected
        if (place.status != "resolved" or not poi or not is_required_visit_candidate(poi)
                or poi.ticket_cny is None or place.field_quality.get("ticket") != "maintained"):
            continue
        names = (place.query, poi.id, poi.name, *poi.aliases)
        if required.intersection(map(normalized_name, names)):
            tickets[poi.id] = poi
    total = sum((Decimal(str(poi.ticket_cny)) for poi in tickets.values()), Decimal(0))
    budget = min(budgets)
    if total > budget:
        names = "、".join(f"「{poi.name}」" for poi in tickets.values() if poi.ticket_cny > 0)
        raise PlanningRequirementsConflict(
            f"必去地点 {names} 的已核实门票合计 ¥{total:.2f}/人，"
            f"超过小队人均预算上限 ¥{budget:.2f}，至少还差 ¥{total - budget:.2f}。"
            "请先协商调整必去地点或预算，再重新生成。"
        )
