import json
from pathlib import Path
from typing import Dict, List

from .models import Plan, Trip


ROOT_DIR = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = ROOT_DIR / "contracts" / "examples"


def _load_json(filename: str):
    with (EXAMPLES_DIR / filename).open("r", encoding="utf-8") as file:
        return json.load(file)


TRIPS: Dict[str, Trip] = {
    "demo-trip": Trip.model_validate(_load_json("trip.json"))
}

PLANS: Dict[str, List[Plan]] = {}


def generate_demo_plans(trip_id: str) -> List[Plan]:
    payload = _load_json("plans.json")
    plans = [Plan.model_validate(item) for item in payload["plans"]]
    if len(plans) > 1 and not plans[1].days:
        plans[1] = plans[1].model_copy(update={"days": plans[0].days})
    PLANS[trip_id] = plans
    trip = TRIPS[trip_id]
    TRIPS[trip_id] = trip.model_copy(update={"status": "voting", "current_version": 1})
    return plans

