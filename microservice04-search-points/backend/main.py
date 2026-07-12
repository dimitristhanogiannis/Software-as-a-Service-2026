"""
saasPlug - microservice04 - Search Points Service
=================================================

Orchestrator-driven stateless search service.

This service does not call the Charging Points Interface or any other
microservice directly. The orchestrator fetches unified charging-point data
from CPI and sends those points here together with the requested search
filters. Search Points applies filtering only; it does not own a database.
"""

from __future__ import annotations

import math
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ALLOWED_STATUSES = {"AVAILABLE", "RESERVED", "UNKNOWN"}
REGISTERED_PROVIDERS: dict[int, str] = {}


class ProviderRegisterRequest(BaseModel):
    providerId: int
    providerName: str


class UnifiedPoint(BaseModel):
    saasPlugId: str
    originalId: int
    provider: str
    status: str
    pricePerKwh: Optional[float] = None
    capacity: Optional[int] = None
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    connectorType: Optional[str] = None
    locationName: Optional[str] = None
    address: Optional[str] = None
    reservationEndTime: Optional[str] = None


class PointSearchRequest(BaseModel):
    points: list[UnifiedPoint]
    provider: Optional[str] = None
    status: Optional[str] = None
    minLat: Optional[float] = None
    maxLat: Optional[float] = None
    minLon: Optional[float] = None
    maxLon: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    radiusKm: Optional[float] = Field(default=None, gt=0)
    minCap: Optional[int] = Field(default=None, ge=0)


app = FastAPI(
    title="saasPlug Search Points Service",
    description=(
        "Stateless search/filter service. The orchestrator supplies "
        "UnifiedPoint snapshots from CPI; this service filters them."
    ),
    version="1.0.0",
)


def normalize_status_input(value: str) -> str:
    return value.strip().upper()


def parse_saasplug_id(saasplug_id: str) -> tuple[str, str]:
    provider, separator, point_id = saasplug_id.rpartition("-")
    if not separator or not provider or not point_id:
        raise HTTPException(400, "Invalid saasPlugId format")
    return provider, point_id


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * earth_radius_km * math.asin(math.sqrt(a))


def validate_search_request(request: PointSearchRequest) -> Optional[str]:
    normalized_status: Optional[str] = None
    if request.status is not None:
        normalized_status = normalize_status_input(request.status)
        if normalized_status not in ALLOWED_STATUSES:
            raise HTTPException(400, f"Unknown status: {request.status}")

    radius_args = (request.lat, request.lon, request.radiusKm)
    radius_supplied = sum(arg is not None for arg in radius_args)
    if 0 < radius_supplied < 3:
        raise HTTPException(400, "lat, lon and radiusKm must all be provided together")

    if (
        request.minLat is not None
        and request.maxLat is not None
        and request.minLat > request.maxLat
    ):
        raise HTTPException(400, "minLat cannot be greater than maxLat")

    if (
        request.minLon is not None
        and request.maxLon is not None
        and request.minLon > request.maxLon
    ):
        raise HTTPException(400, "minLon cannot be greater than maxLon")

    return normalized_status


def point_matches_filters(
    point: UnifiedPoint, request: PointSearchRequest, normalized_status: Optional[str]
) -> bool:
    if request.provider is not None and point.provider != request.provider:
        return False

    if (
        normalized_status is not None
        and normalize_status_input(point.status) != normalized_status
    ):
        return False

    if request.minCap is not None:
        if point.capacity is None or point.capacity < request.minCap:
            return False

    latitude = point.latitude
    longitude = point.longitude

    if request.minLat is not None or request.maxLat is not None:
        if latitude is None:
            return False
        if request.minLat is not None and latitude < request.minLat:
            return False
        if request.maxLat is not None and latitude > request.maxLat:
            return False

    if request.minLon is not None or request.maxLon is not None:
        if longitude is None:
            return False
        if request.minLon is not None and longitude < request.minLon:
            return False
        if request.maxLon is not None and longitude > request.maxLon:
            return False

    if request.lat is not None and request.lon is not None and request.radiusKm is not None:
        if latitude is None or longitude is None:
            return False
        return haversine_km(request.lat, request.lon, latitude, longitude) <= request.radiusKm

    return True


def filter_points(request: PointSearchRequest) -> list[UnifiedPoint]:
    normalized_status = validate_search_request(request)
    return [
        point
        for point in request.points
        if point_matches_filters(point, request, normalized_status)
    ]


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "search-points",
        "mode": "stateless-filter",
    }


@app.get("/api/v1/providers")
def list_providers() -> list[dict[str, int | str]]:
    return [
        {"providerId": provider_id, "name": name}
        for provider_id, name in REGISTERED_PROVIDERS.items()
    ]


@app.post("/api/v1/providers/register", status_code=201)
def register_provider(request: ProviderRegisterRequest) -> dict[str, int | str]:
    REGISTERED_PROVIDERS[request.providerId] = request.providerName
    return {"status": "registered", "providerId": request.providerId, "providerName": request.providerName}


@app.post("/api/v1/points/search", response_model=list[UnifiedPoint])
@app.post("/api/v1/points/filter", response_model=list[UnifiedPoint])
def search_points(request: PointSearchRequest) -> list[UnifiedPoint]:
    return filter_points(request)


@app.get("/api/v1/points", status_code=400)
def list_points_removed() -> dict[str, str]:
    return {
        "detail": (
            "Search Points is stateless; call the orchestrator GET /api/v1/points "
            "or POST /api/v1/points/search with a points payload."
        )
    }


@app.get("/api/v1/points/{saasPlugId}", status_code=400)
def get_point_removed(saasPlugId: str) -> dict[str, str]:
    parse_saasplug_id(saasPlugId)
    return {
        "detail": (
            "Point details are fetched through the orchestrator and CPI; "
            "Search Points only filters supplied point snapshots."
        )
    }
