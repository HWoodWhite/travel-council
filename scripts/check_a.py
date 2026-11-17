#!/usr/bin/env python3
"""Reproducible A data checks; offline by default, with an isolated database.

Run: backend/.venv/bin/python scripts/check_a.py --help
"""
import argparse
from datetime import datetime
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
CATEGORIES = ("attraction", "museum", "park", "meal", "hotel", "transport")


def map_coverage(repository):
    """Only provider-backed rows; official names alone are not map coverage."""
    with repository.lock:
        rows = repository.connection.execute(
            "SELECT city, category, count(*) FROM catalog_pois "
            "WHERE json_extract(payload, '$.provider')='amap' "
            "GROUP BY city, category ORDER BY city, category"
        ).fetchall()
    result = {}
    for city, category, count in rows:
        result.setdefault(city, {})[category] = count
    return result


def main():
    parser = argparse.ArgumentParser(description="A数据验收：官方快照、重复导入、重启读取及可选三城真实采集")
    parser.add_argument("--database", type=Path, default=ROOT / ".cache/a-check.db",
                        help="默认独立验收库；不会使用backend/.env中的数据库路径")
    parser.add_argument("--report", type=Path, default=ROOT / ".cache/a-check-report.json")
    parser.add_argument("--online", action="store_true", help="显式启用高德真实请求，消耗本机账号配额")
    parser.add_argument("--cities", nargs="+", default=["广州", "佛山", "顺德"])
    parser.add_argument("--max-pages", type=int, default=1, choices=range(1, 9))
    args = parser.parse_args()
    cities = list(dict.fromkeys(city.strip() for city in args.cities))
    if not all(cities):
        parser.error("城市不能为空")
    request_bound = len(cities) * len(CATEGORIES) * args.max_pages
    if args.online and request_bound > 50:
        parser.error("本批采集的请求上限超过50；请减少城市或每类页数")
    database = args.database.expanduser().resolve()
    report_path = args.report.expanduser().resolve()
    if database == report_path or report_path.name.startswith(".env"):
        parser.error("报告路径不能覆盖数据库或环境配置")

    # Configure before importing the project's repository singleton.
    from dotenv import load_dotenv
    load_dotenv(ROOT / "backend/.env", override=False)
    os.environ["TRAVEL_COUNCIL_DB_PATH"] = str(database)
    from app.repositories import sqlite_repository
    from app.repositories.catalog_repository import CatalogRepository
    from app.repositories.sqlite_repository import SQLiteRepository
    from app.schemas.catalog import CatalogImport
    from app.services.amap_catalog import AmapCatalogClient
    from app.services.map_data_service import MapDataService

    repository = sqlite_repository
    report = {"checked_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
              "database": str(database), "online": args.online, "checks": [],
              "city_batches": [], "external_requests": 0, "exhaustive": False}

    def record(name, result):
        report["checks"].append({"name": name, "ok": True, "result": result})

    client = None
    try:
        with gzip.open(ROOT / "backend/data/catalog/official_mct.json.gz", "rb") as source:
            raw = source.read(32 * 1024 * 1024 + 1)
        manifest = json.loads((ROOT / "backend/data/catalog/official_mct.manifest.json").read_text())
        if len(raw) > 32 * 1024 * 1024 or sha256(raw).hexdigest() != manifest["catalog_sha256"]:
            raise ValueError("官方快照哈希不匹配或文件超限，停止导入")
        official = CatalogImport.model_validate_json(raw)
        record("官方快照完整性", {"pois": len(official.pois), "sha256_matches": True})
        catalog = CatalogRepository(repository)
        record("官方目录导入", catalog.import_catalog(official, preserve_enrichment=True))
        seed = CatalogImport.model_validate_json((ROOT / "backend/data/catalog/guangfo_seed.json").read_text())
        # Initial seed loading must not erase reviewed/enriched existing rows.
        missing = CatalogImport(pois=[p for p in seed.pois if catalog.get_poi(p.id) is None],
                                routes=[r for r in seed.routes if not catalog.get_routes(r.from_poi_id, r.to_poi_id, r.mode)])
        record("缺失细化样本初始化", catalog.import_catalog(missing))
        identity_updates = []
        for curated in seed.pois:
            if not curated.aliases or not curated.address:
                continue
            existing = catalog.get_poi(curated.id)
            address = existing.address or curated.address
            if existing.longitude is None and curated.address.replace(curated.district or "", "", 1).startswith(address):
                address = curated.address
            updated = existing.model_copy(update={
                "aliases": list(dict.fromkeys(existing.aliases + curated.aliases)),
                "address": address,
                "district": existing.district or curated.district,
                "sources": existing.sources + [source for source in curated.sources if source not in existing.sources],
            })
            if updated != existing:
                identity_updates.append(updated)
        if identity_updates:
            catalog.import_catalog(CatalogImport(pois=identity_updates))
        before = catalog.coverage()
        catalog.import_catalog(official, preserve_enrichment=True)
        after = catalog.coverage()
        if before != after:
            raise ValueError("重复导入后覆盖数量发生变化")
        record("重复导入不增记录", {"before": before["pois"], "after": after["pois"]})
        places = catalog.list_pois(province="广东", keyword="丹霞")
        if not places or not any(p.scenic_grade == "5A" for p in places):
            raise ValueError("官方景区筛选没有返回预期样本")
        record("官方景区筛选", [{"name": p.name, "scenic_grade": p.scenic_grade} for p in places])

        if args.online:
            # The advertised batch limit includes retries, not just successful pages.
            client = AmapCatalogClient(os.getenv("AMAP_WEB_SERVICE_KEY"), max_requests=request_bound)
            service = MapDataService(repository, client)
            for city in cities:
                request_start = client.request_count
                result = service.refresh_city(city, categories=list(CATEGORIES), max_pages=args.max_pages)
                report["city_batches"].append({**result, "requests": client.request_count - request_start})
                if result["pois"] == 0:
                    raise ValueError("城市采集没有返回地点：" + city)
            record("六类城市采集", {"cities": cities, "max_pages_per_keyword": args.max_pages,
                                  "request_upper_bound": request_bound})

        report["coverage"] = catalog.coverage()
        report["map_categories_by_city"] = map_coverage(repository)
        repository.connection.close()
        repository = SQLiteRepository(database)
        reopened = CatalogRepository(repository)
        if reopened.coverage() != report["coverage"]:
            raise ValueError("重新连接后的数据覆盖不一致")
        record("关闭连接后重新读取", {"pois": reopened.coverage()["pois"], "routes": reopened.coverage()["routes"]})
        report["ok"] = True
    except (ValueError, OSError) as error:
        report["ok"] = False
        report["error"] = str(error)
        report["checks"].append({"name": "验收中断", "ok": False})
    finally:
        repository.connection.close()
        report["external_requests"] = client.request_count if client else 0
        report["finished_at"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
