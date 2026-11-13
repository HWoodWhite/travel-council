"""Additive, transactional upgrades for A's data and C's existing aggregate.

Never deletes legacy data. Do not use executescript inside these transactions:
sqlite3.executescript commits a pending transaction before executing its SQL.
"""
from datetime import datetime, timezone


def _catalog(connection):
    connection.execute("CREATE TABLE IF NOT EXISTS trip_business_state "
                       "(trip_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(trip_business_state)")}
    if "revision" not in columns:
        connection.execute("ALTER TABLE trip_business_state ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
    connection.execute("CREATE TABLE catalog_pois (id TEXT PRIMARY KEY, city TEXT NOT NULL, "
                       "payload TEXT NOT NULL, updated_at TEXT NOT NULL)")
    connection.execute("CREATE INDEX idx_catalog_city ON catalog_pois(city, id)")
    connection.execute("CREATE TABLE catalog_routes (from_poi_id TEXT NOT NULL, to_poi_id TEXT NOT NULL, "
                       "mode TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL, "
                       "PRIMARY KEY(from_poi_id, to_poi_id, mode))")


def _snapshots(connection):
    connection.execute("CREATE TABLE planning_input_snapshots (trip_id TEXT NOT NULL, run_id TEXT NOT NULL, "
                       "request_id TEXT NOT NULL, payload TEXT NOT NULL, "
                       "PRIMARY KEY(trip_id, run_id), UNIQUE(trip_id, request_id))")


def _catalog_search(connection):
    import json
    connection.execute("ALTER TABLE catalog_pois ADD COLUMN province TEXT")
    connection.execute("ALTER TABLE catalog_pois ADD COLUMN category TEXT NOT NULL DEFAULT 'other'")
    for poi_id, payload in connection.execute("SELECT id, payload FROM catalog_pois").fetchall():
        data = json.loads(payload)
        connection.execute("UPDATE catalog_pois SET province=?, category=? WHERE id=?",
                           (data.get("province"), data.get("category", "other"), poi_id))
    connection.execute("CREATE INDEX idx_catalog_province ON catalog_pois(province, category, id)")
    connection.execute("CREATE INDEX idx_catalog_category ON catalog_pois(category, id)")


def _province_labels(connection):
    import json
    from ..schemas.catalog import normalize_province
    for poi_id, payload, province in connection.execute("SELECT id, payload, province FROM catalog_pois").fetchall():
        data = json.loads(payload)
        normalized = normalize_province(data.get("province"))
        if normalized != province or normalized != data.get("province"):
            data["province"] = normalized
            connection.execute("UPDATE catalog_pois SET province=?, payload=? WHERE id=?",
                               (normalized, json.dumps(data, ensure_ascii=False), poi_id))


def _planning_data(connection):
    connection.execute("CREATE TABLE poi_aliases (alias_id TEXT PRIMARY KEY, canonical_id TEXT NOT NULL, "
                       "checked_at TEXT NOT NULL, review_note TEXT NOT NULL, source_url TEXT NOT NULL)")
    connection.execute("CREATE INDEX idx_poi_alias_canonical ON poi_aliases(canonical_id)")
    connection.execute("CREATE TABLE acquisition_cache (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                       "expires_at REAL NOT NULL)")
    connection.execute("CREATE TABLE map_usage (id TEXT PRIMARY KEY, family TEXT NOT NULL, endpoint TEXT NOT NULL, "
                       "reserved_at REAL NOT NULL, outcome TEXT NOT NULL)")
    connection.execute("CREATE INDEX idx_map_usage_time ON map_usage(family,reserved_at)")
    connection.execute("CREATE TABLE map_rate_slot (scope TEXT PRIMARY KEY, reserved_at REAL NOT NULL)")
    connection.execute("CREATE TABLE planning_data_bundles (id TEXT PRIMARY KEY, trip_id TEXT NOT NULL, "
                       "run_id TEXT NOT NULL, request_hash TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, "
                       "UNIQUE(trip_id,run_id,request_hash))")


MIGRATIONS = ((1, _catalog), (2, _snapshots), (3, _catalog_search), (4, _province_labels), (5, _planning_data))


def apply_migrations(repository):
    """One transaction covers metadata and every pending upgrade; safe to rerun."""
    with repository.write_transaction() as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                           "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        applied = {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
        supported = {version for version, _ in MIGRATIONS}
        if applied - supported:
            raise RuntimeError("数据库版本高于当前代码，请先更新代码；未修改数据库")
        for version, upgrade in MIGRATIONS:
            if version not in applied:
                upgrade(connection)
                connection.execute("INSERT INTO schema_migrations VALUES (?, ?)",
                                   (version, datetime.now(timezone.utc).isoformat()))
