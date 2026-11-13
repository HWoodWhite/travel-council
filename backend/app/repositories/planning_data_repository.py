"""A-owned cache, reviewed entity links and immutable run evidence. No network."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import time
from uuid import uuid4


class PlanningDataRepository:
    def __init__(self, repository):
        self.repository = repository

    def canonical_id(self, poi_id):
        seen = set()
        with self.repository.lock:
            while poi_id not in seen:
                seen.add(poi_id)
                row = self.repository.connection.execute("SELECT canonical_id FROM poi_aliases WHERE alias_id=?", (poi_id,)).fetchone()
                if row is None:
                    return poi_id
                poi_id = row[0]
        raise ValueError("地点关联出现循环")

    def link(self, alias_id, canonical_id, *, review_note="维护人员显式核对地点ID，或相同供应商ID", source_url="https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch"):
        if alias_id == canonical_id:
            return
        with self.repository.write_transaction() as connection:
            target = self.canonical_id(canonical_id)
            if target == alias_id:
                raise ValueError("地点关联不能形成循环")
            target_row = connection.execute("SELECT payload FROM catalog_pois WHERE id=?", (target,)).fetchone()
            if target_row is None:
                raise ValueError("规范地点不存在")
            alias_row = connection.execute("SELECT payload FROM catalog_pois WHERE id=?", (alias_id,)).fetchone()
            if alias_row:
                a, b = json.loads(alias_row[0]), json.loads(target_row[0])
                for field in ("city", "province"):
                    if a.get(field) and b.get(field) and a[field] != b[field]:
                        raise ValueError("关联地点地区不一致，需人工复核")
            existing = connection.execute("SELECT canonical_id FROM poi_aliases WHERE alias_id=?", (alias_id,)).fetchone()
            if existing and self.canonical_id(existing[0]) != target:
                raise ValueError("已有匹配关系不同，需人工复核，未覆盖")
            connection.execute("INSERT INTO poi_aliases VALUES (?,?,?,?,?) ON CONFLICT(alias_id) DO NOTHING",
                               (alias_id, target, datetime.now(timezone.utc).isoformat(), review_note, source_url))
            if alias_row:
                from ..schemas.catalog import Poi
                canonical = Poi.model_validate_json(target_row[0])
                alternative = Poi.model_validate_json(alias_row[0])
                names = list(dict.fromkeys(canonical.aliases + alternative.aliases + [alternative.name]))
                canonical.aliases = [name for name in names if name != canonical.name]
                connection.execute("UPDATE catalog_pois SET payload=?,updated_at=? WHERE id=?",
                                   (canonical.model_dump_json(), datetime.now(timezone.utc).isoformat(), target))

    def cache_get(self, key):
        with self.repository.lock:
            row = self.repository.connection.execute("SELECT payload,expires_at FROM acquisition_cache WHERE cache_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row and row[1] > time.time() else None

    def cache_put(self, key, payload, ttl):
        if ttl <= 0:
            raise ValueError("缓存期限须大于0")
        with self.repository.write_transaction() as connection:
            connection.execute("INSERT INTO acquisition_cache VALUES (?,?,?) ON CONFLICT(cache_key) DO UPDATE SET "
                               "payload=excluded.payload,expires_at=excluded.expires_at",
                               (key, json.dumps(payload, ensure_ascii=False), time.time() + ttl))

    @staticmethod
    def request_hash(payload):
        return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def find_bundle(self, trip_id, run_id, request_hash):
        with self.repository.lock:
            row = self.repository.connection.execute("SELECT payload FROM planning_data_bundles WHERE trip_id=? AND run_id=? AND request_hash=?",
                                                      (trip_id, run_id, request_hash)).fetchone()
        return json.loads(row[0]) if row else None

    def save_bundle(self, trip_id, run_id, request_hash, payload):
        """First writer wins; immutable and scoped to an existing frozen task."""
        with self.repository.write_transaction() as connection:
            if connection.execute("SELECT 1 FROM planning_input_snapshots WHERE trip_id=? AND run_id=?", (trip_id, run_id)).fetchone() is None:
                raise ValueError("任务快照不存在，不能绑定外部证据")
            old = self.find_bundle(trip_id, run_id, request_hash)
            if old:
                return old
            result = {**payload, "bundle_id": str(uuid4()), "trip_id": trip_id, "run_id": run_id}
            connection.execute("INSERT INTO planning_data_bundles VALUES (?,?,?,?,?,?)",
                               (result["bundle_id"], trip_id, run_id, request_hash,
                                json.dumps(result, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))
            return result
