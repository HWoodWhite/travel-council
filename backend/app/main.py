from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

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
    title="一路合拍 API",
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
app.include_router(decisions_router)
app.include_router(feedback_router)
