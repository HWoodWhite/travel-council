import os


os.environ["AUTH_DEV_MODE"] = "1"
# Tests must never write to a developer's configured database.
os.environ["TRAVEL_COUNCIL_DB_PATH"] = ":memory:"
