"""Keep private dietary answers out of the shared itinerary."""

from ..schemas import Plan


MEAL_DIETARY_NOTICE = "餐饮候选；小队饮食要求尚未核实，请向餐馆确认菜单、食材和交叉接触情况后再决定是否用餐。"

_LEGACY_PREFIX = "餐饮候选；饮食要求（"
_LEGACY_SUFFIX = "）尚未核实，请向餐馆确认后再决定是否用餐。"


def public_meal_notes(plan: Plan) -> Plan:
    """Hide old generated dietary text without changing the stored plan."""
    days = []
    changed = False
    for day in plan.days:
        nodes = []
        for node in day.nodes:
            intro, marker, note = node.description.partition(_LEGACY_PREFIX)
            if marker:
                _, separator, details = note.rpartition(_LEGACY_SUFFIX)
                description = intro + MEAL_DIETARY_NOTICE + (details if separator else "")
                node = node.model_copy(update={"description": description})
                changed = True
            nodes.append(node)
        days.append(day.model_copy(update={"nodes": nodes}))
    return plan.model_copy(update={"days": days}) if changed else plan
