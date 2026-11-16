import json
from pathlib import Path
import sqlite3
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def test_online_backup_reads_committed_wal_and_refuses_overwrite(tmp_path):
    path, backup = tmp_path / "source.db", tmp_path / "backup.db"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE evidence (value TEXT)")
        connection.execute("INSERT INTO evidence VALUES ('committed')")
        connection.commit()
        connection.execute("UPDATE evidence SET value='uncommitted'")
        command = [sys.executable, str(ROOT / "scripts/backup_db.py"), "--database", str(path), "--output", str(backup)]
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=10)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["quick_check"] == "ok"
        restored = sqlite3.connect(backup)
        try:
            assert restored.execute("SELECT value FROM evidence").fetchone()[0] == "committed"
        finally:
            restored.close()
        before = backup.read_bytes()
        repeated = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=10)
        assert repeated.returncode == 1 and backup.read_bytes() == before
        assert connection.execute("SELECT value FROM evidence").fetchone()[0] == "uncommitted"
    finally:
        connection.rollback()
        connection.close()
