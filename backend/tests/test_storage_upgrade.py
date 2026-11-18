from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest

from app.repositories import migrations
from app.repositories.business_store import StorageConflictError
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas import PreferencePayload
from app.schemas.business import BusinessState, RunRequest
from test_business_persistence import create_trip, make_service


def test_upgrade_legacy_users_and_c_json_without_losing_data(tmp_path):
    path = tmp_path / "legacy.db"
    state = BusinessState(manual_revision=4).model_dump_json()
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript("""
            CREATE TABLE users (id TEXT PRIMARY KEY, openid TEXT UNIQUE, nickname TEXT,
                                avatar_url TEXT, created_at TEXT, updated_at TEXT);
            CREATE TABLE trip_business_state (trip_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            INSERT INTO users VALUES ('old-user','old-openid','旧用户',NULL,'2026-11-01T00:00:00+00:00','2026-11-01T00:00:00+00:00');
        """)
        connection.execute("INSERT INTO trip_business_state VALUES (?, ?)", ("legacy-trip", state))
        connection.commit()
    for _ in range(2):
        repository = SQLiteRepository(path)
        try:
            assert repository.get_user("old-user").nickname == "旧用户"
            row = repository.connection.execute("SELECT payload, revision FROM trip_business_state").fetchone()
            assert row[0] == state and row[1] == 0
            assert [r[0] for r in repository.connection.execute("SELECT version FROM schema_migrations ORDER BY version")] == [1, 2, 3, 4, 5]
        finally:
            repository.connection.close()


def test_failed_migration_rolls_back_ddl_and_metadata(tmp_path, monkeypatch):
    repository = SQLiteRepository(tmp_path / "migration.db")
    def fail(connection):
        connection.execute("CREATE TABLE partial_upgrade (id INTEGER)")
        raise RuntimeError("injected migration failure")
    monkeypatch.setattr(migrations, "MIGRATIONS", (*migrations.MIGRATIONS, (6, fail)))
    try:
        with pytest.raises(RuntimeError, match="injected"):
            migrations.apply_migrations(repository)
        assert repository.connection.execute("SELECT name FROM sqlite_master WHERE name='partial_upgrade'").fetchone() is None
        assert repository.connection.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == 5
        assert repository.get_trip("demo-trip") is not None
    finally:
        repository.connection.close()


def test_task_snapshot_is_durable_frozen_and_private(tmp_path, monkeypatch):
    path = tmp_path / "snapshots.db"
    service = make_service(monkeypatch, path)
    trip, user = create_trip(service)
    service.repo.save_preference(trip.id, user.id, PreferencePayload(budget=500, pace="balanced", submitted=True))
    payload = RunRequest(request_id=str(uuid4()))
    run = service.start_run(trip.id, user, payload)
    snapshot = service.store.get_input_snapshot(trip.id, run.id)
    assert snapshot["preferences"][0]["budget"] == 500
    assert snapshot["missing_member_ids"] == []
    assert "preferences" not in run.model_dump()
    # Simulate a maintenance write after task creation: input evidence stays fixed.
    service.repo.save_preference(trip.id, user.id, PreferencePayload(budget=900, pace="balanced", submitted=True))
    assert service.store.get_input_snapshot(trip.id, run.id) == snapshot
    assert service.start_run(trip.id, user, payload).id == run.id
    observed = []
    generate = service.provider.generate
    def capture(context):
        observed.extend(p.budget for p in context.preferences)
        return generate(context)
    monkeypatch.setattr(service.provider, "generate", capture)
    service.execute_run(trip.id, run.id)
    assert observed == [500]  # Worker uses frozen input, not the maintenance write.
    assert service.store.get_plan_version(trip.id, 1).version == 1
    service.repo.connection.close()
    reopened = make_service(monkeypatch, path)
    try:
        assert reopened.store.get_input_snapshot(trip.id, run.id) == snapshot
        assert reopened.store.get_run_by_request_id(trip.id, payload.request_id).id == run.id
        assert reopened.store.get_input_snapshot("different-trip", run.id) is None
    finally:
        reopened.repo.connection.close()


def test_sql_failure_rolls_back_trip_state_and_snapshot(tmp_path, monkeypatch):
    service = make_service(monkeypatch, tmp_path / "atomic.db")
    trip, user = create_trip(service)
    try:
        service.repo.connection.execute("CREATE TRIGGER fail_snapshot BEFORE INSERT ON planning_input_snapshots "
                                        "BEGIN SELECT RAISE(ABORT, 'injected failure'); END")
        with pytest.raises(sqlite3.IntegrityError):
            service.start_run(trip.id, user, RunRequest(request_id=str(uuid4()), force=True,
                                                      expected_member_submissions={user.id: False}))
        assert service.repo.get_trip(trip.id).status == "collecting"
        _, state, revision = service.store.read(trip.id)
        assert revision == 0 and not state.runs
        assert service.repo.connection.execute("SELECT count(*) FROM planning_input_snapshots").fetchone()[0] == 0
    finally:
        service.repo.connection.close()


def test_nested_legacy_commit_is_rejected_and_rolled_back(tmp_path, monkeypatch):
    service = make_service(monkeypatch, tmp_path / "nested.db")
    trip, _ = create_trip(service)
    try:
        with pytest.raises(RuntimeError, match="嵌套"):
            with service.store.transaction(trip.id) as (stored, state):
                stored.title = "不应保存"
                service.repo.save_trip(stored)
        assert service.repo.get_trip(trip.id).title == trip.title
    finally:
        service.repo.connection.close()


def test_two_connections_expected_revision_conflict(tmp_path, monkeypatch):
    path = tmp_path / "concurrent.db"
    first = make_service(monkeypatch, path)
    trip, _ = create_trip(first)
    second = make_service(monkeypatch, path)
    def update(store):
        try:
            with store.transaction(trip.id, expected_revision=0) as (_, state):
                state.manual_revision += 1
            return "saved"
        except StorageConflictError:
            return "conflict"
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(update, [first.store, second.store]))
        assert sorted(result) == ["conflict", "saved"]
        assert first.store.read(trip.id)[1].manual_revision == 1
    finally:
        first.repo.connection.close()
        second.repo.connection.close()


def test_snapshot_request_unique_and_missing_members_are_recorded(tmp_path, monkeypatch):
    service = make_service(monkeypatch, tmp_path / "requests.db")
    trip, user = create_trip(service)
    try:
        run = service.start_run(trip.id, user, RunRequest(request_id=str(uuid4()), force=True,
                                                        expected_member_submissions={user.id: False}))
        assert service.store.get_input_snapshot(trip.id, run.id)["missing_member_ids"] == [user.id]
        before = service.store.read(trip.id)[2]
        with pytest.raises(sqlite3.IntegrityError):
            with service.store.transaction(trip.id) as (_, state):
                duplicate = state.runs[run.id].model_copy(update={"id": str(uuid4())})
                state.runs[duplicate.id] = duplicate
        assert len(service.store.read(trip.id)[1].runs) == 1
        assert service.store.read(trip.id)[2] == before
    finally:
        service.repo.connection.close()
