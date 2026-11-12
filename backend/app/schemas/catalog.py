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


class Poi(CatalogModel):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9:_-]+$")
    name: str = Field(min_length=1, max_length=100)
    city: str | None = Field(default=None, min_length=1, max_length=40)
    province: str | None = Field(default=None, max_length=40)
    district: str | None = None
    category: Literal["attraction", "museum", "park", "meal", "hotel", "transport", "other"] = "attraction"
    address: str | None = Field(default=None, min_length=1, max_length=300)
    scenic_grade: Literal["3A", "4A", "5A"] | None = None
    adcode: str | None = None
    provider: str | None = None
    provider_id: str | None = None
    opening_hours_text: str | None = None
    longitude: float | None = Field(default=None, ge=-180, le=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    coordinate_system: Literal["GCJ-02", "WGS84"] | None = None
    timezone: str = "Asia/Shanghai"
    ticket_cny: float | None = Field(default=None, ge=0)
    suggested_minutes: int | None = Field(default=None, gt=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    tags: list[str] = Field(default_factory=list)
    opening: OpeningRule | None = None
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
        return self


class Route(CatalogModel):
    from_poi_id: str = Field(min_length=1)
    to_poi_id: str = Field(min_length=1)
    mode: Literal["walking", "transit", "driving", "rail"]
    duration_minutes: int | None = Field(default=None, gt=0)
    walking_minutes: int | None = Field(default=None, ge=0)
    distance_meters: int | None = Field(default=None, ge=0)
    cost_cny: float | None = Field(default=None, ge=0)
    quality: Literal["verified", "estimated", "unknown"]
    valid_from: date
    valid_until: date
    sources: list[Evidence] = Field(min_length=1)
    notes: str = ""
    provider: str | None = None
    observed_at: datetime | None = None
    service_date: date | None = None
    departure_time: str | None = None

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
