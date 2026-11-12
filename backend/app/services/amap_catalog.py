"""Opt-in AMap acquisition. No requests happen during app startup/validation.

API keys are read from the environment and never saved in catalog evidence.
"""
from datetime import date, datetime
from math import ceil
import time
from zoneinfo import ZoneInfo

import httpx

from ..schemas.catalog import Evidence, Poi, Route

SEARCH_DOC = "https://lbs.amap.com/api/webservice/guide/api-advanced/search"
ROUTE_DOC = "https://lbs.amap.com/api/webservice/guide/api/direction"


class MapDataError(ValueError):
    pass


class AmapCatalogClient:
    def __init__(self, key, *, transport=None, max_requests=50):
        if not key or not key.strip():
            raise MapDataError("请在本机设置 AMAP_WEB_SERVICE_KEY")
        self._key = key.strip()
        self._transport = transport
        self._max_requests = max_requests
        self.request_count = 0
        self._last_request = 0.0

    def _get(self, path, params, *, version="v3"):
        if self.request_count >= self._max_requests:
            raise MapDataError("本次采集请求预算已用完；请缩小范围或分批查询")
        if self._transport is None:
            time.sleep(max(0, 0.4 - (time.monotonic() - self._last_request)))
        self.request_count += 1
        self._last_request = time.monotonic()
        try:
            with httpx.Client(timeout=httpx.Timeout(10, connect=5), transport=self._transport) as client:
                response = client.get("https://restapi.amap.com/" + version + "/" + path,
                                      params={**params, "key": self._key, "output": "JSON"})
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError):
            # Exception URLs and upstream text may include credentials.
            raise MapDataError("地图请求失败或响应格式错误，请检查网络及服务配置") from None
        if not isinstance(data, dict) or str(data.get("status")) != "1":
            raise MapDataError("地图服务拒绝请求，请检查 Key、权限及配额")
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
                normalized_city = "顺德" if district == "顺德区" else city_name.removesuffix("市")
                typecode = str(item.get("typecode") or "")
                inferred = {"05": "meal", "10": "hotel", "11": "attraction", "15": "transport"}.get(typecode[:2], "other")
                type_name = item.get("type") if isinstance(item.get("type"), str) else ""
                if "博物馆" in type_name:
                    inferred = "museum"
                elif "公园" in type_name:
                    inferred = "park"
                result.append(Poi(
                    id="amap:" + item["id"], name=item["name"], city=normalized_city, category=inferred,
                    province=item.get("pname") if isinstance(item.get("pname"), str) else None,
                    district=district, adcode=item.get("adcode") if isinstance(item.get("adcode"), str) else None,
                    provider="amap", provider_id=item["id"],
                    address=address if isinstance(address, str) and address.strip() else None,
                    longitude=longitude, latitude=latitude, coordinate_system="GCJ-02",
                    sources=[Evidence(url=SEARCH_DOC, checked_on=today, note="高德 POI 关键词查询；不将人均消费字段当作门票")],
                    notes="城市去市后缀；顺德区沿用项目的顺德标签。营业时间、门票和游玩时长需另行核实。",
                ))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise MapDataError("地图地点记录字段不完整，本批数据未导入") from None
        return result

    def details(self, poi_id):
        """POI 2.0 offers optional business fields, subject to account permission."""
        data = self._get("place/detail", {"id": poi_id.removeprefix("amap:"), "show_fields": "business"}, version="v5")
        pois = self._parse_pois(data)
        if len(pois) != 1 or pois[0].id != "amap:" + poi_id.removeprefix("amap:"):
            raise MapDataError("地点详情不存在或ID不匹配")
        business = data["pois"][0].get("business") or {}
        hours = business.get("opentime_week") if isinstance(business, dict) else None
        if isinstance(hours, str) and hours.strip():
            pois[0].opening_hours_text = hours
        pois[0].sources = [Evidence(url="https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch",
                                   checked_on=datetime.now(ZoneInfo("Asia/Shanghai")).date(),
                                   note="高德POI 2.0详情；保留营业原文，不从人均消费推断门票")]
        return pois[0]

    def walking_route(self, origin: Poi, destination: Poi):
        return self.route(origin, destination, mode="walking")

    def route(self, origin: Poi, destination: Poi, *, mode="walking", service_date=None, departure_time=None):
        if mode not in {"walking", "driving", "transit"}:
            raise MapDataError("支持步行、驾车、公交地铁；铁路时刻表需另接铁路官方服务")
        if any(p.coordinate_system != "GCJ-02" or p.longitude is None or p.latitude is None for p in (origin, destination)):
            raise MapDataError("路线查询需要起终点的 GCJ-02 经纬度，请先核实地点")
        if origin.id == destination.id:
            raise MapDataError("起终点不能相同")
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        travel_day = date.fromisoformat(service_date) if isinstance(service_date, str) else service_date or today
        params = {
            "origin": f"{origin.longitude:.6f},{origin.latitude:.6f}",
            "destination": f"{destination.longitude:.6f},{destination.latitude:.6f}",
        }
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
        data = self._get("direction/transit/integrated" if mode == "transit" else "direction/" + mode, params)
        try:
            path = data["route"]["transits" if mode == "transit" else "paths"][0]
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
                         cost_cny=cost, quality="estimated", valid_from=today, valid_until=today,
                         provider="amap", observed_at=datetime.now(ZoneInfo("Asia/Shanghai")), service_date=travel_day,
                         departure_time=departure_time,
                         sources=[Evidence(url=ROUTE_DOC, checked_on=today, note="高德路线查询返回的首个方案；秒向上取整为分钟，属于路网预测")],
                         notes="实时查询到的供应商预测，不是实测保证。驾车费用不将整车收费换算为人均；未知费用、步行保持null。")
        except (KeyError, IndexError, TypeError, ValueError, OverflowError):
            raise MapDataError("地图路线不存在或字段无效，本批数据未导入") from None
