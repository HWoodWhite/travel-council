"""Atomic catalog imports and bounded, indexed queries. No HTTP or AI calls."""
from datetime import datetime, timezone

from ..schemas.catalog import (CHANGBAISHAN_CORE_MCT_ID, CatalogImport, Poi, Route, normalize_province,
                               normalize_city, project_poi_city)


class CatalogRepository:
    def __init__(self, repository):
        self.repository = repository

    def import_catalog(self, data: CatalogImport, *, preserve_enrichment=False):
        # Revalidate even programmatically constructed/mutated model instances.
        data = CatalogImport.model_validate(data.model_dump())
        now = datetime.now(timezone.utc).isoformat()
        with self.repository.write_transaction() as connection:
            for poi in data.pois:
                if preserve_enrichment:
                    if poi.provider != "mct":
                        raise ValueError("保留补全字段的同步模式仅用于官方目录")
                    row = connection.execute("SELECT payload FROM catalog_pois WHERE id=?", (poi.id,)).fetchone()
                    if row:
                        old = Poi.model_validate_json(row[0])
                        fields = ("address", "longitude", "latitude", "coordinate_system", "opening", "date_reviews", "opening_hours_text",
                                  "ticket_cny", "ticket_checked_on", "walking_minutes", "walking_checked_on", "suggested_minutes", "adcode", "district", "category", "tags",
                                  "observed_at", "details_observed_at", "opening_hours_today_text", "provider_typecode", "aliases", "parent_poi_id", "entrance_location", "exit_location",
                                  "reference_cost_cny", "reference_cost_observed_at", "reference_cost_source")
                        changes = {key: getattr(old, key) for key in fields if getattr(old, key) is not None}
                        if old.provider == "amap":
                            changes.update(provider=old.provider, provider_id=old.provider_id, city=old.city)
                        changes["sources"] = old.sources + [s for s in poi.sources if s not in old.sources]
                        poi = poi.model_copy(update=changes)
                connection.execute(
                    "INSERT INTO catalog_pois (id,city,payload,updated_at,province,category) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET city=excluded.city, payload=excluded.payload, "
                    "updated_at=excluded.updated_at, province=excluded.province, category=excluded.category",
                    (poi.id, poi.city or "", poi.model_dump_json(), now, poi.province, poi.category),
                )
            route_keys = set()
            for route in data.routes:
                from .planning_data_repository import PlanningDataRepository
                links = PlanningDataRepository(self.repository)
                route = Route.model_validate({**route.model_dump(),
                    "from_poi_id": links.canonical_id(route.from_poi_id),
                    "to_poi_id": links.canonical_id(route.to_poi_id)})
                key = (route.from_poi_id, route.to_poi_id, route.mode)
                if key in route_keys:
                    raise ValueError("规范地点关联后的路线重复，请先审阅差异")
                route_keys.add(key)
                for endpoint in (route.from_poi_id, route.to_poi_id):
                    if connection.execute("SELECT 1 FROM catalog_pois WHERE id=?", (endpoint,)).fetchone() is None:
                        raise ValueError(f"交通起终点不存在：{endpoint}")
                connection.execute(
                    "INSERT INTO catalog_routes VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(from_poi_id, to_poi_id, mode) DO UPDATE SET "
                    "payload=excluded.payload, updated_at=excluded.updated_at",
                    (route.from_poi_id, route.to_poi_id, route.mode, route.model_dump_json(), now),
                )
        return {"pois": len(data.pois), "routes": len(data.routes)}

    def list_pois(self, city=None, *, province=None, category=None, keyword=None, limit=100, offset=0):
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("limit 须为 1–200，offset 须非负")
        province = normalize_province(province)
        city = normalize_city(city) if city is not None else None
        sql, args = "SELECT payload FROM catalog_pois", []
        conditions = []
        for column, value in (("province", province), ("category", category)):
            if value is not None:
                conditions.append(column + "=?")
                args.append(value.strip())
        if city is not None:
            matches = ["city IN (?, ?)"]
            args.extend((city, city + "市"))
            if city == "长白山":
                matches.append("(id=? AND province='吉林')")
                args.append(CHANGBAISHAN_CORE_MCT_ID)
                matches.append("(category='meal' AND province='吉林' AND json_extract(payload, '$.destination_scope')='长白山')")
            elif city == "延吉":
                matches.append("(city='延边朝鲜族自治州' AND province='吉林' AND "
                               "((id LIKE 'mct:%' AND json_extract(payload, '$.name') LIKE '%延吉市%') OR "
                               "(json_extract(payload, '$.provider')='amap' AND json_extract(payload, '$.district')='延吉市')))")
            elif city == "西双版纳":
                matches.extend(("city IN ('西双版纳傣族自治州','西双版纳州')",
                                "(city='' AND province='云南' AND id LIKE 'mct:%' "
                                "AND json_extract(payload, '$.name') LIKE '西双版纳%')"))
            conditions.append("(" + " OR ".join(matches) + ")")
        if keyword:
            # Match names only, rather than notes/source URLs. Escape LIKE syntax.
            conditions.append("(json_extract(payload, '$.name') LIKE ? ESCAPE '\\' OR "
                              "EXISTS (SELECT 1 FROM json_each(payload,'$.aliases') WHERE value LIKE ? ESCAPE '\\'))")
            term = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args.extend([term, term])
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        with self.repository.lock:
            rows = self.repository.connection.execute(sql + " ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
        records = [Poi.model_validate_json(row[0]) for row in rows]
        return records if city is None else [match for poi in records if (match := project_poi_city(poi, city)) is not None]

    def get_poi(self, poi_id):
        from .planning_data_repository import PlanningDataRepository
        poi_id = PlanningDataRepository(self.repository).canonical_id(poi_id)
        with self.repository.lock:
            row = self.repository.connection.execute("SELECT payload FROM catalog_pois WHERE id=?", (poi_id,)).fetchone()
        return Poi.model_validate_json(row[0]) if row else None

    def get_routes(self, from_poi_id, to_poi_id, mode=None):
        from .planning_data_repository import PlanningDataRepository
        links = PlanningDataRepository(self.repository)
        from_poi_id, to_poi_id = links.canonical_id(from_poi_id), links.canonical_id(to_poi_id)
        # Keep old route rows readable when an entity is linked after acquisition.
        with self.repository.lock:
            aliases = [row[0] for row in self.repository.connection.execute("SELECT alias_id FROM poi_aliases")]
        origins = [from_poi_id] + [a for a in aliases if links.canonical_id(a) == from_poi_id]
        destinations = [to_poi_id] + [a for a in aliases if links.canonical_id(a) == to_poi_id]
        sql = ("SELECT payload,updated_at FROM catalog_routes WHERE from_poi_id IN (" + ",".join("?" for _ in origins) +
               ") AND to_poi_id IN (" + ",".join("?" for _ in destinations) + ")")
        args = origins + destinations
        if mode is not None:
            sql += " AND mode=?"
            args.append(mode)
        with self.repository.lock:
            rows = self.repository.connection.execute(sql + " ORDER BY updated_at", args).fetchall()
        # The cache keeps the most recently stored observation per mode.
        routes = {}
        for row in rows:
            route = Route.model_validate_json(row[0])
            routes[route.mode] = route.model_copy(update={"from_poi_id": from_poi_id, "to_poi_id": to_poi_id})
        return [routes[key] for key in sorted(routes)]

    def coverage(self):
        with self.repository.lock:
            connection = self.repository.connection
            total = connection.execute("SELECT count(*) FROM catalog_pois").fetchone()[0]
            regions = connection.execute("SELECT province, count(*) FROM catalog_pois "
                                         "GROUP BY province ORDER BY province").fetchall()
            routes = connection.execute("SELECT count(*) FROM catalog_routes").fetchone()[0]
            coordinate_count = connection.execute("SELECT count(*) FROM catalog_pois "
                                                  "WHERE json_extract(payload,'$.longitude') IS NOT NULL").fetchone()[0]
            located = connection.execute("SELECT count(*) FROM catalog_pois WHERE city!=''").fetchone()[0]
        return {"pois": total, "routes": routes, "with_coordinates": coordinate_count, "with_city": located,
                "provinces": {row[0] or "未标注": row[1] for row in regions}}
