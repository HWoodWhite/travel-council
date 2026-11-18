"""Opt-in AMap acquisition. No requests happen during app startup/validation.

API keys are read from the environment and never saved in catalog evidence.
"""
from datetime import date, datetime
from math import ceil
from math import isfinite
import time
from zoneinfo import ZoneInfo

import httpx

from ..provider_settings import AMAP_BASE_URL
from ..schemas.catalog import Evidence, Poi, Route, RouteOption, TravelSegment, normalize_city

SEARCH_DOC = "https://lbs.amap.com/api/webservice/guide/api-advanced/search"
ROUTE_DOC = "https://lbs.amap.com/api/webservice/guide/api/direction"


class MapDataError(ValueError):
    def __init__(self, message, *, code="provider_data", retryable=False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


class AmapCatalogClient:
    def __init__(self, key, *, transport=None, max_requests=50, usage=None, max_attempts=2):
        if not key or not key.strip():
            raise MapDataError("请在本机设置 AMAP_WEB_SERVICE_KEY", code="missing_key")
        self._key = key.strip()
        self._transport = transport
        self._max_requests = max_requests
        self._initial_max_requests = max_requests
        self.request_count = 0
        self._last_request = 0.0
        if not 1 <= max_attempts <= 2:
            raise ValueError("最多允许2次请求尝试")
        self.max_attempts = max_attempts
        self.usage = usage
        if usage is None and transport is None:
            from ..repositories import sqlite_repository
            from .map_usage import MapUsage
            self.usage = MapUsage(sqlite_repository)

    def _get(self, path, params, *, version="v3", quick=False):
        attempts = 1 if quick else self.max_attempts
        for attempt in range(attempts):
            try:
                return self._request_once(path, params, version=version, quick=quick)
            except MapDataError as error:
                if not error.retryable or attempt + 1 == attempts or self.request_count >= self._max_requests:
                    raise
                if self._transport is None:
                    time.sleep(0.5)

    def _request_once(self, path, params, *, version, quick=False):
        if self.request_count >= self._max_requests:
            raise MapDataError("本次采集请求预算已用完；请缩小范围或分批查询", code="request_budget")
        token = None
        if self.usage is not None:
            from .map_usage import MapUsageLimit
            try:
                token, wait = self.usage.reserve(version + "/" + path)
                if self._transport is None:
                    time.sleep(wait)
            except MapUsageLimit as error:
                raise MapDataError(str(error), code="project_budget") from None
        elif self._transport is None:
            time.sleep(max(0, 0.4 - (time.monotonic() - self._last_request)))
        self.request_count += 1
        self._last_request = time.monotonic()
        try:
            timeout = httpx.Timeout(3, connect=2) if quick else httpx.Timeout(10, connect=5)
            with httpx.Client(timeout=timeout, transport=self._transport) as client:
                response = client.get(f"{AMAP_BASE_URL}/{version}/{path}",
                                      params={**params, "key": self._key, "output": "JSON"})
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as error:
            if token:
                self.usage.finish(token, "http_error")
            code = error.response.status_code
            raise MapDataError("地图HTTP请求失败，请检查网络及服务配置", code="rate_limited" if code == 429 else "http_error",
                               retryable=code == 429 or code >= 500) from None
        except httpx.HTTPError:
            if token:
                self.usage.finish(token, "network_error")
            raise MapDataError("地图请求失败，请检查网络及服务配置", code="network_error", retryable=True) from None
        except ValueError:
            if token:
                self.usage.finish(token, "invalid_response")
            raise MapDataError("地图响应格式错误", code="invalid_response", retryable=True) from None
        if not isinstance(data, dict) or str(data.get("status")) != "1":
            if token:
                self.usage.finish(token, "provider_rejected")
            info = str(data.get("infocode", "")) if isinstance(data, dict) else ""
            code = "quota_exceeded" if info in {"10003", "10004", "10044"} else "rate_limited" if info in {"10014", "10019", "10020", "10021"} else "permission_denied"
            raise MapDataError("地图服务拒绝请求，请检查 Key、权限及配额", code=code)
        if token:
            self.usage.finish(token, "provider_ok")
        return data

    def search_pois(self, city, keyword, *, max_pages=8, category=None):
        """Paginate and deduplicate up to the documented 200-result query cap."""
        if not 1 <= max_pages <= 8:
            raise MapDataError("每个查询页数须为1–8；达到200条不代表全城已采全")
        result = {}
        for page in range(1, max_pages + 1):
            data = self._get("place/text", {"city": city, "keywords": keyword, "citylimit": "true",
                                            "offset": 25, "page": page, "extensions": "all"})
            pois = self._parse_pois(data, category)
            previous_count = len(result)
            result.update((poi.id, poi) for poi in pois)
            if len(pois) < 25 or len(result) == previous_count:
                break
        return list(result.values())

    def _parse_pois(self, data, category=None):
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        result = []
        try:
            for item in data["pois"]:
                longitude, latitude = map(float, item["location"].split(","))
                address = item.get("address")
                city_name = item.get("cityname")
                if not isinstance(city_name, str) or not city_name.strip():
                    raise ValueError("缺少地点城市")
                district = item.get("adname") if isinstance(item.get("adname"), str) else None
                normalized_city = normalize_city("顺德" if district == "顺德区" else city_name)
                typecode = str(item.get("typecode") or "")
                inferred = {"05": "meal", "10": "hotel", "11": "attraction", "15": "transport"}.get(typecode[:2], "other")
                type_name = item.get("type") if isinstance(item.get("type"), str) else ""
                if "博物馆" in type_name:
                    inferred = "museum"
                elif "公园" in type_name:
                    inferred = "park"
                elif any(word in type_name for word in ("游乐场", "主题公园", "娱乐场")) or typecode.startswith("0805"):
                    inferred = "attraction"
                business = item.get("business") or item.get("biz_ext") or {}
                reference = None
                if inferred == "meal" and isinstance(business, dict):
                    try:
                        value = business.get("cost")
                        amount = float(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None
                        # Provider zero/empty values are not evidence of a free meal.
                        if amount is not None and isfinite(amount) and amount > 0:
                            reference = amount
                    except (TypeError, ValueError):
                        pass
                reference_source = Evidence(url=SEARCH_DOC, checked_on=today,
                                            note="高德餐饮POI参考人均消费，非门票、非确定账单") if reference is not None else None
                result.append(Poi(
                    id="amap:" + item["id"], name=item["name"], city=normalized_city, category=inferred,
                    province=item.get("pname") if isinstance(item.get("pname"), str) else None,
                    district=district, adcode=item.get("adcode") if isinstance(item.get("adcode"), str) else None,
                    provider="amap", provider_id=item["id"],
                    provider_typecode=typecode or None,
                    observed_at=datetime.now(ZoneInfo("Asia/Shanghai")),
                    reference_cost_cny=reference,
                    reference_cost_observed_at=datetime.now(ZoneInfo("Asia/Shanghai")) if reference is not None else None,
                    reference_cost_source=reference_source,
                    parent_poi_id="amap:" + item["parent"] if isinstance(item.get("parent"), str) and item["parent"] else None,
                    address=address if isinstance(address, str) and address.strip() else None,
                    longitude=longitude, latitude=latitude, coordinate_system="GCJ-02",
                    sources=[Evidence(url=SEARCH_DOC, checked_on=today, note="高德 POI 关键词查询；不将人均消费字段当作门票")],
                    notes="城市去市后缀；顺德区沿用项目的顺德标签。营业时间、门票和游玩时长需另行核实。",
                ))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise MapDataError("地图地点记录字段不完整，本批数据未导入") from None
        return result

    def nearby(self, city, location, *, keyword="餐厅", radius=500):
        if not 1 <= radius <= 5000 or len(location) != 2 or not -180 <= location[0] <= 180 or not -90 <= location[1] <= 90:
            raise MapDataError("周边查询半径须为1–5000米且提供有效GCJ-02坐标", code="invalid_input")
        data = self._get("place/around", {"city": city, "location": f"{location[0]:.6f},{location[1]:.6f}",
                                         "keywords": keyword, "radius": radius, "sortrule": "distance", "offset": 25, "page": 1, "extensions": "all"})
        return self._parse_pois(data)

    def details(self, poi_id):
        """POI 2.0 offers optional business fields, subject to account permission."""
        data = self._get("place/detail", {"id": poi_id.removeprefix("amap:"), "show_fields": "business,navi"}, version="v5")
        pois = self._parse_pois(data)
        if len(pois) != 1 or pois[0].id != "amap:" + poi_id.removeprefix("amap:"):
            raise MapDataError("地点详情不存在或ID不匹配")
        business = data["pois"][0].get("business") or {}
        hours = business.get("opentime_week") if isinstance(business, dict) else None
        if isinstance(hours, str) and hours.strip():
            pois[0].opening_hours_text = hours
        today_hours = business.get("opentime_today") if isinstance(business, dict) else None
        if isinstance(today_hours, str) and today_hours.strip():
            pois[0].opening_hours_today_text = today_hours.strip()
        pois[0].details_observed_at = datetime.now(ZoneInfo("Asia/Shanghai"))
        alias = business.get("alias") if isinstance(business, dict) else None
        if isinstance(alias, str) and alias.strip():
            import re
            pois[0].aliases = [a.strip() for a in re.split(r"[;,；，]", alias) if a.strip()]
        navi = data["pois"][0].get("navi") or {}
        for field, key in (("entrance_location", "entr_location"), ("exit_location", "exit_location")):
            value = navi.get(key) if isinstance(navi, dict) else None
            if isinstance(value, str) and value:
                try:
                    point = tuple(map(float, value.split(",")))
                    if len(point) == 2 and -180 <= point[0] <= 180 and -90 <= point[1] <= 90:
                        setattr(pois[0], field, point)
                except ValueError:
                    pass
        pois[0].sources = [Evidence(url="https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch",
                                   checked_on=datetime.now(ZoneInfo("Asia/Shanghai")).date(),
                                   note="高德POI 2.0详情；保留营业原文，不从人均消费推断门票")]
        if pois[0].reference_cost_cny is not None:
            pois[0].reference_cost_source = Evidence(
                url="https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch",
                checked_on=pois[0].reference_cost_observed_at.date(),
                note="高德餐饮POI 2.0 business.cost参考人均消费，非门票、非确定账单")
        return pois[0]

    def walking_route(self, origin: Poi, destination: Poi):
        return self.route(origin, destination, mode="walking")

    def route(self, origin: Poi, destination: Poi, *, mode="walking", service_date=None, departure_time=None, quick=False):
        if mode not in {"walking", "driving", "transit"}:
            raise MapDataError("支持步行、驾车、公交地铁；铁路时刻表需另接铁路官方服务")
        if any(p.coordinate_system != "GCJ-02" or p.longitude is None or p.latitude is None for p in (origin, destination)):
            raise MapDataError("路线查询需要起终点的 GCJ-02 经纬度，请先核实地点")
        if origin.id == destination.id:
            raise MapDataError("起终点不能相同")
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        travel_day = date.fromisoformat(service_date) if isinstance(service_date, str) else service_date or today
        origin_point = origin.exit_location or origin.entrance_location or (origin.longitude, origin.latitude)
        destination_point = destination.entrance_location or (destination.longitude, destination.latitude)
        params = {"origin": f"{origin_point[0]:.6f},{origin_point[1]:.6f}",
                  "destination": f"{destination_point[0]:.6f},{destination_point[1]:.6f}"}
        if mode == "transit":
            if not origin.city or not destination.city:
                raise MapDataError("公交路线还需要起终点所属城市")
            params.update(city="佛山" if origin.city == "顺德" else origin.city,
                          cityd="佛山" if destination.city == "顺德" else destination.city,
                          extensions="all", strategy=0)
            if service_date is not None or departure_time is not None:
                params["date"] = travel_day.isoformat()
            if departure_time is not None:
                if datetime.strptime(departure_time, "%H:%M").strftime("%H:%M") != departure_time:
                    raise MapDataError("出发时间须为HH:mm")
                params["time"] = departure_time
        elif departure_time is not None:
            raise MapDataError("当前步行/驾车接口只提供查询时的路网估算，不支持指定未来实时路况")
        if mode == "driving":
            params["extensions"] = "all"
        data = self._get("direction/transit/integrated" if mode == "transit" else "direction/" + mode, params, quick=quick)
        try:
            paths = data["route"]["transits" if mode == "transit" else "paths"]
            if not isinstance(paths, list):
                raise ValueError("路线集合格式无效")
            if not paths:
                raise MapDataError("供应商未返回该条件下的路线，未证明其他方式或时间不可达", code="no_route")
            path = paths[0]
            taxi = data["route"].get("taxi_cost") if mode == "driving" else None
            try:
                taxi = float(taxi) if taxi is not None else None
                if taxi is not None and (not isfinite(taxi) or taxi <= 0):
                    taxi = None
            except (TypeError, ValueError):
                taxi = None
            if path.get("duration") in (None, "", []):
                raise MapDataError("缺少交通耗时，无法验证该路段时序；不表示已确认不可达", code="route_duration_missing")
            seconds = float(path["duration"])
            if seconds <= 0:
                raise ValueError("无效耗时")
            duration = ceil(seconds / 60)
            distance = int(path["distance"]) if path.get("distance") not in (None, "", []) else None
            walking = duration if mode == "walking" else None
            cost = 0 if mode == "walking" else None
            if mode == "transit":
                if isinstance(path.get("segments"), list) and path["segments"]:
                    walk_parts = [segment.get("walking") for segment in path["segments"]]
                    # [] is an explicitly empty walking leg in this API.
                    if all(part == [] or isinstance(part, dict) and "duration" in part for part in walk_parts):
                        walking = ceil(sum(float(part["duration"]) for part in walk_parts if isinstance(part, dict)) / 60)
                if path.get("cost") not in (None, "", []):
                    cost = float(path["cost"])
            return Route(from_poi_id=origin.id, to_poi_id=destination.id, mode=mode,
                         duration_minutes=duration, walking_minutes=walking, distance_meters=distance,
                         cost_cny=cost, taxi_cost_per_vehicle_cny=taxi, quality="estimated", valid_from=today, valid_until=today,
                         provider="amap", observed_at=datetime.now(ZoneInfo("Asia/Shanghai")), service_date=travel_day,
                         departure_time=departure_time,
                         alternatives=[self._route_option(p, mode, index) for index, p in enumerate(paths[:5])],
                         origin_location_used=origin_point, destination_location_used=destination_point,
                         entrance_coordinates_used=bool(origin.exit_location or origin.entrance_location or destination.entrance_location),
                         sources=[Evidence(url=ROUTE_DOC, checked_on=today, note="高德路线查询返回的首个方案；秒向上取整为分钟，属于路网预测")],
                         notes="实时查询到的供应商预测，不是实测保证。驾车费用不将整车收费换算为人均；未知费用、步行保持null。")
        except MapDataError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, OverflowError, AttributeError):
            raise MapDataError("地图路线响应字段无效，本批数据未导入", code="invalid_route") from None

    @staticmethod
    def _route_option(path, mode, index):
        segments = []
        if mode == "transit":
            for item in path.get("segments") or []:
                walk = item.get("walking")
                if isinstance(walk, dict):
                    segments.append(TravelSegment(kind="walking", duration_seconds=float(walk["duration"]) if "duration" in walk else None,
                                                 distance_meters=int(walk["distance"]) if walk.get("distance") not in (None, "", []) else None))
                elif walk != []:
                    segments.append(TravelSegment(kind="unknown"))
                bus = item.get("bus") or {}
                lines = bus.get("buslines") if isinstance(bus, dict) else None
                rail = item.get("railway")
                if lines:
                    names = [{"name": line.get("name"), "id": line.get("id"),
                              "departure_stop": (line.get("departure_stop") or {}).get("name"),
                              "arrival_stop": (line.get("arrival_stop") or {}).get("name"),
                              "start_time": line.get("start_time"), "end_time": line.get("end_time")} for line in lines]
                    names = [{key: value if isinstance(value, str) else None for key, value in line.items()} for line in names]
                    seconds = float(lines[0]["duration"]) if lines[0].get("duration") not in (None, "", []) else None
                    segments.append(TravelSegment(kind="transit", duration_seconds=seconds, lines=names))
                elif isinstance(rail, dict) and any(isinstance(rail.get(k), str) and rail[k].strip() for k in ("name", "id")):
                    segments.append(TravelSegment(kind="rail", lines=[{
                        k: rail.get(k) if isinstance(rail.get(k), str) else None for k in ("name", "id")}]))
        else:
            segments = [TravelSegment(kind=mode, duration_seconds=float(path["duration"]),
                                      distance_meters=int(path["distance"]) if path.get("distance") not in (None, "", []) else None)]
        known_walk = mode != "driving" and bool(segments) and all(s.kind != "unknown" and (s.kind != "walking" or s.duration_seconds is not None) for s in segments)
        current, longest, total = 0.0, 0.0, 0.0
        for segment in segments:
            if segment.kind == "walking":
                current += segment.duration_seconds or 0
                total += segment.duration_seconds or 0
                longest = max(current, longest)
            elif segment.kind in {"transit", "rail", "driving"}:
                current = 0
        cost = float(path["cost"]) if mode == "transit" and path.get("cost") not in (None, "", []) else 0 if mode == "walking" else None
        return RouteOption(provider_index=index, duration_minutes=ceil(float(path["duration"]) / 60),
                           distance_meters=int(path["distance"]) if path.get("distance") not in (None, "", []) else None,
                           walking_minutes=ceil(total / 60) if known_walk else None,
                           max_continuous_walking_minutes=ceil(longest / 60) if known_walk else None,
                           cost_cny=cost, segments=segments)
