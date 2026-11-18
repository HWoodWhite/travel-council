import json
import os
import sqlite3
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from contextlib import contextmanager
from typing import Dict, List, Optional

from ..schemas import Plan, PreferencePayload, PreferenceRecord, Trip, User


ROOT_DIR = Path(__file__).resolve().parents[3]
EXAMPLES_DIR = ROOT_DIR / "contracts" / "examples"
DEFAULT_DATABASE_PATH = ROOT_DIR / "backend" / "data" / "travel_council.db"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_json(filename: str):
    with (EXAMPLES_DIR / filename).open("r", encoding="utf-8") as file:
        return json.load(file)


class SQLiteRepository:
    """SQLite identity/trip storage and additive A/C schema upgrades.

    Real-trip business state is persisted by BusinessStore on this connection.
    Only legacy demo plans remain in the in-memory plans dictionary.
    """

    def __init__(self, database_path=None):
        database_path = str(database_path) if database_path is not None else (
            os.getenv("TRAVEL_COUNCIL_DB_PATH", "").strip() or str(DEFAULT_DATABASE_PATH)
        )
        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI shares this connection across worker threads. CPython 3.12's
        # statement cache can return inconsistent rows under concurrent reads
        # (python/cpython#118172); never cache statements on this shared port.
        self.connection = sqlite3.connect(database_path, check_same_thread=False, cached_statements=0)
        self.connection.row_factory = sqlite3.Row
        self.lock = RLock()
        self.plans: Dict[str, Plan] = {}
        self._create_tables()
        from .migrations import apply_migrations
        apply_migrations(self)
        self._seed_demo_trip()

    @contextmanager
    def write_transaction(self):
        """Serialize one unit of work, rejecting accidental nested commits."""
        with self.lock:
            if self.connection.in_transaction:
                raise RuntimeError("不能嵌套数据库写入，请使用当前事务的 connection")
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                self.connection.commit()
            except BaseException:
                self.connection.rollback()
                raise

    def _create_tables(self):
        with self.lock, self.connection:
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    openid TEXT NOT NULL UNIQUE,
                    nickname TEXT NOT NULL,
                    avatar_url TEXT,
                    gender TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id),
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trips (
                    id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trip_memberships (
                    trip_id TEXT NOT NULL REFERENCES trips(id),
                    user_id TEXT NOT NULL REFERENCES users(id),
                    role TEXT NOT NULL,
                    joined_at TEXT NOT NULL,
                    archived_at TEXT,
                    PRIMARY KEY (trip_id, user_id)
                );
                CREATE INDEX IF NOT EXISTS idx_memberships_user
                ON trip_memberships(user_id);
                CREATE TABLE IF NOT EXISTS trip_preferences (
                    trip_id TEXT NOT NULL REFERENCES trips(id),
                    user_id TEXT NOT NULL REFERENCES users(id),
                    payload TEXT NOT NULL,
                    submitted INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (trip_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS trip_join_requests (
                    trip_id TEXT NOT NULL REFERENCES trips(id),
                    user_id TEXT NOT NULL REFERENCES users(id),
                    nickname TEXT NOT NULL,
                    status TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    PRIMARY KEY (trip_id, user_id)
                );
                """
            )
            user_columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(users)")}
            if "gender" not in user_columns:
                self.connection.execute("ALTER TABLE users ADD COLUMN gender TEXT")
            self.connection.execute(
                "UPDATE users SET gender = NULL WHERE gender IS NOT NULL AND gender NOT IN ('female', 'male')"
            )
            membership_columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(trip_memberships)")}
            if "archived_at" not in membership_columns:
                self.connection.execute("ALTER TABLE trip_memberships ADD COLUMN archived_at TEXT")

    def _seed_demo_trip(self):
        demo = Trip.model_validate(_load_json("trip.json"))
        if self.get_trip(demo.id) is None:
            self.save_trip(demo)

    def get_user_by_openid(self, openid: str) -> Optional[User]:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM users WHERE openid = ?", (openid,)
            ).fetchone()
            return self._user_from_row(row) if row else None

    def get_user(self, user_id: str) -> Optional[User]:
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return self._user_from_row(row) if row else None

    def list_development_accounts(self):
        with self.lock:
            return [dict(row) for row in self.connection.execute(
                "SELECT id, nickname, openid FROM users WHERE openid LIKE 'dev:%' ORDER BY updated_at DESC, id"
            ).fetchall()]

    def create_user(self, user_id: str, openid: str) -> User:
        now = _now()
        with self.write_transaction():
            self.connection.execute(
                "INSERT INTO users (id, openid, nickname, avatar_url, gender, created_at, updated_at) VALUES (?, ?, ?, NULL, NULL, ?, ?)",
                (user_id, openid, "微信用户", now.isoformat(), now.isoformat()),
            )
        return User(id=user_id, nickname="微信用户", created_at=now, updated_at=now)

    def update_user(self, user_id: str, nickname: str, avatar_url: Optional[str] = None, gender: Optional[str] = None) -> User:
        current = self.get_user(user_id)
        if current is None:
            raise LookupError(user_id)
        now = _now()
        next_avatar = current.avatar_url if avatar_url is None else avatar_url
        next_gender = current.gender if gender is None else gender
        with self.write_transaction():
            self.connection.execute(
                "UPDATE users SET nickname = ?, avatar_url = ?, gender = ?, updated_at = ? WHERE id = ?",
                (nickname, next_avatar, next_gender, now.isoformat(), user_id),
            )
        return current.model_copy(
            update={"nickname": nickname, "avatar_url": next_avatar, "gender": next_gender, "updated_at": now}
        )

    def save_session(self, token: str, user_id: str, expires_at: datetime):
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.write_transaction():
            self.connection.execute(
                "INSERT OR REPLACE INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                (token_digest, user_id, expires_at.isoformat()),
            )

    def delete_session(self, token: str) -> None:
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.write_transaction():
            self.connection.execute("DELETE FROM sessions WHERE token = ?", (token_digest,))

    def get_user_by_session(self, token: str) -> Optional[User]:
        token_digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self.lock:
            row = self.connection.execute(
                """
                SELECT users.* FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token = ? AND sessions.expires_at > ?
                """,
                (token_digest, _now().isoformat()),
            ).fetchone()
            return self._user_from_row(row) if row else None

    @staticmethod
    def _user_from_row(row: sqlite3.Row) -> User:
        return User(
            id=row["id"],
            nickname=row["nickname"],
            avatar_url=row["avatar_url"],
            gender=row["gender"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def get_trip(self, trip_id: str) -> Optional[Trip]:
        row = self.connection.execute(
            "SELECT payload FROM trips WHERE id = ?", (trip_id,)
        ).fetchone()
        return Trip.model_validate_json(row["payload"]) if row else None

    def get_trip_by_invite_code(self, invite_code: str) -> Optional[Trip]:
        normalized_code = invite_code.strip().upper()
        rows = self.connection.execute("SELECT payload FROM trips").fetchall()
        for row in rows:
            trip = Trip.model_validate_json(row["payload"])
            if trip.invite_code == normalized_code:
                return trip
        return None

    def save_trip(self, trip: Trip) -> Trip:
        now = _now().isoformat()
        with self.write_transaction():
            self.connection.execute(
                """
                INSERT INTO trips (id, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, updated_at = excluded.updated_at
                """,
                (trip.id, trip.model_dump_json(), now, now),
            )
        return trip

    def add_membership(self, trip_id: str, user_id: str, role: str, *, connection=None):
        if connection is None:
            with self.write_transaction() as connection:
                return self.add_membership(trip_id, user_id, role, connection=connection)
        connection.execute(
            """
            INSERT INTO trip_memberships (trip_id, user_id, role, joined_at, archived_at)
            VALUES (?, ?, ?, ?, NULL)
            ON CONFLICT(trip_id, user_id) DO UPDATE SET role = excluded.role, archived_at = NULL
            """,
            (trip_id, user_id, role, _now().isoformat()),
        )

    def has_membership(self, trip_id: str, user_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM trip_memberships WHERE trip_id = ? AND user_id = ? AND archived_at IS NULL",
            (trip_id, user_id),
        ).fetchone()
        return row is not None

    def remove_membership(self, trip_id: str, user_id: str, *, connection=None):
        if connection is None:
            with self.write_transaction() as connection:
                return self.remove_membership(trip_id, user_id, connection=connection)
        connection.execute("DELETE FROM trip_preferences WHERE trip_id = ? AND user_id = ?", (trip_id, user_id))
        connection.execute("DELETE FROM trip_memberships WHERE trip_id = ? AND user_id = ?", (trip_id, user_id))

    def save_join_request(self, trip_id: str, user_id: str, nickname: str, status: str, *, connection=None):
        if connection is None:
            with self.write_transaction() as connection:
                return self.save_join_request(trip_id, user_id, nickname, status, connection=connection)
        connection.execute(
            """INSERT INTO trip_join_requests (trip_id, user_id, nickname, status, requested_at)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT(trip_id, user_id) DO UPDATE SET
            nickname=excluded.nickname, status=excluded.status, requested_at=excluded.requested_at""",
            (trip_id, user_id, nickname, status, _now().isoformat()),
        )

    def get_join_request(self, trip_id: str, user_id: str):
        return self.connection.execute(
            "SELECT * FROM trip_join_requests WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)
        ).fetchone()

    def list_join_requests(self, trip_id: str):
        return self.connection.execute(
            "SELECT * FROM trip_join_requests WHERE trip_id=? AND status IN ('pending', 'approved', 'rejected', 'expired') "
            "ORDER BY requested_at", (trip_id,)
        ).fetchall()

    def archive_membership(self, trip_id: str, user_id: str):
        with self.write_transaction():
            self.connection.execute(
                "UPDATE trip_memberships SET archived_at = ? WHERE trip_id = ? AND user_id = ?",
                (_now().isoformat(), trip_id, user_id),
            )

    def restore_membership(self, trip_id: str, user_id: str):
        with self.write_transaction():
            self.connection.execute(
                "UPDATE trip_memberships SET archived_at = NULL WHERE trip_id = ? AND user_id = ?",
                (trip_id, user_id),
            )

    def list_archived_trips_for_user(self, user_id: str):
        cutoff = (_now() - timedelta(days=14)).isoformat()
        with self.write_transaction():
            self.connection.execute(
                "DELETE FROM trip_memberships WHERE user_id = ? AND archived_at IS NOT NULL AND archived_at < ?",
                (user_id, cutoff),
            )
        rows = self.connection.execute(
            """
            SELECT trips.payload, trip_memberships.archived_at
            FROM trip_memberships JOIN trips ON trips.id = trip_memberships.trip_id
            WHERE trip_memberships.user_id = ? AND trip_memberships.archived_at IS NOT NULL
              AND trip_memberships.archived_at >= ?
            ORDER BY trip_memberships.archived_at DESC
            """,
            (user_id, cutoff),
        ).fetchall()
        return [(Trip.model_validate_json(row["payload"]), datetime.fromisoformat(row["archived_at"])) for row in rows]

    def list_trips_for_user(self, user_id: str) -> List[Trip]:
        rows = self.connection.execute(
            """
            SELECT trips.payload FROM trip_memberships
            JOIN trips ON trips.id = trip_memberships.trip_id
            WHERE trip_memberships.user_id = ? AND trip_memberships.archived_at IS NULL
            ORDER BY trips.updated_at DESC
            """,
            (user_id,),
        ).fetchall()
        return [Trip.model_validate_json(row["payload"]) for row in rows]

    def save_preference(self, trip_id: str, user_id: str, payload: PreferencePayload) -> PreferenceRecord:
        now = _now()
        with self.write_transaction():
            self.connection.execute(
                """
                INSERT INTO trip_preferences (trip_id, user_id, payload, submitted, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(trip_id, user_id) DO UPDATE SET
                    payload = excluded.payload,
                    submitted = excluded.submitted,
                    updated_at = excluded.updated_at
                """,
                (trip_id, user_id, payload.model_dump_json(), int(payload.submitted), now.isoformat()),
            )
        return PreferenceRecord(
            trip_id=trip_id,
            user_id=user_id,
            updated_at=now,
            **payload.model_dump(),
        )

    def get_preference(self, trip_id: str, user_id: str) -> Optional[PreferenceRecord]:
        row = self.connection.execute(
            "SELECT payload, updated_at FROM trip_preferences WHERE trip_id = ? AND user_id = ?",
            (trip_id, user_id),
        ).fetchone()
        if row is None:
            return None
        payload = PreferencePayload.model_validate_json(row["payload"])
        return PreferenceRecord(
            trip_id=trip_id,
            user_id=user_id,
            updated_at=datetime.fromisoformat(row["updated_at"]),
            **payload.model_dump(),
        )

    def has_submitted_preference(self, trip_id: str, user_id: str) -> bool:
        row = self.connection.execute(
            "SELECT submitted FROM trip_preferences WHERE trip_id = ? AND user_id = ?",
            (trip_id, user_id),
        ).fetchone()
        return bool(row and row["submitted"])

    def get_current_plan(self, trip_id: str) -> Optional[Plan]:
        return self.plans.get(trip_id)

    def save_current_plan(self, plan: Plan) -> Plan:
        self.plans[plan.trip_id] = plan
        return plan

    def get_plan_templates(self, trip_id: str) -> List[Plan]:
        payload = _load_json("plans.json")
        return [
            Plan.model_validate(item).model_copy(update={"trip_id": trip_id})
            for item in payload["plans"]
            if item.get("days")
        ]


sqlite_repository = SQLiteRepository()
