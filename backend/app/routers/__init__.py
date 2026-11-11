from .auth import router as auth_router
from .decisions import router as decisions_router
from .feedback import router as feedback_router
from .members import router as members_router
from .plans import router as plans_router
from .preferences import router as preferences_router
from .system import router as system_router
from .trips import router as trips_router
from .users import router as users_router

__all__ = [
    "auth_router",
    "decisions_router",
    "feedback_router",
    "members_router",
    "plans_router",
    "preferences_router",
    "system_router",
    "trips_router",
    "users_router",
]
