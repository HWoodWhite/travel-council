from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .models import PlanListResponse, Trip
from .store import PLANS, TRIPS, generate_demo_plans


app = FastAPI(
    title="旅伴议事厅 API",
    version="0.1.0",
    description="课程项目的可运行后端骨架，当前使用 Mock 规划数据。",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "service": "travel-council-api"}


@app.get("/api/trips/{trip_id}", response_model=Trip)
def get_trip(trip_id: str):
    trip = TRIPS.get(trip_id)
    if trip is None:
        raise HTTPException(status_code=404, detail="旅行房间不存在")
    return trip


@app.post("/api/trips/{trip_id}/generate", response_model=PlanListResponse)
def generate_plans(trip_id: str):
    if trip_id not in TRIPS:
        raise HTTPException(status_code=404, detail="旅行房间不存在")
    plans = generate_demo_plans(trip_id)
    return PlanListResponse(trip_id=trip_id, version=1, plans=plans)


@app.get("/api/trips/{trip_id}/plans", response_model=PlanListResponse)
def get_plans(trip_id: str):
    if trip_id not in TRIPS:
        raise HTTPException(status_code=404, detail="旅行房间不存在")
    plans = PLANS.get(trip_id)
    if plans is None:
        plans = generate_demo_plans(trip_id)
    return PlanListResponse(trip_id=trip_id, version=1, plans=plans)

