"""Regressions derived from the Foshan run, with isolated storage and no network."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas.catalog import CatalogImport, Poi
from app.schemas import Plan, PlanDay, TimelineNode
from app.services.amap_catalog import AmapCatalogClient
from app.services.planning_data_service import PlanningDataService
from app.services.b_planning_provider import BPlanningProvider
from app.services.business_service import business_service
from app.services.catalog_service import CatalogService
from app.services.opening_service import opening_for_date
from app.services.itinerary_logistics import add_logistics
from app.validators import validate_plan
from test_b_provider import context as planning_context
from test_business_api import client, room
from test_itinerary_logistics import context, node, plan_with_days, poi


TEMPLE_HOURS = ('01-01至02-16 周一至周日 08:30-18:00 最晚进入17:30；'
                '02-17至02-17 周一至周日 07:30-19:00；02-18至02-23 周一至周日 08:30-18:30；'
                '02-24至12-31 周一至周日 08:30-18:00 最晚进入17:30')
GARDEN_HOURS = ('04/03-06/30 09:00–17:00开放 最晚进入16:40；'
                '07/01-08/31 09:00–17:30开放 最晚进入17:10；'
                '09/01-12/31 09:00–17:00开放 最晚进入16:40')


def test_members_get_sanitized_meals_in_current_and_historical_plans():
    trip, people = room(members=2, submitted=False)
    owner, member = [headers for headers, _ in people]
    base = f"/api/trips/{trip['id']}"
    private = "合成饮食备注首行\n合成饮食备注次行"
    own = client.put(base + "/preferences/me", headers=owner, json={
        "budget": 500, "pace": "balanced", "dietary_note": private, "submitted": True,
    })
    assert own.status_code == 200
    meal = TimelineNode(id="n1", type="meal", city="广州", title="参考餐厅",
                        start_time="12:00", end_time="13:00", estimated_cost=50,
                        description=f"餐饮候选；饮食要求（花生过敏、{private}）尚未核实，请向餐馆确认后再决定是否用餐。\n参考人均约 50 元")
    with business_service.store.transaction(trip["id"]) as (stored_trip, state):
        stored_trip.status = "reviewing"
        state.plans = [
            Plan(id=f"legacy-{version}", trip_id=trip["id"], version=version, name="路线",
                 score=80, estimated_cost_per_member=50, pace="balanced", summary="参考行程",
                 days=[PlanDay(day=1, city="广州", theme="广州", nodes=[
                     meal if version == 1 else meal.model_copy(update={
                         "type": "rest", "description": "编辑保留说明。\n" + meal.description,
                     }),
                 ])])
            for version in (1, 2)
        ]
    for suffix in ("/plans", "/plans/versions/1", "/plans/versions/2"):
        response = client.get(base + suffix, headers=member)
        assert response.status_code == 200
        description = response.json()["plan"]["days"][0]["nodes"][0]["description"]
        assert "合成饮食备注" not in description and "花生过敏" not in description
        assert "尚未核实" in description and "参考人均约 50 元" in description
        if response.json()["version"] == 2:
            assert "编辑保留说明。" in description
    mine = client.get(base + "/preferences/me", headers=owner)
    assert mine.json()["dietary_note"] == private
    with business_service.store.transaction(trip["id"]) as (_, state):
        assert private in state.plans[-1].days[0].nodes[0].description


@pytest.mark.parametrize('text,target,windows,last', [
    (TEMPLE_HOURS, '2026-11-19', [('08:30', '18:00')], '17:30'),
    (TEMPLE_HOURS, '2026-02-17', [('07:30', '19:00')], None),
    (GARDEN_HOURS, '2026-07-15', [('09:00', '17:30')], '17:10'),
    (GARDEN_HOURS, '2026-11-19', [('09:00', '17:00')], '16:40'),
    ('11月1日至3月31日 周一至周日09:00-16:00；4月1日至10月31日 周一至周日09:00-18:00',
     '2026-01-15', [('09:00', '16:00')], None),
    ('7月-8月 周一至周日09:00-21:00；1月-6月, 9月-12月 周一至周日09:00-17:00',
     '2026-11-19', [('09:00', '17:00')], None),
    ('周一至周日 10:30-20:30 10-01至10-07 周一至周日 10:30-21:30',
     '2026-11-19', [('10:30', '20:30')], None),
    ('周一至周日 10:30-20:30 10-01至10-07 周一至周日 10:30-21:30',
     '2026-10-02', [('10:30', '21:30')], None),
])
def test_dated_hours_use_only_the_target_season(text, target, windows, last):
    day = date.fromisoformat(target)
    p = poi('map:test', '测试景点', opening_hours_text=text,
            details_observed_at=datetime.combine(day, datetime.min.time(), ZoneInfo('Asia/Shanghai')))
    result = opening_for_date(p, day, today=day)
    assert result.status == 'known' and result.windows == windows and result.last_entry == last
    assert result.quality == 'provider_reported'


@pytest.mark.parametrize('text', [
    '01-01至12-31 周一至周日09:00-17:00；11-01至12-31 周一至周日10:00-16:00',
    '02-30至12-31 周一至周日09:00-17:00',
    '01-01至02-16 周一至周日09:00-17:00',
])
def test_overlapping_invalid_and_missing_date_ranges_stay_unknown(text):
    p = poi('map:test', '测试景点', opening_hours_text=text,
            details_observed_at=datetime(2026, 11, 18, tzinfo=ZoneInfo('Asia/Shanghai')))
    assert opening_for_date(p, date(2026, 11, 19), today=date(2026, 11, 18)).status == 'unknown'


def test_holiday_notes_keep_reference_hours_without_claiming_a_verified_date():
    p = poi('map:test', '梁园', opening_hours_text=GARDEN_HOURS + '；元旦节,春节,国庆节 09:00-17:30开放',
            details_observed_at=datetime(2026, 11, 18, tzinfo=ZoneInfo('Asia/Shanghai')))
    result = opening_for_date(p, date(2026, 11, 19), today=date(2026, 11, 18))
    assert result.status == 'unknown' and result.windows is None and result.exception_review_required
    assert '09:00–17:00' in result.reason and '需按具体日期确认' in result.reason


def test_malformed_today_field_falls_back_to_explicit_season():
    p = poi('map:test', '祖庙', opening_hours_text=TEMPLE_HOURS,
            opening_hours_today_text='08:30-18:00 07:30-19:00 08:30-18:30 08:30-18:00',
            details_observed_at=datetime(2026, 11, 18, tzinfo=ZoneInfo('Asia/Shanghai')))
    result = opening_for_date(p, date(2026, 11, 18), today=date(2026, 11, 18))
    assert result.windows == [('08:30', '18:00')] and result.last_entry == '17:30'


def short_routes(_, request):
    options = [SimpleNamespace(duration_minutes=3, walking_minutes=3, cost_cny=0, taxi_cost_per_vehicle_cny=None),
               SimpleNamespace(duration_minutes=10, walking_minutes=2, max_continuous_walking_minutes=2,
                               cost_cny=2, taxi_cost_per_vehicle_cny=None),
               SimpleNamespace(duration_minutes=1, walking_minutes=None, cost_cny=None, taxi_cost_per_vehicle_cny=7)]
    return SimpleNamespace(legs=[SimpleNamespace(index=i, status='available', route=o) for i, o in enumerate(options)],
                           issues=[], external_requests=3)


@pytest.mark.parametrize('internal,end,walking_limit,mode', [
    (False, '18:00', 60, 'walking'), (True, '18:00', 60, 'walking'),
    (False, '16:00', 60, 'driving'), (True, '16:00', 60, None),
    (False, '18:00', 1, 'driving'), (True, '18:00', 1, None),
])
def test_short_walk_preferred_when_shift_fits_and_internal_taxi_not_assumed(internal, end, walking_limit, mode):
    a = poi('amap:garden', '园区')
    b = poi('amap:exhibit', '展览', parent_poi_id=a.id if internal else None)
    plan = plan_with_days([node(a, '13:15', '15:15'), node(b, '15:16', '16:00')])
    result = add_logistics(context(end=end), plan, SimpleNamespace(get_poi={a.id: a, b.id: b}.get), short_routes,
                           {'budget_per_member': 100, 'walking_limit_minutes': walking_limit}, True)
    leg = result.days[0].transfers[0]
    assert leg.selected_mode == mode
    if mode == 'walking':
        assert result.days[0].nodes[1].start_time == '15:18'
        assert result.transport_cost_per_member == 0
    if mode is None:
        assert leg.requires_review and any('园内步行' in w for w in result.warnings)
        assert [o.mode for o in leg.options] == ['walking']
        assert any(i.code == 'insufficient_transfer_time' for i in validate_plan(result))


@pytest.mark.parametrize('price', ['45', ''])
def test_final_restaurant_detail_fetch_updates_price_and_enforces_hours(tmp_path, price):
    repo = SQLiteRepository(tmp_path / 'meal.db')
    calls = []
    def respond(r):
        calls.append(r.url.path)
        return httpx.Response(200, json={'status': '1', 'pois': [{
            'id': 'MEAL', 'name': '测试餐馆', 'cityname': '广州市', 'pname': '广东省',
            'typecode': '050000', 'address': '示例路1号', 'location': '113.3,23.1',
            'business': {'cost': price, 'opentime_week': '周一至周日12:00-14:00'}}]})
    try:
        service = PlanningDataService(repo, AmapCatalogClient('test', transport=httpx.MockTransport(respond)))
        meal = poi('amap:MEAL', '测试餐馆', category='meal', provider='amap', provider_id='MEAL')
        service.catalog.import_catalog(CatalogImport(pois=[meal]))
        provider = BPlanningProvider(data_service=service, catalog=service.catalog, bind_run=False)
        ctx = planning_context()
        tomorrow = (datetime.now(ZoneInfo('Asia/Shanghai')).date() + timedelta(days=1)).isoformat()
        ctx.trip.start_date = ctx.trip.end_date = tomorrow
        ctx.trip.days = 1
        n = node(meal, '11:00', '12:00', 33)
        n.type = 'meal'
        n.description = '餐饮候选，素食待核实\n参考人均约 33 元'
        plan = plan_with_days([n])
        provider._refresh_selected_details(ctx, plan)
        assert calls == ['/v5/place/detail']
        assert service.catalog.get_poi(meal.id).details_observed_at is not None
        assert n.estimated_cost == (45 if price else 0)
        assert n.cost_status == ('estimated' if price else 'unknown')
        assert '参考人均约 33' not in n.description
        assert '营业参考：12:00–14:00' in n.description
        facts = CatalogService(repo).facts_for_plan(ctx.trip, plan)
        issues = validate_plan(plan, ctx.trip, [], facts)
        assert any(i.code == 'outside_opening_hours' and i.node_id == n.id for i in issues)
        provider._refresh_selected_details(ctx, plan)
        assert len(calls) == 1  # No duplicate network request for fresh details.
    finally:
        repo.connection.close()


@pytest.mark.parametrize('fail', [False, True])
def test_detail_fetch_is_bounded_and_failed_requests_are_not_missing_facts(tmp_path, fail):
    repo = SQLiteRepository(tmp_path / 'bounded.db')
    calls = []
    def respond(r):
        calls.append(r.url.path)
        if fail:
            return httpx.Response(200, json={'status': '0', 'infocode': '10003', 'info': 'DAILY_QUERY_OVER_LIMIT'})
        return httpx.Response(200, json={'status': '1', 'pois': [{
            'id': r.url.params['id'], 'name': '测试餐馆', 'cityname': '广州市', 'pname': '广东省',
            'typecode': '050000', 'address': '示例路1号', 'location': '113.3,23.1',
            'business': {'opentime_week': '周一至周日09:00-21:00'}}]})
    try:
        service = PlanningDataService(repo, AmapCatalogClient('test', transport=httpx.MockTransport(respond)))
        meals = [poi(f'amap:M{i}', f'餐馆{i}', category='meal', provider='amap', provider_id=f'M{i}') for i in range(10)]
        service.catalog.import_catalog(CatalogImport(pois=meals))
        provider = BPlanningProvider(data_service=service, catalog=service.catalog, bind_run=False)
        nodes = [node(p, '11:00', '12:00') for p in meals]
        for n in nodes:
            n.type = 'meal'
        plan = plan_with_days(nodes)
        provider._refresh_selected_details(planning_context(), plan)
        assert len(calls) <= 8
        assert any('餐馆8' in w and '达到上限' in w for w in plan.warnings)
        assert any('餐馆9' in w and '达到上限' in w for w in plan.warnings)
        if fail:
            assert any('查询失败' in w and '不能据此判断信息不存在' in w for w in plan.warnings)
            assert all(service.catalog.get_poi(p.id).details_observed_at is None for p in meals)
        else:
            assert len(calls) == 8
    finally:
        repo.connection.close()
