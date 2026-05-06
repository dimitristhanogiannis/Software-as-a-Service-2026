"""
saasPlug — microservice04 — Search Points Service
=================================================

FastAPI service that answers EV-user search queries over the unified
charging-point catalog. The service does not call provider APIs directly;
instead it consumes the internal API exposed by
microservice03-charging-points-interface (CPI).

Responsibilities (see microservice04-search-points/backend/README.md):

* `GET /api/v1/points` with provider / status / geo / capacity / text filters
* `GET /api/v1/points/{saasPlugId}` — point details for map click
* read-through cache into `search_points_db.charging_point`
* best-effort emission of `PointSearched` and `PointViewed` events to the
  Analytics & Billing service

Internal port: 8080 (host port 8084 in setup/docker-compose.yml).
"""

from __future__ import annotations

import math
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - psycopg is part of requirements.txt
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


# ----------------------------------------------------------------------------
# Configuration (read once at import time)
# ----------------------------------------------------------------------------

PORT = int(os.getenv("PORT", "8080"))

CPI_BASE_URL = os.getenv(
    "CHARGING_POINTS_INTERFACE_SERVICE_URL",
    "http://charging-points-interface-backend:8080",
).rstrip("/")
CPI_TIMEOUT_SECONDS = float(os.getenv("CPI_TIMEOUT_SECONDS", "10"))

DATABASE_URL = os.getenv("DATABASE_URL", "")

ANALYTICS_URL = os.getenv("ANALYTICS_BILLING_SERVICE_URL", "").rstrip("/")
ANALYTICS_TIMEOUT_SECONDS = float(os.getenv("ANALYTICS_TIMEOUT_SECONDS", "2"))

ALLOWED_PROVIDERS = {"redPlug", "greenPlug", "bluePlug"}
ALLOWED_STATUSES = {"AVAILABLE", "RESERVED", "UNKNOWN"}

# Mirror the seed in microservice04-search-points/backend/database/search-points-db/init.sql
PROVIDER_IDS = {"redPlug": 1, "greenPlug": 2, "bluePlug": 3}


# ----------------------------------------------------------------------------
# API models
# ----------------------------------------------------------------------------


class UnifiedPoint(BaseModel):
    """Mirrors the UnifiedPoint schema exposed by MS03."""

    saasPlugId: str
    originalId: int
    provider: str
    status: str
    pricePerKwh: Optional[float] = None
    capacity: int
    longitude: float
    latitude: float
    connectorType: Optional[str] = None
    locationName: Optional[str] = None
    address: Optional[str] = None
    reservationEndTime: Optional[str] = None


# ----------------------------------------------------------------------------
# HTTP client lifecycle
# ----------------------------------------------------------------------------


http_client: Optional[httpx.AsyncClient] = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global http_client
    http_client = httpx.AsyncClient(timeout=CPI_TIMEOUT_SECONDS)
    try:
        yield
    finally:
        if http_client is not None:
            await http_client.aclose()


app = FastAPI(
    title="saasPlug Search Points Service",
    description=(
        "Search and read-model service over the saasPlug unified charging "
        "points API. Reads through the Charging Points Interface (MS03)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def normalize_status_input(value: str) -> str:
    return value.strip().upper()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 points."""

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


# ----------------------------------------------------------------------------
# Search Points DB (best-effort write-through)
# ----------------------------------------------------------------------------


def db_connect():
    if not DATABASE_URL or psycopg is None:
        return None
    try:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.Error as exc:
        print(f"[search-points] DB connect failed: {exc}")
        return None


def upsert_charging_points(points: list[dict[str, Any]]) -> None:
    """Persist the latest snapshot of unified points into search_points_db.

    Failures are logged and swallowed; the API response must not depend on
    the success of this write-through.
    """

    if not points:
        return

    connection = db_connect()
    if connection is None:
        return

    try:
        with connection:
            with connection.cursor() as cursor:
                for point in points:
                    provider_id = PROVIDER_IDS.get(point.get("provider", ""))
                    if provider_id is None:
                        continue
                    longitude = point.get("longitude")
                    latitude = point.get("latitude")
                    if longitude is None or latitude is None:
                        continue
                    cursor.execute(
                        """
                        INSERT INTO charging_point(
                            provider_id, pointid, lon, lat, status, cap,
                            reservationendtime, kwhprice, last_synced_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (provider_id, pointid) DO UPDATE SET
                            lon = EXCLUDED.lon,
                            lat = EXCLUDED.lat,
                            status = EXCLUDED.status,
                            cap = EXCLUDED.cap,
                            reservationendtime = EXCLUDED.reservationendtime,
                            kwhprice = EXCLUDED.kwhprice,
                            last_synced_at = CURRENT_TIMESTAMP
                        """,
                        (
                            provider_id,
                            str(point["originalId"]),
                            str(longitude),
                            str(latitude),
                            point.get("status", "UNKNOWN"),
                            int(point.get("capacity") or 0),
                            point.get("reservationEndTime"),
                            point.get("pricePerKwh"),
                        ),
                    )
    except psycopg.Error as exc:
        print(f"[search-points] upsert failed: {exc}")
    finally:
        try:
            connection.close()
        except Exception:
            pass


# ----------------------------------------------------------------------------
# Analytics & Billing emission (best-effort, fire-and-forget)
# ----------------------------------------------------------------------------


async def emit_analytics_event(event_type: str, payload: dict[str, Any]) -> None:
    if not ANALYTICS_URL or http_client is None:
        return
    try:
        await http_client.post(
            f"{ANALYTICS_URL}/api/v1/events",
            json={
                "type": event_type,
                "source": "search-points",
                "occurredAt": datetime.now(timezone.utc).isoformat(),
                "payload": payload,
            },
            timeout=ANALYTICS_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        print(f"[search-points] analytics emit failed ({event_type}): {exc}")


# ----------------------------------------------------------------------------
# CPI (microservice03) client
# ----------------------------------------------------------------------------


async def cpi_get_points(
    provider: Optional[str], status: Optional[str]
) -> list[dict[str, Any]]:
    if http_client is None:
        raise HTTPException(503, "HTTP client not initialized")

    params: dict[str, Any] = {}
    if provider:
        params["provider"] = provider
    if status:
        params["status"] = status

    try:
        response = await http_client.get(
            f"{CPI_BASE_URL}/api/v1/points", params=params
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"CPI returned HTTP {exc.response.status_code}: {exc.response.text}",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"CPI unreachable: {exc}") from exc

    data = response.json()
    if not isinstance(data, list):
        raise HTTPException(502, "CPI returned a non-list payload")
    return data


async def cpi_get_point(saas_plug_id: str) -> dict[str, Any]:
    if http_client is None:
        raise HTTPException(503, "HTTP client not initialized")

    try:
        response = await http_client.get(
            f"{CPI_BASE_URL}/api/v1/points/{saas_plug_id}"
        )
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"CPI unreachable: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(404, "Charging point not found")
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"CPI returned HTTP {response.status_code}: {response.text}",
        )
    return response.json()


# ----------------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------------


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "search-points",
        "cpiBaseUrl": CPI_BASE_URL,
        "databaseConfigured": bool(DATABASE_URL),
    }


@app.get("/api/v1/providers")
def list_providers() -> list[dict[str, Any]]:
    return [
        {"providerId": provider_id, "name": name}
        for name, provider_id in PROVIDER_IDS.items()
    ]


@app.get("/api/v1/points", response_model=list[UnifiedPoint])
async def list_points(  # noqa: PLR0912, PLR0913 - many filters by design
    request: Request,
    provider: Optional[str] = Query(
        None, description="Filter by provider name (redPlug | greenPlug | bluePlug)."
    ),
    status: Optional[str] = Query(
        None,
        description="Normalized status filter: AVAILABLE | RESERVED | UNKNOWN.",
    ),
    minLat: Optional[float] = Query(None, description="Bounding box southern edge."),
    maxLat: Optional[float] = Query(None, description="Bounding box northern edge."),
    minLon: Optional[float] = Query(None, description="Bounding box western edge."),
    maxLon: Optional[float] = Query(None, description="Bounding box eastern edge."),
    lat: Optional[float] = Query(None, description="Center latitude for radius search."),
    lon: Optional[float] = Query(None, description="Center longitude for radius search."),
    radiusKm: Optional[float] = Query(
        None, gt=0, description="Radius in km; requires lat and lon."
    ),
    minCap: Optional[int] = Query(
        None, ge=0, description="Minimum charger capacity in kW."
    ),
    connectorType: Optional[str] = Query(
        None, description="Exact connector type match (case-insensitive)."
    ),
    q: Optional[str] = Query(
        None, description="Free-text match against locationName or address."
    ),
) -> list[dict[str, Any]]:
    # ---- input validation ----
    if provider is not None and provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")

    normalized_status: Optional[str] = None
    if status is not None:
        normalized_status = normalize_status_input(status)
        if normalized_status not in ALLOWED_STATUSES:
            raise HTTPException(400, f"Unknown status: {status}")

    radius_args = (lat, lon, radiusKm)
    radius_supplied = sum(arg is not None for arg in radius_args)
    if 0 < radius_supplied < 3:
        raise HTTPException(
            400, "lat, lon and radiusKm must all be provided together"
        )

    # ---- delegate raw fetch to MS03 (CPI) ----
    points = await cpi_get_points(provider, normalized_status)

    # ---- filters that CPI does not understand ----
    def matches(point: dict[str, Any]) -> bool:
        latitude = point.get("latitude")
        longitude = point.get("longitude")

        if minLat is not None and latitude is not None and latitude < minLat:
            return False
        if maxLat is not None and latitude is not None and latitude > maxLat:
            return False
        if minLon is not None and longitude is not None and longitude < minLon:
            return False
        if maxLon is not None and longitude is not None and longitude > maxLon:
            return False

        if minCap is not None and int(point.get("capacity") or 0) < minCap:
            return False

        if connectorType is not None:
            point_connector = (point.get("connectorType") or "").lower()
            if point_connector != connectorType.lower():
                return False

        if q is not None:
            needle = q.lower()
            haystack = " ".join(
                [
                    point.get("locationName") or "",
                    point.get("address") or "",
                ]
            ).lower()
            if needle not in haystack:
                return False

        if lat is not None and lon is not None and radiusKm is not None:
            if latitude is None or longitude is None:
                return False
            if haversine_km(lat, lon, latitude, longitude) > radiusKm:
                return False

        return True

    filtered = [point for point in points if matches(point)]

    # ---- write-through cache + analytics emission (best-effort) ----
    upsert_charging_points(filtered)
    await emit_analytics_event(
        "PointSearched",
        {
            "filters": dict(request.query_params),
            "resultCount": len(filtered),
        },
    )

    return filtered


@app.get("/api/v1/points/{saasPlugId}", response_model=UnifiedPoint)
async def get_point(saasPlugId: str) -> dict[str, Any]:
    point = await cpi_get_point(saasPlugId)
    upsert_charging_points([point])
    await emit_analytics_event("PointViewed", {"saasPlugId": saasPlugId})
    return point
