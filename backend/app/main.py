from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

# Read local configuration before constructing repository/provider singletons.
# Explicit process variables (including test databases) always take precedence.
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

from .services.business_service import BusinessError, business_service, business_store
from .services.trip_service import TripNotFoundError
from .services.catalog_service import catalog_service
from .services.b_planning_provider import resolve_provider
from .routers.catalog import router as catalog_router
from .routers.b_review import router as b_review_router

business_service.facts_provider = catalog_service.facts_for_plan
# PLANNING_PROVIDER: mock (C regression) | b (B planner) | empty (503).
business_service.provider = resolve_provider()


@asynccontextmanager
async def lifespan(app):
    business_store.recover_interrupted_runs()
    yield

from .routers import (
    auth_router,
    decisions_router,
    feedback_router,
    members_router,
    plans_router,
    preferences_router,
    system_router,
    trips_router,
    users_router,
)


app = FastAPI(
    lifespan=lifespan,
    title="一路合拍 API",
    version="0.1.0",
    description="旅行协商业务 API：反馈、版本、确认和手工编辑。真实 AI 通过 PlanningProvider 接入；可显式启用 Mock 联调。",
)


@app.exception_handler(BusinessError)
async def business_error_handler(request, error):
    return JSONResponse(status_code=error.status, content={"detail": error.detail})


@app.exception_handler(TripNotFoundError)
async def missing_trip_handler(request, error):
    return JSONResponse(status_code=404, content={"detail": "旅行不存在"})

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

AVATAR_DIR = Path(__file__).resolve().parents[1] / "data" / "avatars"
AVATAR_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static/avatars", StaticFiles(directory=AVATAR_DIR), name="avatars")

app.include_router(system_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(trips_router)
app.include_router(members_router)
app.include_router(preferences_router)
app.include_router(plans_router)
app.include_router(b_review_router)
app.include_router(decisions_router)
app.include_router(feedback_router)
app.include_router(catalog_router)
