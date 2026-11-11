import json
from pathlib import Path
from typing import Dict, List, Optional

from ..schemas import Plan, Trip


ROOT_DIR = Path(__file__).resolve().parents[3]
EXAMPLES_DIR = ROOT_DIR / "contracts" / "examples"


def _load_json(filename: str):
    with (EXAMPLES_DIR / filename).open("r", encoding="utf-8") as file:
        return json.load(file)


class MockRepository:
    """本地演示数据仓库，后续可由数据库成员替换为 SQLite 实现。"""

    def __init__(self):
        self.trips: Dict[str, Trip] = {
            "demo-trip": Trip.model_validate(_load_json("trip.json"))
        }
        self.plans: Dict[str, Plan] = {}

    def get_trip(self, trip_id: str) -> Optional[Trip]:
        return self.trips.get(trip_id)

    def get_trip_by_invite_code(self, invite_code: str) -> Optional[Trip]:
        normalized_code = invite_code.strip().upper()
        return next(
            (trip for trip in self.trips.values() if trip.invite_code == normalized_code),
            None,
        )

    def save_trip(self, trip: Trip) -> Trip:
        self.trips[trip.id] = trip
        return trip

    def get_current_plan(self, trip_id: str) -> Optional[Plan]:
        return self.plans.get(trip_id)

    def save_current_plan(self, plan: Plan) -> Plan:
        self.plans[plan.trip_id] = plan
        return plan

    def get_plan_templates(self, trip_id: str) -> List[Plan]:
        payload = _load_json("plans.json")
        return [
            Plan.model_validate(item).model_copy(update={"trip_id": trip_id})
            for item in payload["plans"]
            if item.get("days")
        ]


mock_repository = MockRepository()
