#!/usr/bin/env python3
"""Run with backend/.venv/bin/python scripts/catalog.py --help from repo root."""
import argparse
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description="A 模块：本地数据导入、查询和可选地图采集")
    parser.add_argument("--database", help="数据库路径，默认沿用 TRAVEL_COUNCIL_DB_PATH 或项目数据库")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("import", help="原子导入 JSON；同 ID 更新")
    load.add_argument("file", type=Path)
    query = commands.add_parser("list", help="按城市查询地点")
    query.add_argument("--city")
    query.add_argument("--province")
    query.add_argument("--category")
    query.add_argument("--keyword")
    query.add_argument("--limit", type=int, default=100)
    query.add_argument("--offset", type=int, default=0)
    commands.add_parser("coverage", help="查询实际记录数量和覆盖情况")
    official = commands.add_parser("sync-official", help="下载文化和旅游部公开景区名录并导入")
    official.add_argument("--from-cache", type=Path, help="离线复核已下载的页面和JS文件")
    official.add_argument("--output-dir", type=Path, default=ROOT / "backend/data/catalog")
    search = commands.add_parser("amap-search", help="使用本机Key分页查询地点；单查询最多200条")
    search.add_argument("--city", required=True)
    search.add_argument("--keyword", required=True)
    search.add_argument("--max-pages", type=int, default=8)
    sync = commands.add_parser("sync-city", help="分景点/博物馆/公园/餐饮/住宿/地铁六类采集")
    sync.add_argument("--city", required=True)
    sync.add_argument("--categories", default="attraction,museum,park,meal,hotel,transport")
    sync.add_argument("--max-pages", type=int, default=8)
    detail = commands.add_parser("enrich", help="将人工核对过的高德ID详情补到已有地点")
    detail.add_argument("--poi-id", required=True)
    detail.add_argument("--amap-id", required=True)
    route = commands.add_parser("amap-walk", help="查询并保存两个已有坐标地点之间的步行预测")
    route.add_argument("--from-id", required=True)
    route.add_argument("--to-id", required=True)
    route = commands.add_parser("amap-route", help="查询有时效缓存的步行/公交/驾车路线")
    route.add_argument("--from-id", required=True)
    route.add_argument("--to-id", required=True)
    route.add_argument("--mode", choices=["walking", "transit", "driving"], default="transit")
    route.add_argument("--date", help="公交出发日期 YYYY-MM-DD")
    route.add_argument("--time", help="公交出发时间 HH:mm，参与缓存核对")
    route.add_argument("--refresh", action="store_true")
    matrix = commands.add_parser("route-matrix", help="按行程相邻节点查询，避免全量平方级采集")
    matrix.add_argument("--ids", required=True, help="逗号分隔的2–10个地点ID")
    matrix.add_argument("--modes", default="transit")
    matrix.add_argument("--all-pairs", action="store_true")
    check = commands.add_parser("map-check", help="用一次真实地点请求验证本机Key；不保存查询结果")
    check.add_argument("--city", default="广州")
    args = parser.parse_args()
    # Configure before importing the app's legacy singleton.
    if args.database:
        os.environ["TRAVEL_COUNCIL_DB_PATH"] = args.database
    from dotenv import load_dotenv
    load_dotenv(ROOT / "backend/.env", override=False)
    from app.repositories import sqlite_repository
    from app.repositories.catalog_repository import CatalogRepository
    from app.schemas.catalog import CatalogImport
    from app.services.amap_catalog import AmapCatalogClient
    from app.services.map_data_service import MapDataService
    catalog = CatalogRepository(sqlite_repository)
    try:
        if args.command == "import":
            opener = gzip.open if args.file.suffix == ".gz" else open
            with opener(args.file, "rb") as file:
                raw = file.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                raise ValueError("导入文件解压后超过32MiB限制")
            data = CatalogImport.model_validate_json(raw)
            output = catalog.import_catalog(data)
        elif args.command == "list":
            output = [p.model_dump(mode="json") for p in catalog.list_pois(args.city, province=args.province,
                      category=args.category, keyword=args.keyword, limit=args.limit, offset=args.offset)]
        elif args.command == "coverage":
            output = catalog.coverage()
        elif args.command == "sync-official":
            from app.services.official_catalog import MctCatalogClient, parse_mct
            if args.from_cache:
                page = (args.from_cache / "mct-5a.html").read_text()
                scripts = {"https://sjfw.mct.gov.cn/_nuxt/" + p.name: p.read_text() for p in args.from_cache.glob("*.js")}
                data, manifest = parse_mct(page, scripts)
            else:
                data, manifest = MctCatalogClient().acquire()
            raw = data.model_dump_json().encode()
            args.output_dir.mkdir(parents=True, exist_ok=True)
            compressed = gzip.compress(raw, mtime=0)
            manifest.update(catalog_sha256=sha256(raw).hexdigest(), catalog_gzip_bytes=len(compressed))
            (args.output_dir / "official_mct.json.gz").write_bytes(compressed)
            (args.output_dir / "official_mct.manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            output = {**catalog.import_catalog(data, preserve_enrichment=True), "manifest": manifest}
        else:
            service = MapDataService(sqlite_repository)
            if args.command == "amap-search":
                output = service.search_and_store(args.city, args.keyword, max_pages=args.max_pages)
            elif args.command == "sync-city":
                output = service.refresh_city(args.city, categories=args.categories.split(","), max_pages=args.max_pages)
            elif args.command == "enrich":
                output = service.enrich_poi(args.poi_id, args.amap_id).model_dump(mode="json")
            elif args.command == "route-matrix":
                output = [r.model_dump(mode="json") for r in service.route_matrix(args.ids.split(","), modes=args.modes.split(","), all_pairs=args.all_pairs)]
            elif args.command == "map-check":
                client = AmapCatalogClient(os.getenv("AMAP_WEB_SERVICE_KEY"))
                output = {"ok": True, "results": len(client.search_pois(args.city, "博物馆", max_pages=1)), "requests": client.request_count}
            else:
                output = service.route(args.from_id, args.to_id, mode=getattr(args, "mode", "walking"),
                                       service_date=getattr(args, "date", None), departure_time=getattr(args, "time", None),
                                       refresh=getattr(args, "refresh", False)).model_dump(mode="json")
        print(json.dumps(output, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        # Pydantic errors may contain user input; local CLI only, never web logs.
        parser.exit(1, f"操作失败：{error}\n")
    finally:
        sqlite_repository.connection.close()


if __name__ == "__main__":
    main()
