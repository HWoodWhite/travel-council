"""Versioned A-to-B contract; missing information is a first-class result."""
from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator, field_validator

from .catalog import CatalogModel, Poi, Route, normalize_city


RequiredField = Literal["coordinates", "opening", "ticket", "reference_cost", "suggested_minutes", "indoor_walking", "accessibility", "dietary", "reservation"]


class PlaceQuery(CatalogModel):
    key: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    city: str = Field(min_length=1, max_length=40)
    query: str = Field(min_length=2, max_length=80)
    selected_poi_id: str | None = None
    nearby_place_keys: list[str] = Field(default_factory=list, max_length=3)
    local_area_only: bool = False
    enrich_details: bool = True
    visit_date: date | None = None
    categories: list[Literal["attraction", "museum", "park", "meal", "hotel", "transport", "other"]] = Field(default_factory=lambda: ["attraction", "museum", "park"], min_length=1, max_length=7)
    required_fields: list[RequiredField] = Field(default_factory=lambda: ["coordinates", "opening"])

    @field_validator("city")
    @classmethod
    def city_label(cls, value):
        return normalize_city(value)


class LegQuery(CatalogModel):
    from_key: str
    to_key: str
    mode: Literal["walking", "driving", "transit", "rail"] = "transit"
    service_date: date | None = None
    departure_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


class PlanningDataRequest(CatalogModel):
    schema_version: Literal[1] = 1
    revision: int = Field(default=1, ge=1, le=100)
    visit_date: date
    places: list[PlaceQuery] = Field(min_length=1, max_length=10)
    legs: list[LegQuery] = Field(default_factory=list, max_length=30)
    allow_online: bool = False
    max_requests: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def references(self):
        keys = [p.key for p in self.places]
        if len(keys) != len(set(keys)):
            raise ValueError("地点key必须唯一")
        previous = {}
        for place in self.places:
            nearby = place.nearby_place_keys
            discoverable = (place.categories == ["meal"]
                            or set(place.categories) <= {"attraction", "museum", "park"})
            if nearby and (not discoverable or place.selected_poi_id
                           or len(nearby) != len(set(nearby))
                           or any(previous.get(key) != place.city for key in nearby)):
                raise ValueError("周边查询须引用同城且已排在前面的地点key")
            if place.local_area_only and not nearby:
                raise ValueError("只查周边时须指定中心地点")
            previous[place.key] = place.city
        unique = set()
        for leg in self.legs:
            key = (leg.from_key, leg.to_key, leg.mode, leg.service_date, leg.departure_time)
            if leg.from_key not in keys or leg.to_key not in keys or leg.from_key == leg.to_key or key in unique:
                raise ValueError("路段端点须引用不同的已定义地点，不能重复路段条件")
            unique.add(key)
        return self


class DataIssue(CatalogModel):
    """blocking prevents accepting the unchanged request; retryable only flags transient I/O.

    code + field + place_key/leg_index identify the affected fact. A failed query
    is not evidence of closure or of global physical unreachability.
    """
    code: str
    message: str
    place_key: str | None = None
    leg_index: int | None = None
    field: str | None = None
    blocking: bool = True
    retryable: bool = False


class OpeningAssessment(CatalogModel):
    visit_date: date
    status: Literal["known", "closed", "unknown"]
    windows: list[tuple[str, str]] | None = None  # []=closed; None=unknown.
    last_entry: str | None = None
    quality: Literal["reviewed", "provider_reported", "unknown"] = "unknown"
    reason: str
    exception_review_required: bool = False


class PlaceResolution(CatalogModel):
    key: str
    query: str
    city: str
    status: Literal["resolved", "ambiguous", "not_found", "unavailable"]
    candidates: list[Poi] = Field(default_factory=list)
    selected: Poi | None = None
    match_basis: str | None = None
    opening: OpeningAssessment | None = None
    field_quality: dict[str, str] = Field(default_factory=dict)


class LegResult(CatalogModel):
    index: int
    status: Literal["available", "unavailable", "unresolved", "unsupported"]
    route: Route | None = None
    cache_hit: bool = False


class PlanningDataBundle(CatalogModel):
    schema_version: Literal[1] = 1
    bundle_id: str | None = None
    trip_id: str | None = None
    run_id: str | None = None
    request_hash: str
    request: PlanningDataRequest
    created_at: datetime
    status: Literal["ready", "needs_clarification", "needs_data", "unavailable"]
    places: list[PlaceResolution]
    legs: list[LegResult]
    issues: list[DataIssue]
    external_requests: int = 0
    readiness_scope: str = "满足本次显式数据要求，不代表计划已通过校验、已预约或保证未来可通行"
