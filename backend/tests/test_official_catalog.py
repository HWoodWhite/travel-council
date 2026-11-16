import gzip
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest

from app.schemas.catalog import CatalogImport
from app.services.official_catalog import MCT_URL, MctCatalogClient, OfficialDataError, parse_mct
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.sqlite_repository import SQLiteRepository


PAGE = '<p>共 1 个</p><script src="/_nuxt/data.js"></script>'
SCRIPTS = '''1701:function(){var data=[{province:{name:"广东"},list:[{id:1,name:"广州市示例景区",img:n(2e3),desc:"描述中[括号]不影响数组解析"}]}];},
1720:function(){var m=[{name:"广州市示例景区",place:"广东"},{name:"佛山市测试景区",place:"广东"}];},
1721:function(){var m=[{name:"没有城市的名称",place:"西藏"},{name:"没有城市的名称",place:"西藏"}];}'''


def test_public_directory_parser_deduplicates_preserves_unknown_and_does_not_copy_descriptions():
    catalog, manifest = parse_mct(PAGE, {"data.js": SCRIPTS})
    assert manifest["raw_total"] == 5
    assert manifest["unique_pois"] == 3
    assert manifest["duplicate_rows_removed"] == 2
    highest = next(p for p in catalog.pois if p.name == "广州市示例景区")
    assert highest.scenic_grade == "5A" and highest.city == "广州"
    unknown = next(p for p in catalog.pois if p.province == "西藏")
    assert unknown.city is None and unknown.address is None and unknown.ticket_cny is None
    assert "描述中" not in catalog.model_dump_json()


def test_directory_change_fails_instead_of_importing_partial_data():
    with pytest.raises(OfficialDataError, match="数量"):
        parse_mct(PAGE.replace("1 个", "9 个"), {"data.js": SCRIPTS})
    with pytest.raises(OfficialDataError):
        parse_mct(PAGE, {"data.js": SCRIPTS.replace("1720:function", "moved:function")})
    with pytest.raises(OfficialDataError):
        parse_mct(PAGE, {"data.js": SCRIPTS.replace('name:"广州市示例景区"', 'name:evil()')})


def test_acquisition_only_reads_public_site_resources():
    requested = []
    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200, text=PAGE if str(request.url) == MCT_URL else SCRIPTS)
    catalog, _ = MctCatalogClient(transport=httpx.MockTransport(handler)).acquire()
    assert len(catalog.pois) == 3
    assert requested == [MCT_URL, "https://sjfw.mct.gov.cn/_nuxt/data.js"]


def test_official_http_error_retains_existing_data():
    client = MctCatalogClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(OfficialDataError, match="下载失败"):
        client.acquire()


def test_official_refresh_preserves_reviewed_and_map_fields(tmp_path):
    repo = SQLiteRepository(tmp_path / "enriched.db")
    try:
        catalog = CatalogRepository(repo)
        data, _ = parse_mct(PAGE, {"data.js": SCRIPTS})
        catalog.import_catalog(data)
        original = data.pois[0]
        enriched = original.model_copy(update={"ticket_cny": 20, "provider": "amap", "provider_id": "B001",
                                               "longitude": 113.3, "latitude": 23.1, "coordinate_system": "GCJ-02"})
        catalog.import_catalog(CatalogImport(pois=[enriched]))
        catalog.import_catalog(data, preserve_enrichment=True)
        actual = catalog.get_poi(original.id)
        assert actual.ticket_cny == 20 and actual.longitude == 113.3 and actual.provider_id == "B001"
    finally:
        repo.connection.close()


def test_committed_official_snapshot_integrity_and_real_import(tmp_path):
    root = Path(__file__).resolve().parents[1] / "data/catalog"
    manifest = json.loads((root / "official_mct.manifest.json").read_text())
    raw = gzip.decompress((root / "official_mct.json.gz").read_bytes())
    assert sha256(raw).hexdigest() == manifest["catalog_sha256"]
    data = CatalogImport.model_validate_json(raw)
    assert len(data.pois) == manifest["unique_pois"] == 5347
    assert manifest["source_rows"] == {"5A": 359, "4A": 3647, "3A": 1343}
    reference = json.loads((root / "region_names.json").read_text())["regions"]
    for poi in data.pois:
        if poi.city and poi.province not in {"北京", "天津", "上海", "重庆"}:
            assert poi.city in {n.removesuffix("市") for n in reference.get("新疆" if poi.province == "兵团" else poi.province, [])}
    repo = SQLiteRepository(tmp_path / "official.db")
    try:
        catalog = CatalogRepository(repo)
        catalog.import_catalog(data)
        catalog.import_catalog(data)
        assert catalog.coverage()["pois"] == 5347
        assert catalog.coverage()["with_coordinates"] == 0
        assert len(catalog.list_pois(province="广东", limit=200)) == 200
        assert catalog.list_pois(city="广州")
        assert catalog.list_pois(keyword="%") == []
        assert catalog.list_pois(keyword="不存在' OR 1=1 --") == []
    finally:
        repo.connection.close()
