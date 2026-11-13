import json
import os
from pathlib import Path
import subprocess
import sys

from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas.catalog import CatalogImport


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check_a.py"


def test_offline_check_ignores_ambient_db_and_keeps_enriched_seed(tmp_path):
    database, report = tmp_path / "check.db", tmp_path / "report.json"
    ambient = tmp_path / "must-not-open.db"
    env = {**os.environ, "TRAVEL_COUNCIL_DB_PATH": str(ambient), "AMAP_WEB_SERVICE_KEY": "must-not-be-used-or-printed"}
    command = [sys.executable, str(SCRIPT), "--database", str(database), "--report", str(report)]
    first = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert first.returncode == 0, first.stderr
    result = json.loads(first.stdout)
    assert result["ok"] and not result["online"] and result["external_requests"] == 0
    assert result["coverage"]["pois"] == 5354
    assert not ambient.exists()
    assert env["AMAP_WEB_SERVICE_KEY"] not in first.stdout + first.stderr + report.read_text()

    repo = SQLiteRepository(database)
    catalog = CatalogRepository(repo)
    poi = catalog.get_poi("gz-gd-museum").model_copy(update={
        "longitude": 113.326369, "latitude": 23.114763, "coordinate_system": "GCJ-02",
        "provider": "amap", "provider_id": "B00140U6L3", "notes": "人工复核后保留的字段",
    })
    catalog.import_catalog(CatalogImport(pois=[poi]))
    repo.connection.close()
    second = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert second.returncode == 0, second.stderr
    repo = SQLiteRepository(database)
    try:
        assert CatalogRepository(repo).get_poi(poi.id) == poi
        assert json.loads(report.read_text())["coverage"]["pois"] == 5354
    finally:
        repo.connection.close()


def test_online_request_budget_is_rejected_before_opening_database(tmp_path):
    database, report = tmp_path / "never-open.db", tmp_path / "never-write.json"
    result = subprocess.run([sys.executable, str(SCRIPT), "--database", str(database), "--report", str(report),
                             "--online", "--max-pages", "3"], cwd=ROOT, text=True, capture_output=True, timeout=10)
    assert result.returncode == 2 and "请求上限超过50" in result.stderr
    assert not database.exists() and not report.exists()


def test_city_check_budget_includes_transient_retry_attempts(tmp_path, monkeypatch):
    import importlib.util
    import httpx
    import app.repositories
    import app.services.amap_catalog as amap
    spec = importlib.util.spec_from_file_location("a_budget_check",SCRIPT)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    database, report = tmp_path/'budget.db',tmp_path/'budget.json'
    repo = SQLiteRepository(database)
    monkeypatch.setattr(app.repositories,'sqlite_repository',repo)
    monkeypatch.setenv('AMAP_WEB_SERVICE_KEY','test-only')
    monkeypatch.setattr(sys,'argv',[str(SCRIPT),'--database',str(database),'--report',str(report),'--online','--cities','广州'])
    attempts = []
    def handler(request):
        attempts.append(request)
        if len(attempts)%2:
            return httpx.Response(503)
        return httpx.Response(200,json={'status':'1','pois':[{'id':'B001','name':'测试公园','cityname':'广州市',
            'pname':'广东省','typecode':'110101','location':'113.3,23.1'}]})
    real_client = amap.AmapCatalogClient
    monkeypatch.setattr(amap,'AmapCatalogClient',lambda key,**kwargs:real_client(key,transport=httpx.MockTransport(handler),**kwargs))
    assert check.main() == 1
    result = json.loads(report.read_text())
    assert result['external_requests'] == len(attempts) == 6
    assert '预算' in result['error'] and not result['ok']
