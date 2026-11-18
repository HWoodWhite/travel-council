"""A-owned catalog. Unknown values stay None; costs are CNY per person."""
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


def normalize_province(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    for suffix in ("壮族自治区", "维吾尔自治区", "回族自治区", "特别行政区", "自治区", "省", "市"):
        if value.endswith(suffix):
            return value[:-len(suffix)] or None
    return value or None


def normalize_city(value: str) -> str:
    value = value.strip()
    if value in {"西双版纳傣族自治州", "西双版纳州"}:
        return "西双版纳"
    return "顺德" if value in {"顺德区", "佛山市顺德区", "顺德"} else value.removesuffix("市")


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Evidence(CatalogModel):
    url: HttpUrl
    checked_on: date
    note: str = Field(min_length=1, max_length=1000)


class OpeningRule(CatalogModel):
    valid_from: date
    valid_until: date
    # ISO weekday 1=Monday; absent weekday means unknown, [] means closed.
    weekly: dict[int, list[tuple[str, str]]] = Field(default_factory=dict)
    exceptions: dict[date, list[tuple[str, str]]] = Field(default_factory=dict)
    last_entry: str | None = None

    @model_validator(mode="after")
    def valid_windows(self):
        if self.valid_until < self.valid_from:
            raise ValueError("营业时间有效期结束早于开始")
        for weekday in self.weekly:
            if weekday not in range(1, 8):
                raise ValueError("星期须为 1–7")
        for windows in [*self.weekly.values(), *self.exceptions.values()]:
            previous = "00:00"
            for start, end in windows:
                for value in (start, end):
                    if len(value) != 5 or datetime.strptime(value, "%H:%M").strftime("%H:%M") != value:
                        raise ValueError("时间须为 HH:mm")
                if start >= end or start < previous:
                    raise ValueError("开放窗口必须有序且不重叠，跨日请拆分")
                previous = end
        if any(not self.valid_from <= day <= self.valid_until for day in self.exceptions):
            raise ValueError("特殊日期须在有效期内")
        if self.last_entry is not None:
            if datetime.strptime(self.last_entry, "%H:%M").strftime("%H:%M") != self.last_entry:
                raise ValueError("停止入场时间须为 HH:mm")
        return self


class DateOpeningReview(CatalogModel):
    windows: list[tuple[str, str]]
    last_entry: str | None = None
    evidence: Evidence


class Poi(CatalogModel):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9:_-]+$")
    name: str = Field(min_length=1, max_length=100)
    city: str | None = Field(default=None, min_length=1, max_length=40)
    province: str | None = Field(default=None, max_length=40)
    district: str | None = None
    destination_scope: Literal["长白山"] | None = None
    category: Literal["attraction", "museum", "park", "meal", "hotel", "transport", "other"] = "attraction"
    address: str | None = Field(default=None, min_length=1, max_length=300)
    scenic_grade: Literal["3A", "4A", "5A"] | None = None
    adcode: str | None = None
    provider: str | None = None
    provider_id: str | None = None
    provider_typecode: str | None = None
    opening_hours_text: str | None = None
    # Provider's "today" field is valid only on details_observed_at's local date.
    opening_hours_today_text: str | None = None
    observed_at: datetime | None = None
    details_observed_at: datetime | None = None
    aliases: list[str] = Field(default_factory=list)
    parent_poi_id: str | None = None
    entrance_location: tuple[float, float] | None = None
    exit_location: tuple[float, float] | None = None
    longitude: float | None = Field(default=None, ge=-180, le=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    coordinate_system: Literal["GCJ-02", "WGS84"] | None = None
    timezone: str = "Asia/Shanghai"
    ticket_cny: float | None = Field(default=None, ge=0, description="基础门票CNY/人；0=有依据的免费，null=未知；结合核实日期使用")
    ticket_checked_on: date | None = None
    reference_cost_cny: float | None = Field(default=None, ge=0, description="餐饮参考人均消费CNY/人；null=未知，不是门票或确定账单")
    reference_cost_observed_at: datetime | None = None
    reference_cost_source: Evidence | None = None
    suggested_minutes: int | None = Field(default=None, gt=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    walking_checked_on: date | None = None
    tags: list[str] = Field(default_factory=list)
    opening: OpeningRule | None = None
    date_reviews: dict[date, DateOpeningReview] = Field(default_factory=dict)
    sources: list[Evidence] = Field(min_length=1)
    notes: str = ""

    @field_validator("province")
    @classmethod
    def canonical_province(cls, value):
        return normalize_province(value)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, KeyError):
            raise ValueError("未知时区") from None
        return value

    @model_validator(mode="after")
    def coordinates_complete(self):
        if any(v is not None for v in (self.longitude, self.latitude, self.coordinate_system)):
            if any(v is None for v in (self.longitude, self.latitude, self.coordinate_system)):
                raise ValueError("经纬度与坐标系须同时提供")
        for point in (self.entrance_location, self.exit_location):
            if point and (not -180 <= point[0] <= 180 or not -90 <= point[1] <= 90 or self.coordinate_system != "GCJ-02"):
                raise ValueError("导航入口/出口须为有效GCJ-02坐标")
        for stamp in (self.observed_at, self.details_observed_at, self.reference_cost_observed_at):
            if stamp is not None and stamp.tzinfo is None:
                raise ValueError("地点查询时间须包含时区")
        for day, review in self.date_reviews.items():
            OpeningRule(valid_from=day, valid_until=day, exceptions={day: review.windows}, last_entry=review.last_entry)
        return self

    @model_validator(mode="before")
    @classmethod
    def read_legacy_catalog(cls, value):
        # Older local catalog rows and frozen evidence can contain retired fields.
        if isinstance(value, dict):
            return {key: item for key, item in value.items() if not key.startswith("hotel_reference_cost_")}
        return value


# The public MCT snapshot has a single exact core scenic-area record with no city.
# This does not assign every POI containing “长白山” to one administrative city.
CHANGBAISHAN_CORE_MCT_ID = "mct:0ca8fa732bcc65bd75584399"
YANJI_MUSEUM_MCT_ID = "mct:449a8b12bd800cbe522f5b5e"
YANJI_MUSEUM_AMAP_ID = "B05990MVFU"
CHANGBAISHAN_NORTH_DISTRICTS = {"安图县", "池北区", "长白山保护开发区"}


def is_changbaishan_north_map_poi(poi: Poi) -> bool:
    return (poi.provider == "amap" and poi.province == "吉林"
            and normalize_city(poi.city or "") in {"延边朝鲜族自治州", "长白山"}
            and poi.district in CHANGBAISHAN_NORTH_DISTRICTS)


def project_poi_city(poi: Poi, requested: str) -> Poi | None:
    """Return a planning view only when the existing row supports this destination."""
    city = normalize_city(requested)
    stored = normalize_city(poi.city or "")
    if not city:
        return poi if not stored else None
    official = poi.id.startswith("mct:")
    if (stored == city
            or city == "长白山" and poi.id == CHANGBAISHAN_CORE_MCT_ID and poi.province == "吉林"
            or city == "长白山" and poi.destination_scope == city and poi.category == "meal"
            and is_changbaishan_north_map_poi(poi)
            or city == "延吉" and stored == "延边朝鲜族自治州" and poi.province == "吉林"
            and (official and "延吉市" in poi.name or poi.provider == "amap" and poi.district == "延吉市")
            or city == "西双版纳" and not stored and poi.province == "云南" and official
            and poi.name.startswith("西双版纳")):
        return poi if poi.city == city else poi.model_copy(update={"city": city})
    return None


class TravelSegment(CatalogModel):
    kind: Literal["walking", "transit", "driving", "rail", "unknown"]
    duration_seconds: float | None = Field(default=None, ge=0)
    distance_meters: int | None = Field(default=None, ge=0)
    instruction: str | None = None
    lines: list[dict[str, str | None]] = Field(default_factory=list)


class RouteOption(CatalogModel):
    provider_index: int = Field(ge=0)
    duration_minutes: int = Field(gt=0)
    distance_meters: int | None = Field(default=None, ge=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    max_continuous_walking_minutes: int | None = Field(default=None, ge=0)
    cost_cny: float | None = Field(default=None, ge=0, description="该交通方案费用CNY/人；null=未知，0不是缺失值占位；不含景区门票")
    segments: list[TravelSegment] = Field(default_factory=list)


class Route(CatalogModel):
    from_poi_id: str = Field(min_length=1)
    to_poi_id: str = Field(min_length=1)
    mode: Literal["walking", "transit", "driving", "rail"]
    duration_minutes: int | None = Field(default=None, gt=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    distance_meters: int | None = Field(default=None, ge=0)
    cost_cny: float | None = Field(default=None, ge=0, description="该路段费用CNY/人；null=未知，0不是缺失值占位；预测性质见quality")
    taxi_cost_per_vehicle_cny: float | None = Field(default=None, gt=0)
    quality: Literal["verified", "estimated", "unknown"]
    valid_from: date
    valid_until: date
    sources: list[Evidence] = Field(min_length=1)
    notes: str = ""
    provider: str | None = None
    observed_at: datetime | None = None
    service_date: date | None = None
    departure_time: str | None = None
    alternatives: list[RouteOption] = Field(default_factory=list, max_length=5)
    origin_location_used: tuple[float, float] | None = None
    destination_location_used: tuple[float, float] | None = None
    entrance_coordinates_used: bool = False

    @property
    def max_continuous_walking_minutes(self) -> int | None:
        if self.mode == "walking":
            return self.walking_minutes if self.walking_minutes is not None else self.duration_minutes
        primary = next((option for option in self.alternatives if option.provider_index == 0), None)
        if primary is not None and primary.max_continuous_walking_minutes is not None:
            return primary.max_continuous_walking_minutes
        return 0 if self.walking_minutes == 0 else None

    @field_validator("departure_time")
    @classmethod
    def valid_departure_time(cls, value):
        if value is not None and datetime.strptime(value, "%H:%M").strftime("%H:%M") != value:
            raise ValueError("出发时间须为HH:mm")
        return value

    @field_validator("observed_at")
    @classmethod
    def aware_timestamp(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("交通查询时间须包含时区")
        return value

    @model_validator(mode="after")
    def valid_route(self):
        if self.from_poi_id == self.to_poi_id:
            raise ValueError("起终点不能相同")
        if self.valid_until < self.valid_from:
            raise ValueError("交通有效期结束早于开始")
        if self.walking_minutes is not None and self.duration_minutes is not None:
            if self.walking_minutes > self.duration_minutes:
                raise ValueError("步行时间不能超过总耗时")
            if self.mode == "walking" and self.walking_minutes != self.duration_minutes:
                raise ValueError("步行路线的步行耗时应等于总耗时")
        if self.quality == "verified" and (self.duration_minutes is None or self.walking_minutes is None):
            raise ValueError("已核实路线必须提供交通和步行耗时")
        return self


class CatalogImport(CatalogModel):
    schema_version: Literal[1] = 1
    pois: list[Poi] = Field(default_factory=list)
    routes: list[Route] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_keys(self):
        ids = [p.id for p in self.pois]
        routes = [(r.from_poi_id, r.to_poi_id, r.mode) for r in self.routes]
        if len(ids) != len(set(ids)) or len(routes) != len(set(routes)):
            raise ValueError("同一导入文件不能包含重复地点或路线")
        return self
