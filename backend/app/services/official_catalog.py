"""Import facts from MCT's public scenic directory, without executing scripts.

Only names, regions and grades are redistributed. Source descriptions/images are
not copied. A changed upstream bundle layout fails closed for maintainer review.
"""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from functools import cache
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

import httpx
import json5

from ..schemas.catalog import CatalogImport, Evidence, Poi

MCT_URL = "https://sjfw.mct.gov.cn/site/dataservice/base"
REGION_REFERENCE = Path(__file__).resolve().parents[2] / "data/catalog/region_names.json"


@cache
def _region_reference():
    return json.loads(REGION_REFERENCE.read_text())


class OfficialDataError(ValueError):
    pass


def _array_literal(source, marker):
    """Balanced array/string scanner, not eval, subprocess, or JS execution."""
    start = source.index("[", source.index(marker))
    depth, quote, escaped = 0, None, False
    for offset in range(start, len(source)):
        char = source[offset]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in ('"', "'"):
            quote = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                literal = source[start:offset + 1]
                # Ignore image-module references outside quoted strings only.
                literal = re.sub(r'''("(?:\\.|[^"\\])*")|\bimg:\w+\([\deE.+-]+\)''',
                                 lambda m: m[1] or "img:null", literal)
                return json5.loads(literal)
    raise OfficialDataError("官方目录数组不完整")


def _city_from_official(name, description, province):
    if province in {"北京", "天津", "上海", "重庆"}:
        return province
    candidates = [name]
    # Read a location phrase only; do not retain or redistribute descriptions.
    match = re.search(r"位于([^。；，,]{2,70})", description or "")
    if match:
        candidates.append(match[1])
    regions = _region_reference()["regions"]
    city_names = regions.get("新疆" if province == "兵团" else province, [])
    for value in candidates:
        value = re.sub(r"^(?:中华人民共和国|中国)", "", value)
        variants = [value]
        for prefix in (province + "壮族自治区", province + "回族自治区", province + "维吾尔自治区",
                       province + "自治区", province + "省", province):
            if value.startswith(prefix):
                variants.append(value[len(prefix):])
        for candidate in variants:
            for city in city_names:
                if candidate.startswith(city):
                    return city.removesuffix("市")
    return None


def parse_mct(page, scripts):
    """Return a normalized directory and audit counts for this public layout."""
    retrieved = datetime.now(timezone.utc)
    rows, counts = [], {}
    try:
        five_source = next(s for s in scripts.values() if "1701:function" in s and "var data=[" in s)
        five = _array_literal(five_source.split("1701:function", 1)[1], "var data=")
        for group in five:
            for item in group["list"]:
                rows.append(("5A", group["province"]["name"], item))
        counts["5A"] = len(rows)
        total_match = re.search(r"共\s*(\d+)\s*个", page)
        if not total_match or int(total_match[1]) != counts["5A"]:
            raise OfficialDataError("5A目录数量与官方页面不一致，未导入")
        for grade, module in (("4A", 1720), ("3A", 1721)):
            source = next(s for s in scripts.values() if f"{module}:function" in s)
            data = _array_literal(source.split(f"{module}:function", 1)[1], "var m=")
            counts[grade] = len(data)
            rows.extend((grade, item["place"], item) for item in data)
    except (StopIteration, KeyError, TypeError, ValueError, AttributeError) as error:
        if isinstance(error, OfficialDataError):
            raise
        raise OfficialDataError("官方页面格式已改变或字段缺失，需复核解析器；未导入") from None

    unique = {}
    for grade, province, item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(province, str):
            raise OfficialDataError("官方目录地点字段无效，未导入")
        name = re.sub(r"\s+", " ", item["name"]).strip()
        if not name or not province:
            raise OfficialDataError("官方目录存在空名称/地区，未导入")
        key = province + "\0" + re.sub(r"\s+", "", name)
        if key in unique and unique[key].scenic_grade >= grade:
            continue
        unique[key] = Poi(
            id="mct:" + sha256(key.encode()).hexdigest()[:24], name=name,
            city=_city_from_official(name, item.get("desc"), province), province=province,
            scenic_grade=grade, category="attraction", provider="mct",
            provider_id=str(item.get("id")) if item.get("id") else None,
            sources=[Evidence(url=MCT_URL, checked_on=retrieved.date(), note="文化和旅游部官网公开景区目录快照；等级与名称来自该页面，不保证即时更新")],
            notes="仅名录信息。城市若有值，来自官方名称/所在地描述的提取；地址、坐标、门票和营业时间未核实，不能直接证明可游览。",
        )
    pois = sorted(unique.values(), key=lambda p: p.id)
    catalog = CatalogImport(pois=pois)
    manifest = {
        "source": MCT_URL, "retrieved_at": retrieved.isoformat(), "parser_version": 1,
        "city_reference": _region_reference()["source"],
        "source_rows": counts, "raw_total": len(rows), "unique_pois": len(pois),
        "duplicate_rows_removed": len(rows) - len(pois),
        "with_city": sum(p.city is not None for p in pois),
        "by_province": dict(sorted(Counter(p.province for p in pois).items())),
        "by_grade": dict(sorted(Counter(p.scenic_grade for p in pois).items())),
        "source_sha256": {url: sha256(content.encode()).hexdigest() for url, content in sorted(scripts.items())},
        "page_sha256": sha256(page.encode()).hexdigest(),
        "coverage_note": "这是官网发布目录的完整抓取与去重，不等于全国所有景区，不包含完整地址、坐标、实时门票、营业或交通。",
    }
    return catalog, manifest


class MctCatalogClient:
    def __init__(self, *, transport=None):
        self.transport = transport

    @staticmethod
    def _text(client, url):
        with client.stream("GET", url) as response:
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > 8 * 1024 * 1024:
                    raise OfficialDataError("官方资源超过8MiB限制，需人工复核")
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8")

    def acquire(self):
        try:
            with httpx.Client(timeout=30, transport=self.transport) as client:
                page = self._text(client, MCT_URL)
                paths = sorted(set(re.findall(r'src="(/_nuxt/[^"<>]+\.js)"', page)))
                if not paths or len(paths) > 12:
                    raise OfficialDataError("官方网页资源结构已变化，未导入")
                scripts = {}
                for path in paths:
                    url = urljoin(MCT_URL, path)
                    if urlsplit(url).netloc != "sjfw.mct.gov.cn":
                        raise OfficialDataError("拒绝非官方来源")
                    scripts[url] = self._text(client, url)
        except (httpx.HTTPError, UnicodeError):
            raise OfficialDataError("官方数据下载失败，保留已有数据库") from None
        return parse_mct(page, scripts)
