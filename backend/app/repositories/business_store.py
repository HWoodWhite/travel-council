"""Small SQLite adapter for C's aggregate; A can replace this transaction port.

Uses the existing connection/lock. No nested calls to legacy write methods inside
transaction(): those methods would commit the transaction early.
"""
from contextlib import contextmanager

from ..schemas.business import BusinessState, utc_now
from ..schemas.trip import Trip


class BusinessStore:
    def __init__(self, repository):
        self.repository = repository
        with repository.lock, repository.connection:
            repository.connection.execute(
                "CREATE TABLE IF NOT EXISTS trip_business_state "
                "(trip_id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )

    @contextmanager
    def transaction(self, trip_id):
        repo = self.repository
        with repo.lock:
            repo.connection.execute("BEGIN IMMEDIATE")
            try:
                row = repo.connection.execute("SELECT payload FROM trips WHERE id=?", (trip_id,)).fetchone()
                if row is None:
                    from ..services.trip_service import TripNotFoundError
                    raise TripNotFoundError(trip_id)
                trip = Trip.model_validate_json(row["payload"])
                row = repo.connection.execute(
                    "SELECT payload FROM trip_business_state WHERE trip_id=?", (trip_id,)
                ).fetchone()
                state = BusinessState.model_validate_json(row["payload"]) if row else BusinessState()
                old_trip, old_state = trip.model_dump_json(), state.model_dump_json()
                yield trip, state
                if trip.model_dump_json() != old_trip:
                    repo.connection.execute(
                        "UPDATE trips SET payload=?, updated_at=? WHERE id=?",
                        (trip.model_dump_json(), utc_now().isoformat(), trip_id),
                    )
                if state.model_dump_json() != old_state:
                    repo.connection.execute(
                        "INSERT INTO trip_business_state VALUES (?, ?) "
                        "ON CONFLICT(trip_id) DO UPDATE SET payload=excluded.payload",
                        (trip_id, state.model_dump_json()),
                    )
                repo.connection.commit()
            except BaseException:
                repo.connection.rollback()
                raise

    def recover_interrupted_runs(self):
        """Single-process local runner: after restart, fail work rather than hang."""
        repo = self.repository
        with repo.lock:
            ids = [row[0] for row in repo.connection.execute("SELECT trip_id FROM trip_business_state")]
        for trip_id in ids:
            with self.transaction(trip_id) as (trip, state):
                if state.active_run_id:
                    run = state.runs[state.active_run_id]
                    run.status = "cancelled" if trip.status == "dissolved" else "failed"
                    run.error = "服务重启中断了任务，请使用新的 request_id 重试"
                    run.updated_at = utc_now()
                    if trip.status != "dissolved":
                        trip.status = run.previous_status
                    if run.decision_id:
                        decision = next(d for d in state.decisions if d.id == run.decision_id)
                        decision.status = "pending"
                    state.active_run_id = None
