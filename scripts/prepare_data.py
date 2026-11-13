#!/usr/bin/env python3
"""A's preparation/maintenance CLI; credentials stay in backend/.env."""
import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description="A通用供数、实体匹配、营业日期复核和用量检查")
    parser.add_argument("--database", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("request", type=Path)
    prepare.add_argument("--online", action="store_true", help="显式允许高德请求，受本次/每日/月预算限制")
    prepare.add_argument("--trip-id")
    prepare.add_argument("--run-id")
    prepare.add_argument("--output", type=Path)
    commands.add_parser("usage")
    commands.add_parser("schema", help="从当前Python模型导出供数JSON Schema，不联网、不打开数据库")
    link = commands.add_parser("link", help="维护人员已核对相同场馆后建立别名关系，不删除原记录")
    link.add_argument("--alias", required=True)
    link.add_argument("--canonical", required=True)
    link.add_argument("--note", required=True)
    link.add_argument("--source", required=True)
    opening = commands.add_parser("review-opening", help="按可靠来源录入某一天的开放例外")
    opening.add_argument("--poi-id", required=True)
    opening.add_argument("--date", required=True)
    opening.add_argument("--windows", required=True, help="closed 或 09:00-12:00,14:00-17:00")
    opening.add_argument("--last-entry")
    opening.add_argument("--source", required=True)
    opening.add_argument("--note", required=True)
    nearby = commands.add_parser("nearby")
    nearby.add_argument("--poi-id", required=True)
    nearby.add_argument("--category", default="meal")
    nearby.add_argument("--radius", type=int, default=500)
    nearby.add_argument("--online", action="store_true")
    args = parser.parse_args()
    if args.command == "schema":
        from app.schemas.planning_data import PlanningDataBundle
        print(json.dumps(PlanningDataBundle.model_json_schema(), ensure_ascii=False, indent=2))
        return 0
    if args.database:
        os.environ["TRAVEL_COUNCIL_DB_PATH"] = str(args.database)
    from dotenv import load_dotenv
    load_dotenv(ROOT / "backend/.env", override=False)
    from app.repositories import sqlite_repository
    from app.repositories.catalog_repository import CatalogRepository
    from app.repositories.planning_data_repository import PlanningDataRepository
    from app.schemas.catalog import Evidence, CatalogImport, DateOpeningReview
    from app.schemas.planning_data import PlanningDataRequest
    from app.services.planning_data_service import PlanningDataService
    from app.services.map_data_service import MapDataService
    from app.services.map_usage import MapUsage
    try:
        if args.command == "prepare":
            if bool(args.trip_id) != bool(args.run_id):
                raise ValueError("trip-id和run-id必须同时提供")
            if args.request.stat().st_size > 1024 * 1024:
                raise ValueError("供数请求文件超过1MiB")
            payload = json.loads(args.request.read_text())
            payload["allow_online"] = args.online
            request = PlanningDataRequest.model_validate(payload)
            service = PlanningDataService(sqlite_repository)
            result = service.prepare_for_run(args.trip_id, args.run_id, request) if args.run_id else service.prepare(request)
            output = result.model_dump(mode="json")
            if args.output:
                if args.output.suffix != ".json" or args.output.name.startswith(".env") or args.output.resolve() == args.request.resolve():
                    raise ValueError("输出不能覆盖环境配置或请求文件")
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
        elif args.command == "usage":
            output = MapUsage(sqlite_repository).summary()
        elif args.command == "nearby":
            output = MapDataService(sqlite_repository).nearby(args.poi_id, category=args.category, radius=args.radius, allow_online=args.online)
        elif args.command == "link":
            evidence = Evidence(url=args.source, checked_on=date.today(), note=args.note)
            catalog = CatalogRepository(sqlite_repository)
            old, target = catalog.get_poi(args.alias), catalog.get_poi(args.canonical)
            if old is None or target is None or old.city and target.city and old.city != target.city:
                raise ValueError("关联的地点必须存在且城市不冲突")
            PlanningDataRepository(sqlite_repository).link(args.alias, args.canonical, review_note=evidence.note, source_url=str(evidence.url))
            output = {"linked": args.alias, "canonical": target.id}
        else:
            catalog = CatalogRepository(sqlite_repository)
            poi = catalog.get_poi(args.poi_id)
            if poi is None:
                raise ValueError("地点不存在")
            day = date.fromisoformat(args.date)
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            if not today <= day <= today + timedelta(days=30):
                raise ValueError("仅维护未来30天内的日期事实，后续需复核")
            windows = [] if args.windows == "closed" else [tuple(w.split("-")) for w in args.windows.split(",")]
            evidence = Evidence(url=args.source, checked_on=today, note=args.note)
            review = DateOpeningReview(windows=windows, last_entry=args.last_entry, evidence=evidence)
            updated = poi.model_copy(update={"date_reviews": {**poi.date_reviews, day: review}, "sources": poi.sources + [evidence]})
            catalog.import_catalog(CatalogImport(pois=[updated]))
            output = {"poi_id": poi.id, "reviewed_date": day.isoformat(), "windows": windows, "source": str(evidence.url)}
        print(json.dumps(output, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    finally:
        sqlite_repository.connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
