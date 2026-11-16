#!/usr/bin/env python3
"""Reproducible A/C boundary check; online acquisition is explicitly opt-in.

Uses an isolated database and a labelled acceptance user, never a real trip.
Provider failures remain in the report; a contract check is not a booking guarantee.
"""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description="独立库验收A统一供数与C任务证据复用，不调用真实AI")
    parser.add_argument("--online", action="store_true", help="显式允许最多18次高德请求尝试")
    parser.add_argument("--database", type=Path, default=ROOT / ".cache/a-planning-check.db")
    parser.add_argument("--report", type=Path, default=ROOT / ".cache/a-planning-report.json")
    args = parser.parse_args()
    database, report_path = args.database.resolve(), args.report.resolve()
    if database == (ROOT / "backend/data/travel_council.db").resolve():
        parser.error("验收必须使用独立数据库，不向默认旅行库写入测试用户")
    if report_path.suffix != ".json" or report_path == database or report_path.name.startswith(".env"):
        parser.error("报告必须是单独的JSON文件")
    os.environ["TRAVEL_COUNCIL_DB_PATH"] = str(database)
    from dotenv import load_dotenv
    load_dotenv(ROOT / "backend/.env", override=False)
    from app.repositories import sqlite_repository as repo
    from app.repositories.business_store import BusinessStore
    from app.repositories.catalog_repository import CatalogRepository
    from app.repositories.planning_data_repository import PlanningDataRepository
    from app.schemas import Trip, CityStop, Member
    from app.schemas.business import RunRequest
    from app.schemas.catalog import CatalogImport
    from app.schemas.planning_data import PlanningDataRequest
    from app.services.business_service import BusinessService
    from app.services.planning_port import LegacyMockProvider
    from app.services.planning_data_service import PlanningDataService
    from app.services.amap_catalog import AmapCatalogClient, MapDataError
    from app.services.map_usage import MapUsage
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    day = today + timedelta(days=3)
    checks, scenarios = [], {}
    report = {"created_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(), "online": args.online,
              "database": str(database), "checks": checks, "scenarios": scenarios,
              "meaning": "合同/持久化检查；needs_data和供应商失败均保留，不表示真实AI或预约已验收"}
    def check(name, condition):
        checks.append({"name": name, "ok": bool(condition)})
    try:
        user = repo.create_user("a-acceptance-" + uuid4().hex, "A独立验收用户")
        trip = Trip(id="a-acceptance-"+uuid4().hex, title="A独立验收，非真实旅行", start_date=today.isoformat(),
                    start_time="09:00", end_date=day.isoformat(), end_time="18:00", days=4, status="collecting",
                    organizer_id=user.id, cities=[CityStop(city=c,theme="验收") for c in ("北京","广州")],
                    members=[Member(id=user.id,nickname="A验收用户",role="organizer")])
        repo.save_trip(trip)
        repo.add_membership(trip.id,user.id,"organizer")
        business = BusinessService(BusinessStore(repo), LegacyMockProvider())
        run = business.start_run(trip.id,user,RunRequest(request_id=uuid4().hex,force=True))
        client = AmapCatalogClient(os.getenv("AMAP_WEB_SERVICE_KEY"),max_requests=18,usage=MapUsage(repo)) if args.online else None
        port = PlanningDataService(repo,client)
        if not args.online:
            seed = CatalogImport.model_validate_json((ROOT / "backend/data/catalog/guangfo_seed.json").read_text())
            CatalogRepository(repo).import_catalog(seed)
        payload = {"visit_date": day.isoformat(), "allow_online": args.online, "max_requests": 12,
                   "places": [{"key":"palace","city":"北京","query":"故宫博物院","required_fields":["coordinates","opening","ticket"]},
                              {"key":"square","city":"北京","query":"天安门广场","required_fields":["coordinates"]}],
                   "legs": [{"from_key":"square","to_key":"palace","mode":mode,
                             **({"departure_time":"09:00"} if mode=="transit" else {})} for mode in ("walking","driving","transit")]}
        request = PlanningDataRequest.model_validate(payload)
        bundle = port.prepare_for_run(trip.id,run.id,request)
        scenarios["beijing"] = bundle.model_dump(mode="json")
        check("供数绑定C创建的冻结任务",bundle.run_id == run.id and bundle.bundle_id is not None)
        before = client.request_count if client else 0
        repeated = port.prepare_for_run(trip.id,run.id,request)
        check("同请求重放返回原证据且没有新增请求",repeated == bundle and (client.request_count if client else 0) == before)
        if args.online:
            check("库外两个明确地点均返回实体",all(p.status == "resolved" for p in bundle.places))
            for label, keyword in (("ambiguous","长隆"),("missing","智游核验不存在景点20261113XQZ987")):
                result = port.prepare(PlanningDataRequest.model_validate({"visit_date":day.isoformat(),"allow_online":True,"max_requests":2,
                    "places":[{"key":"place","city":"广州","query":keyword,"required_fields":["coordinates"]}]}))
                scenarios[label] = result.model_dump(mode="json")
                expected = "ambiguous" if label == "ambiguous" else "not_found"
                check("歧义不选第一项" if label == "ambiguous" else "虚构景点不返回公司当景点",result.places[0].status == expected and result.places[0].selected is None)
            selected = next((p.selected for p in bundle.places if p.selected),None)
            if selected:
                try:
                    scenarios["nearby"] = port.maps.nearby(selected.id,allow_online=True)
                    check("周边距离明确为直线且未保证饮食安全",scenarios["nearby"]["distance_kind"] == "straight_line_not_walking_route" and not scenarios["nearby"]["exhaustive"])
                except MapDataError as error:
                    scenarios["nearby"] = {"error":error.code,"message":str(error)}
        else:
            check("离线缺失明确返回且无外部调用",bundle.status == "unavailable" and bundle.external_requests == 0)
        saved_id, digest = bundle.bundle_id, bundle.request_hash
        repo.connection.close()
        from app.repositories.sqlite_repository import SQLiteRepository
        reopened = SQLiteRepository(database)
        try:
            saved = PlanningDataRepository(reopened).find_bundle(trip.id,run.id,digest)
            check("关闭并重新连接后证据仍一致",saved["bundle_id"] == saved_id and saved == bundle.model_dump(mode="json"))
            report["usage"] = MapUsage(reopened).summary()
            report["coverage"] = CatalogRepository(reopened).coverage()
        finally:
            reopened.connection.close()
        report["ok"] = all(c["ok"] for c in checks)
        report["external_requests"] = client.request_count if client else 0
    except (ValueError, OSError) as error:
        report.update(ok=False,error=str(error))
    finally:
        repo.connection.close()
        report_path.parent.mkdir(parents=True,exist_ok=True)
        report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({key:value for key,value in report.items() if key != "scenarios"},ensure_ascii=False,indent=2))
    print("完整输入输出：" + str(report_path))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
