import os


os.environ["AUTH_DEV_MODE"] = "1"
# Tests must never write to a developer's configured database.
os.environ["TRAVEL_COUNCIL_DB_PATH"] = ":memory:"
# Regression tests use explicit fake clients. Personal .env credentials must
# never enable live model/map calls or change the selected planner.
os.environ["B_PLANNER_BACKEND"] = "deterministic"
os.environ["B_PLANNER_ALLOW_ONLINE"] = "0"
os.environ["AMAP_WEB_SERVICE_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""
