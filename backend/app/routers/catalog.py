"""Read-only catalog; importing is a local maintainer operation, not public API."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from ..dependencies import get_current_user
from ..schemas.catalog import Poi, Route
from ..schemas.planning_data import PlaceQuery, PlaceResolution, OpeningAssessment
from ..services.catalog_service import catalog_service


router = APIRouter(prefix="/api/catalog", tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/resolve", response_model=PlaceResolution)
def resolve(city: str = Query(min_length=1, max_length=40), keyword: str = Query(min_length=2, max_length=80),
            category: Literal["attraction", "museum", "park", "meal", "hotel", "transport", "other"] | None = None):
    from ..services.planning_data_service import PlanningDataService
    query = PlaceQuery(key="lookup", city=city, query=keyword,
                       categories=[category] if category else ["attraction", "museum", "park"])
    return PlanningDataService(catalog_service.catalog.repository).resolve(query, allow_online=False)


@router.get("/pois/{poi_id}/visit", response_model=OpeningAssessment)
def visit(poi_id: str, date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$")):
    from datetime import date as Date
    from ..services.opening_service import opening_for_date
    poi = catalog_service.catalog.get_poi(poi_id)
    if poi is None:
        raise HTTPException(404, "地点不存在")
    try:
        day = Date.fromisoformat(date)
    except ValueError:
        raise HTTPException(422, "日期无效") from None
    return opening_for_date(poi, day)


@router.get("/pois", response_model=list[Poi])
def list_pois(city: str | None = Query(default=None, max_length=40),
              province: str | None = Query(default=None, max_length=40),
              category: str | None = Query(default=None, max_length=40),
              keyword: str | None = Query(default=None, max_length=100),
              limit: int = Query(default=100, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    return catalog_service.catalog.list_pois(city, province=province, category=category, keyword=keyword,
                                              limit=limit, offset=offset)


@router.get("/coverage")
def coverage():
    import os
    return {**catalog_service.catalog.coverage(),
            "online_maps_configured": bool(os.getenv("AMAP_WEB_SERVICE_KEY", "").strip())}


@router.get("/pois/{poi_id}", response_model=Poi)
def get_poi(poi_id: str):
    poi = catalog_service.catalog.get_poi(poi_id)
    if poi is None:
        raise HTTPException(404, "地点不存在")
    return poi


@router.get("/routes", response_model=list[Route])
def get_routes(from_poi_id: str = Query(min_length=1, max_length=100),
               to_poi_id: str = Query(min_length=1, max_length=100),
               mode: Literal["walking", "transit", "driving", "rail"] | None = None):
    return catalog_service.catalog.get_routes(from_poi_id, to_poi_id, mode)
