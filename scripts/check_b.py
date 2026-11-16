#!/usr/bin/env python3
"""B smoke: deterministic offline plan, or a real DeepSeek call with --online.

This script never imports app.main and never edits shared assembly files. It
builds a provider for this process only, so D2 ("do not touch main.py yet")
stays true. Run from the repository root:

    backend/.venv/bin/python scripts/check_b.py
    backend/.venv/bin/python scripts/check_b.py --online

Credentials come from backend/.env (gitignored). They are never printed.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from dotenv import load_dotenv

load_dotenv(ROOT / "backend" / ".env", override=False)

from app.schemas import CityStop, Member, Trip
from app.schemas.preference import PreferenceRecord
from app.services.b_llm_client import PlannerError
from app.services.b_planning_provider import build_provider
from app.services.planning_port import PlanningInput
from app.validators.business_validator import validate_plan


def build_context(city: str):
    trip = Trip(
        id="b-smoke-trip", title="B 冒烟测试", start_date="2026-11-17", start_time="09:00",
        end_date="2026-11-18", end_time="18:00", days=2, status="planning",
        cities=[CityStop(city=city, theme="文化")],
        members=[Member(id="u1", nickname="发起人", submitted=True)],
    )
    preference = PreferenceRecord(
        trip_id=trip.id, user_id="u1", updated_at=datetime(2026, 11, 15),
        budget=100.0, pace="balanced", must_visit=["广东省博物馆"], avoid=[], submitted=True,
    )
    return PlanningInput(trip=trip, target_version=1, preferences=[preference],
                         previous_plan=None, feedback=[], decisions=[], run_id=None), trip, preference


def main() -> int:
    parser = argparse.ArgumentParser(description="B provider smoke check")
    parser.add_argument("--online", action="store_true", help="真实调用 DeepSeek（需要 backend/.env 中的 Key）")
    parser.add_argument("--city", default="广州", help="供数城市，默认广州")
    args = parser.parse_args()

    backend = "deepseek" if args.online else "deterministic"
    context, trip, preference = build_context(args.city)
    try:
        provider = build_provider(backend, bind_run=False)
        result = provider.generate(context)
    except PlannerError as error:
        print(json.dumps({"ok": False, "backend": backend, "error": str(error)}, ensure_ascii=False, indent=2))
        return 1

    if isinstance(result, list):
        print(json.dumps({"ok": True, "backend": backend, "result": "decision_questions",
                          "questions": [q.model_dump() for q in result]}, ensure_ascii=False, indent=2))
        return 0

    issues = validate_plan(result, trip, [preference])
    repairs = 0
    for attempt in range(3):
        blocking = [issue for issue in issues if issue.severity == "error"]
        if not blocking or attempt == 2:
            break
        try:
            result = provider.repair(context, result, blocking)
        except PlannerError as error:
            print(json.dumps({"ok": False, "backend": backend, "repair_error": str(error)},
                             ensure_ascii=False, indent=2))
            return 1
        repairs += 1
        issues = validate_plan(result, trip, [preference])
    errors = [issue.code for issue in issues if issue.severity == "error"]
    print(json.dumps({
        "ok": not errors,
        "internal_repairs": repairs,
        "backend": backend,
        "provider": provider.name,
        "plan_name": result.name,
        "days": len(result.days),
        "cost_per_member_cny": result.estimated_cost_per_member,
        "poi_ids": sorted({node.poi_id for day in result.days for node in day.nodes if node.poi_id}),
        "warnings": result.warnings[:6],
        "validator_errors": errors,
        "validator_warnings": [issue.code for issue in issues if issue.severity == "warning"][:6],
    }, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
