"""Shared SQLite reads must return the identity belonging to each session."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app.repositories.sqlite_repository import SQLiteRepository


def test_parallel_authentication_keeps_independent_identities(tmp_path):
    repo = SQLiteRepository(tmp_path / "concurrent-auth.db")
    try:
        for index in range(4):
            repo.create_user(f"reader-{index}", f"read-openid-{index}")
            repo.save_session(f"test-session-{index}", f"reader-{index}",
                              datetime.now(timezone.utc) + timedelta(days=1))

        def read(index):
            for iteration in range(40):
                user = repo.get_user_by_session(f"test-session-{index}")
                assert user is not None and user.id == f"reader-{index}"
                assert repo.get_user(user.id).id == user.id
                assert repo.get_user_by_openid(f"read-openid-{index}").id == user.id
                assert repo.get_user_by_session("not-a-real-session") is None
                if iteration % 10 == 0:
                    repo.save_session(f"test-session-{index}", user.id,
                                      datetime.now(timezone.utc) + timedelta(days=1))

        with ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(read, [index % 4 for index in range(12)]))
    finally:
        repo.connection.close()
