"""Local facts adapter for C, and candidate/transport lookup for B."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..repositories import sqlite_repository
from ..repositories.catalog_repository import CatalogRepository
from ..schemas.catalog import normalize_city
from ..schemas.validation import LegFacts, PlaceFacts, ValidationFacts
from .opening_service import opening_for_date


class CatalogService:
    def __init__(self, repository):
        self.catalog = CatalogRepository(repository)

    def facts_for_plan(self, trip, plan):
        facts = ValidationFacts()
        first_day = date.fromisoformat(trip.start_date)
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        for day in plan.days:
            actual_day = first_day + timedelta(days=day.day - 1)
            previous = None
            for node in day.nodes:
                poi = self.catalog.get_poi(node.poi_id) if node.poi_id else None
                # Don't attach one city's evidence to another city's node.
                if poi and poi.city == normalize_city(node.city) and poi.timezone == "Asia/Shanghai":
                    fresh_ticket = (poi.ticket_checked_on is not None
                                    and 0 <= (today - poi.ticket_checked_on).days <= 30
                                    and 0 <= (actual_day - today).days <= 30)
                    if poi.category != "meal" and node.type != "meal" and poi.ticket_cny is not None and fresh_ticket:
                        facts.node_ticket_cny[node.id] = poi.ticket_cny
                    rule = poi.opening
                    assessment = opening_for_date(poi, actual_day, today=today)
                    if assessment.status == "unknown":
                        facts.node_opening_notes[node.id] = assessment.reason
                    if assessment.status in {"known", "closed"}:
                        # C's current PlaceFacts accepts windows only; last-entry
                        # and quality remain available in A's explicit bundle.
                        facts.places.setdefault(node.poi_id, PlaceFacts()).opening_hours[actual_day.isoformat()] = assessment.windows
                    reviewed_walk = poi.walking_checked_on and 0 <= (today-poi.walking_checked_on).days <= 30 and 0 <= (actual_day-today).days <= 30
                    if poi.walking_minutes is not None and (reviewed_walk or rule and rule.valid_from <= actual_day <= rule.valid_until and rule.valid_from <= today <= rule.valid_until):
                        facts.node_walking_minutes[node.id] = poi.walking_minutes
                if previous and previous.poi_id and node.poi_id:
                    previous_poi = self.catalog.get_poi(previous.poi_id)
                    if (not poi or not previous_poi or poi.city != normalize_city(node.city) or previous_poi.city != normalize_city(previous.city)
                            or poi.timezone != "Asia/Shanghai" or previous_poi.timezone != "Asia/Shanghai"):
                        previous = node
                        continue
                    routes = self.catalog.get_routes(previous.poi_id, node.poi_id)
                    selected = next((t.selected_mode for t in day.transfers
                                     if (t.from_node_id, t.to_node_id) == (previous.id, node.id)), None)
                    if selected:
                        routes = [route for route in routes if route.mode == selected]
                    # Plan has no transport-mode field. Only unambiguous,
                    # verified evidence can be supplied to the Validator.
                    candidates = [r for r in routes if r.quality == "verified"
                                  and r.valid_from <= actual_day <= r.valid_until
                                  and r.valid_from <= today <= r.valid_until]
                    if len(routes) == 1 and len(candidates) == 1:
                        route = candidates[0]
                        facts.legs[f"{previous.id}->{node.id}"] = LegFacts(
                            duration_minutes=route.duration_minutes, walking_minutes=route.walking_minutes)
                previous = node
        return facts


catalog_service = CatalogService(sqlite_repository)
