"""Atomic catalog imports and bounded, indexed queries. No HTTP or AI calls."""
from datetime import datetime, timezone

from ..schemas.catalog import CatalogImport, Poi, Route, normalize_province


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
                        fields = ("address", "longitude", "latitude", "coordinate_system", "opening", "opening_hours_text",
                                  "ticket_cny", "walking_minutes", "suggested_minutes", "adcode", "district", "category", "tags")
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
            for route in data.routes:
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
        sql, args = "SELECT payload FROM catalog_pois", []
        conditions = []
        for column, value in (("city", city), ("province", province), ("category", category)):
            if value is not None:
                conditions.append(column + "=?")
                args.append(value.strip())
        if keyword:
            # Match names only, rather than notes/source URLs. Escape LIKE syntax.
            conditions.append("json_extract(payload, '$.name') LIKE ? ESCAPE '\\'")
            args.append("%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        with self.repository.lock:
            rows = self.repository.connection.execute(sql + " ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
        return [Poi.model_validate_json(row[0]) for row in rows]

    def get_poi(self, poi_id):
        with self.repository.lock:
            row = self.repository.connection.execute("SELECT payload FROM catalog_pois WHERE id=?", (poi_id,)).fetchone()
        return Poi.model_validate_json(row[0]) if row else None

    def get_routes(self, from_poi_id, to_poi_id, mode=None):
        sql = "SELECT payload FROM catalog_routes WHERE from_poi_id=? AND to_poi_id=?"
        args = [from_poi_id, to_poi_id]
        if mode is not None:
            sql += " AND mode=?"
            args.append(mode)
        with self.repository.lock:
            rows = self.repository.connection.execute(sql + " ORDER BY mode", args).fetchall()
        return [Route.model_validate_json(row[0]) for row in rows]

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
