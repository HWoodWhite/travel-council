"""Collect plausible sightseeing and meal candidates by area before planning."""
from copy import copy
from datetime import date, datetime, time, timedelta
from math import ceil, hypot
import re
from time import monotonic
from zoneinfo import ZoneInfo

from ..schemas.catalog import CHANGBAISHAN_CORE_MCT_ID, Poi, normalize_city
from ..schemas.planning_data import PlaceQuery, PlaceResolution, PlanningDataRequest
from .itinerary_logistics import has_coordinates
from .opening_service import opening_for_date
from .planning_data_service import PlanningDataService, SIGHTSEEING_CATEGORIES, is_sightseeing_candidate, normalized_name
from .planning_preflight import group_availability


AREA_RADIUS_METERS = 4500
ATTEMPT_LIMIT = 12
THEME_TERMS = {
    "摄影": ("观景", "公园", "步道", "古镇", "打卡"),
    "拍照": ("观景", "公园", "步道", "古镇", "打卡"),
    "夜游": ("夜景", "夜游", "观景", "江滩"),
    "文化": ("博物馆", "古镇", "纪念馆", "老街"),
    "自然": ("公园", "森林", "湿地", "风景"),
}
SCENIC_SUFFIX = re.compile(r"(?:国家级风景名胜区|风景名胜区|旅游景区|风景区|景区|风光)+$")


def daily_visit_capacity(context, pace):
    trip = context.trip
    first = date.fromisoformat(trip.start_date)
    final = date.fromisoformat(trip.end_date) if trip.end_date else first + timedelta(days=trip.days - 1)
    start_bound, end_bound = group_availability(trip, context.preferences)
    per_stop = {"relaxed": 235, "balanced": 175, "packed": 135}.get(pace, 175)
    days = []
    for index in range(trip.days):
        number = index + 1
        day = first + timedelta(days=index)
        city_index = min(len(trip.cities) - 1, index * len(trip.cities) // trip.days)
        city = next((stop.city for stop in trip.cities if stop.day_start is not None and stop.day_end is not None
                     and stop.day_start <= number <= stop.day_end), trip.cities[city_index].city)
        default_start = time(0) if day == first else time(9)
        default_end = time(23, 59) if day == final else time(18, 30)
        lower = max(start_bound, datetime.combine(day, default_start))
        upper = min(end_bound, datetime.combine(day, default_end))
        available = max(0, int((upper - lower).total_seconds() // 60))
        lunch = available >= 180 and lower.time() < time(13, 30) and upper.time() > time(11, 30)
        sightseeing = available - (45 if lunch else 0)
        slots = max(1, min(5, sightseeing // per_stop)) if sightseeing >= 50 else 0
        days.append({"day": number, "date": day.isoformat(), "city": normalize_city(city),
                     "start": lower.strftime("%H:%M") if lower.date() == day else "18:30",
                     "end": upper.strftime("%H:%M") if upper.date() == day else "18:30",
                     "available_minutes": available, "visit_slots": slots})
    return days


def visit_candidate(poi, avoid):
    name = poi.name
    return (is_sightseeing_candidate(poi)
            and poi.id not in avoid and not any(word in name for word in avoid if word)
            and not ("商场" in avoid and any(word in name for word in ("商贸", "购物中心"))))


def _visit_name(poi):
    parts = [normalized_name(part) for part in re.split(r"[-—]", poi.name)]
    names = {SCENIC_SUFFIX.sub("", part) or part for part in parts}
    return next(iter(names)) if len(names) == 1 else normalized_name(poi.name)


def _meters(a, b):
    if not has_coordinates(a) or not has_coordinates(b):
        return float("inf")
    return hypot((a.longitude - b.longitude) * 100_000, (a.latitude - b.latitude) * 111_000)


def _match_interest(poi, interest_votes):
    category = {"attraction": "景区", "museum": "博物馆文化", "park": "公园自然"}.get(poi.category, "")
    text = " ".join([poi.name, category, *getattr(poi, "tags", [])])
    return sum(votes for interest, votes in interest_votes.items()
               if interest in text or any(word in text for key, terms in THEME_TERMS.items()
                                          if key in interest for word in terms))


def _city_pool(catalog, city, avoid):
    return {p.id: p for category in SIGHTSEEING_CATEGORIES
            for p in catalog.list_pois(city, category=category, limit=200)
            if visit_candidate(p, avoid)}


def _anchors(seeds, pool, region_limit, interest_votes):
    result = []
    for poi in seeds:
        if has_coordinates(poi) and all(_meters(poi, selected) > AREA_RADIUS_METERS for selected in result):
            result.append(poi)
    # A long stay without enough distinct must-visit areas can branch out to
    # other populated local areas. Keep at least one anchor when possible.
    if len(result) >= region_limit:
        return result
    options = [p for p in pool.values() if has_coordinates(p)]
    ranks = {p.id: sum(_meters(p, other) <= AREA_RADIUS_METERS for other in options) for p in options}
    for poi in sorted(options, key=lambda p: (-_match_interest(p, interest_votes), -ranks[p.id], p.id)):
        if len(result) >= region_limit:
            break
        if all(_meters(poi, other) > AREA_RADIUS_METERS for other in result):
            result.append(poi)
    return result


def _assigned_area(poi, anchors):
    distances = [(_meters(poi, anchor), anchor.id) for anchor in anchors]
    best = min(distances, default=(float("inf"), None))
    if best[0] <= AREA_RADIUS_METERS:
        return best[1]
    district = getattr(poi, "district", None)
    if district and not has_coordinates(poi):
        return next((a.id for a in anchors if a.district == district), None)
    return None


def _area_requests(context, request, anchors, capacity, pool, supply, attempts):
    results = {}
    used = 0
    failures = {}
    first = request.visit_date
    for index, anchor in enumerate(anchors):
        allowance = max(0, ceil((attempts - used) / (len(anchors) - index)))
        online = request.allow_online and allowance > 0 and _within_deadline(context)
        key = f"region-{index}"
        places = [PlaceQuery(key=key, city=anchor.city, query=anchor.name, categories=[anchor.category],
                             selected_poi_id=anchor.id, enrich_details=False, required_fields=[]),
                  PlaceQuery(key=f"{key}-meal", city=anchor.city, query="附近餐馆", categories=["meal"],
                             nearby_place_keys=[key], local_area_only=True, required_fields=[])]
        if sum(_meters(p, anchor) <= AREA_RADIUS_METERS for p in pool.values()) < capacity:
            places.append(PlaceQuery(key=f"{key}-visits", city=anchor.city, query="附近游览地点",
                categories=list(SIGHTSEEING_CATEGORIES), nearby_place_keys=[key], local_area_only=True, required_fields=[]))
        inquiry = PlanningDataRequest(visit_date=first, revision=4, places=places, allow_online=online,
                                      max_requests=max(1, min(allowance, len(places) + 1)))
        data = supply(context, inquiry)
        used += data.external_requests
        for issue in data.issues:
            if issue.code in LOOKUP_LIMITS:
                kind = "meal" if issue.place_key == f"{key}-meal" else "visits"
                failures[kind] = issue.message
        results[anchor.id] = {p.key.rsplit("-", 1)[-1]: p.candidates for p in data.places
                              if p.key in {f"{key}-meal", f"{key}-visits"}}
    return results, used, failures


def _within_deadline(context):
    return monotonic() < (context.evidence_deadline or float("inf"))


LOOKUP_LIMITS = {"project_budget", "quota_exceeded", "request_budget", "time_budget",
                 "rate_limited", "network_error", "permission_denied", "missing_key"}


def expand_candidates(context, request, bundle, catalog, supply, constraints):
    """Return a planner view of the frozen initial bundle and regional queries."""
    expanded = copy(bundle)
    expanded.places = list(bundle.places)
    days = daily_visit_capacity(context, constraints["pace"])
    recorded = {p.selected.id for p in bundle.places if p.selected is not None}
    requested = {p.key: p for p in request.places}
    must_terms = set(constraints["must_visit"])
    interest_votes = constraints.get("interest_votes", dict.fromkeys(constraints["interests"], 1))
    required_ids = {
        p.selected.id for p in bundle.places if p.selected is not None and (
            {p.selected.id, p.selected.name, p.query, *getattr(p.selected, "aliases", [])} & must_terms
            or (p.key in requested and requested[p.key].selected_poi_id in must_terms)
        )
    }
    today = datetime.now(ZoneInfo("Asia/Shanghai"))
    regions = []
    sources = {}
    attempts = ATTEMPT_LIMIT
    all_cities = list(dict.fromkeys(d["city"] for d in days if d["visit_slots"]))
    for index, city in enumerate(all_cities):
        source = sources[city] = {}
        city_days = [day for day in days if day["city"] == city and day["visit_slots"]]
        goal = sum(day["visit_slots"] for day in city_days)
        allowance = ceil(attempts / (len(all_cities) - index))
        seeds = [r.selected for r in bundle.places if r.selected is not None
                 and r.selected.city == city and r.selected.category not in {"meal", "hotel"}]
        visit_names = {_visit_name(p) for p in seeds}
        budget = constraints["budget_per_member"]
        pool = _city_pool(catalog, city, constraints["avoid"])
        region_goal = min(3, ceil(len(city_days) / 2))
        anchors = _anchors(seeds, pool, region_goal, interest_votes)
        north_slope = city == "长白山" and any(seed.id == CHANGBAISHAN_CORE_MCT_ID for seed in seeds)
        if not anchors and not north_slope and allowance > 0 and request.allow_online and _within_deadline(context):
            data = supply(context, PlanningDataRequest(visit_date=request.visit_date, revision=4, allow_online=True,
                max_requests=min(2, allowance), places=[PlaceQuery(key="city-visits", city=city, query="风景名胜",
                                                    categories=list(SIGHTSEEING_CATEGORIES), required_fields=[])]))
            for resolution in data.places:
                if resolution.key == "city-visits":
                    pool.update({p.id: p for p in resolution.candidates if visit_candidate(p, constraints["avoid"])})
            for issue in data.issues:
                if issue.code in LOOKUP_LIMITS:
                    source["visits"] = issue.message
            anchors = _anchors(seeds, pool, region_goal, interest_votes)
            attempts -= data.external_requests
            allowance -= data.external_requests
        # Keep a reserve of choices after allocating enough actual stops.
        group_count = len(anchors) or 1
        capacity = max(2, ceil((goal + max(2, ceil(goal / 2))) / group_count))
        local, used, failures = _area_requests(context, request, anchors, capacity, pool, supply, allowance)
        source.update(failures)
        attempts -= used
        for b in local.values():
            for p in b.get("visits", []):
                if visit_candidate(p, constraints["avoid"]):
                    pool[p.id] = p
        if anchors and (meal_alternatives := [p for anchor in anchors for p in local.get(anchor.id, {}).get("meal", [])]):
            expanded.places.append(PlaceResolution(key=f"supplement-meal-{len(regions)}", query="区域用餐", city=city,
                status="ambiguous", candidates=meal_alternatives, match_basis="region_reserved_meals"))
        spare_groups = {}
        for poi in pool.values():
            if poi.id not in recorded:
                spare_groups.setdefault(_assigned_area(poi, anchors), []).append(poi)
        city_dates = [date.fromisoformat(d["date"]) for d in city_days]
        base_meals = [p for r in bundle.places for p in r.candidates if p.category == "meal" and p.city == city]
        for anchor in anchors or [None]:
            area = anchor.id if anchor else None
            anchor_seeds = [p.id for p in seeds if _assigned_area(p, anchors) == area]
            ranked = sorted(spare_groups.get(area, []),
                            key=lambda p: (not has_coordinates(p), -_match_interest(p, interest_votes),
                                           _meters(p, anchor) if anchor else 0, p.id))
            chosen = [poi_id for poi_id in anchor_seeds if poi_id not in required_ids]
            for item in ranked:
                if len(chosen) >= max(1, capacity - sum(p in required_ids for p in anchor_seeds)):
                    break
                name = _visit_name(item)
                if name in visit_names:
                    continue
                if isinstance(item, Poi):
                    if all(opening_for_date(item, day).status == "closed" for day in city_dates):
                        continue
                    item = PlanningDataService._planning_view(item, today, city_dates[0])
                price = getattr(item, "ticket_cny", None)
                if budget is not None and price is not None and price > budget:
                    continue
                if not isinstance(item, Poi):
                    # Lightweight provider stubs may supply only already resolved places.
                    continue
                chosen.append(item.id)
                recorded.add(item.id)
                visit_names.add(name)
                expanded.places.append(PlaceResolution(key=f"supplement-visit-{len(expanded.places)}", query=item.name,
                    city=city, status="resolved", selected=item, candidates=[item], match_basis="regional_catalog"))
            nearby_meals = list(local.get(area, {}).get("meal", []))
            if anchor:
                nearby_meals.extend(p for p in base_meals if _meters(p, anchor) <= 1800)
            elif north_slope:
                nearby_meals.extend(p for p in base_meals if getattr(p, "destination_scope", None) == city)
            region_name = anchor.name if anchor else "北景区游客集散中心附近（山下用餐）" if north_slope else city
            regions.append({"city": city, "anchor": region_name,
                            "must_visit_ids": [i for i in anchor_seeds if i in required_ids], "recommended_ids": chosen,
                            "meal_ids": list(dict.fromkeys(p.id for p in nearby_meals))[:4]})
    return expanded, {"daily_visit_capacity": days, "regions": regions, "source_limits": sources}
