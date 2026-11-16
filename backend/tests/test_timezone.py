"""Exercise the tzdata fallback without access to the host IANA database."""
import os
from pathlib import Path
import subprocess
import sys


def test_backend_facts_work_without_system_timezone_database():
    backend = Path(__file__).resolve().parents[1]
    script = """
from datetime import datetime, timedelta
from types import SimpleNamespace
import zoneinfo
import tzdata
assert zoneinfo.TZPATH == ()
assert datetime(2026, 11, 16, tzinfo=zoneinfo.ZoneInfo('Asia/Shanghai')).utcoffset() == timedelta(hours=8)
from app.services.catalog_service import catalog_service
facts = catalog_service.facts_for_plan(SimpleNamespace(start_date='2026-11-16'), SimpleNamespace(days=[]))
assert facts.places == {} and facts.legs == {}
print('timezone fallback and facts provider ok')
"""
    env = {**os.environ, "PYTHONTZPATH": "", "TRAVEL_COUNCIL_DB_PATH": ":memory:"}
    result = subprocess.run([sys.executable, "-c", script], cwd=backend, env=env,
                            text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'timezone fallback and facts provider ok' in result.stdout
