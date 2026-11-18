"""SQLite aggregate storage with revisions and immutable task input snapshots.

Keeps C's transaction port compatible. Nested legacy writes are rejected
before they can commit an incomplete unit of work.
"""
from contextlib import contextmanager
import json

from ..schemas.business import BusinessState, utc_now
from ..schemas.trip import Trip


class StorageConflictError(ValueError):
    """Internal optimistic-lock failure; callers must refresh before retrying."""


class BusinessStore:
    def __init__(self, repository):
        self.repository = repository

    @contextmanager
    def transaction(self, trip_id, expected_revision=None):
        repo = self.repository
        with repo.write_transaction():
            row = repo.connection.execute("SELECT payload FROM trips WHERE id=?", (trip_id,)).fetchone()
            if row is None:
                from ..services.trip_service import TripNotFoundError
                raise TripNotFoundError(trip_id)
            trip = Trip.model_validate_json(row["payload"])
            row = repo.connection.execute(
                "SELECT payload, revision FROM trip_business_state WHERE trip_id=?", (trip_id,)
            ).fetchone()
            state = BusinessState.model_validate_json(row["payload"]) if row else BusinessState()
            revision = row["revision"] if row else 0
            if expected_revision is not None and revision != expected_revision:
                raise StorageConflictError("存储版本已变化，请刷新后重试")
            old_trip, old_state = trip.model_dump_json(), state.model_dump_json()
            old_runs = set(state.runs)
            had_plan = bool(state.plans)
            yield trip, state
            # Validate before saving, including direct in-place model changes.
            Trip.model_validate_json(trip.model_dump_json())
            BusinessState.model_validate_json(state.model_dump_json())
            if trip.id != trip_id:
                raise ValueError("事务中不能修改旅行 ID")
            if trip.model_dump_json() != old_trip:
                repo.connection.execute(
                    "UPDATE trips SET payload=?, updated_at=? WHERE id=?",
                    (trip.model_dump_json(), utc_now().isoformat(), trip_id),
                )
            if state.model_dump_json() != old_state or trip.model_dump_json() != old_trip:
                cursor = repo.connection.execute(
                    "INSERT INTO trip_business_state (trip_id, payload, revision) VALUES (?, ?, ?) "
                    "ON CONFLICT(trip_id) DO UPDATE SET payload=excluded.payload, revision=excluded.revision "
                    "WHERE trip_business_state.revision=?",
                    (trip_id, state.model_dump_json(), revision + 1, revision),
                )
                if cursor.rowcount != 1:
                    raise StorageConflictError("存储版本已变化，请刷新后重试")
            if not had_plan and state.plans:
                repo.connection.execute(
                    "UPDATE trip_join_requests SET status='expired' WHERE trip_id=? AND status='pending'",
                    (trip_id,),
                )
            for run_id in set(state.runs) - old_runs:
                run = state.runs[run_id]
                preferences = [p.model_dump(mode="json") for member in trip.members
                               if (p := repo.get_preference(trip_id, member.id)) and p.submitted]
                submitted = {p["user_id"] for p in preferences}
                snapshot = {"schema_version": 1, "trip": trip.model_dump(mode="json"),
                            "preferences": preferences, "currency": "CNY", "timezone": "Asia/Shanghai",
                            "missing_member_ids": [m.id for m in trip.members if m.id not in submitted],
                            "previous_plan": state.plans[-1].model_dump(mode="json") if state.plans else None,
                            "base_version": len(state.plans), "target_version": run.target_version,
                            "run_id": run.id, "request_id": run.request_id, "kind": run.kind,
                            "feedback": [f.model_dump(mode="json") for f in state.feedback.values()
                                         if f.version == len(state.plans) and f.user_id in {m.id for m in trip.members}],
                            "decisions": [d.model_dump(mode="json") for d in state.decisions]}
                repo.connection.execute("INSERT INTO planning_input_snapshots VALUES (?, ?, ?, ?)",
                                        (trip_id, run_id, run.request_id, json.dumps(snapshot, ensure_ascii=False)))

    def read(self, trip_id):
        """Internal data only; HTTP callers must still pass C's authorization."""
        with self.transaction(trip_id) as (trip, state):
            row = self.repository.connection.execute(
                "SELECT revision FROM trip_business_state WHERE trip_id=?", (trip_id,)
            ).fetchone()
            return trip, state, row[0] if row else 0

    def list_plan_progress(self, user_id):
        """Read only a member's latest generation status and published version."""
        repo = self.repository
        with repo.lock:
            rows = repo.connection.execute(
                """
                SELECT state.trip_id, json_extract(state.payload, '$.plans[#-1].version') AS version,
                       (SELECT json_extract(run.value, '$.status')
                        FROM json_each(state.payload, '$.runs') AS run
                        WHERE json_extract(run.value, '$.kind') IN ('generate', 'revise')
                        ORDER BY json_extract(run.value, '$.created_at') DESC LIMIT 1) AS status
                FROM trip_business_state AS state
                JOIN trip_memberships AS member ON member.trip_id = state.trip_id
                WHERE member.user_id = ? AND member.archived_at IS NULL
                """,
                (user_id,),
            ).fetchall()
        return {row["trip_id"]: (row["version"], row["status"]) for row in rows}

    def get_plan_version(self, trip_id, version=None):
        _, state, _ = self.read(trip_id)
        return next((plan for plan in reversed(state.plans) if version is None or plan.version == version), None)

    def get_run_by_request_id(self, trip_id, request_id):
        _, state, _ = self.read(trip_id)
        return next((run for run in state.runs.values() if run.request_id == request_id), None)

    def get_input_snapshot(self, trip_id, run_id):
        with self.repository.lock:
            row = self.repository.connection.execute(
                "SELECT payload FROM planning_input_snapshots WHERE trip_id=? AND run_id=?", (trip_id, run_id)
            ).fetchone()
        return json.loads(row[0]) if row else None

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
