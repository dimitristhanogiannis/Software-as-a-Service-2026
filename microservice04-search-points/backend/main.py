"""
saasPlug - microservice04 - Search Points Service
=================================================

Orchestrator-driven search/read-model service.

This service does not call the Charging Points Interface or any other
microservice directly. The orchestrator fetches unified charging-point data
from CPI and pushes snapshots here. Search Points owns only its read model
and serves filtered point queries over its own database.
"""

from __future__ import annotations

import math
import os
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


DATABASE_URL = os.getenv("DATABASE_URL", "")

ALLOWED_PROVIDERS = {"redPlug", "greenPlug", "bluePlug"}
ALLOWED_STATUSES = {"AVAILABLE", "RESERVED", "UNKNOWN"}
PROVIDER_IDS = {"redPlug": 1, "greenPlug": 2, "bluePlug": 3}


class UnifiedPoint(BaseModel):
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


class PointSnapshot(BaseModel):
    points: list[UnifiedPoint]


app = FastAPI(
    title="saasPlug Search Points Service",
    description=(
        "Search/read-model service. The orchestrator supplies UnifiedPoint "
        "snapshots; this service stores and filters them."
    ),
    version="1.0.0",
)


def normalize_status_input(value: str) -> str:
    return value.strip().upper()


def db_connect():
    if not DATABASE_URL or psycopg is None:
        return None
    try:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.Error as exc:
        print(f"[search-points] DB connect failed: {exc}")
        return None


def parse_saasplug_id(saasplug_id: str) -> tuple[str, str]:
    provider, separator, point_id = saasplug_id.partition("-")
    if not separator or provider not in ALLOWED_PROVIDERS or not point_id:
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


def upsert_charging_points(points: list[UnifiedPoint]) -> int:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Search points database unavailable")

    written = 0
    try:
        with connection:
            with connection.cursor() as cursor:
                for point in points:
                    provider_id = PROVIDER_IDS.get(point.provider)
                    if provider_id is None:
                        continue
                    cursor.execute(
                        """
                        INSERT INTO charging_point(
                            provider_id, pointid, lon, lat, status, cap,
                            reservationendtime, kwhprice,
                            connector_type, location_name, address,
                            last_synced_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (provider_id, pointid) DO UPDATE SET
                            lon = EXCLUDED.lon,
                            lat = EXCLUDED.lat,
                            status = EXCLUDED.status,
                            cap = EXCLUDED.cap,
                            reservationendtime = EXCLUDED.reservationendtime,
                            kwhprice = EXCLUDED.kwhprice,
                            connector_type = EXCLUDED.connector_type,
                            location_name = EXCLUDED.location_name,
                            address = EXCLUDED.address,
                            last_synced_at = CURRENT_TIMESTAMP
                        """,
                        (
                            provider_id,
                            str(point.originalId),
                            str(point.longitude),
                            str(point.latitude),
                            normalize_status_input(point.status),
                            point.capacity,
                            point.reservationEndTime,
                            point.pricePerKwh,
                            point.connectorType,
                            point.locationName,
                            point.address,
                        ),
                    )
                    written += 1
    except psycopg.Error as exc:
        raise HTTPException(500, f"Point snapshot write failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    return written


def row_to_point(row: dict[str, Any]) -> dict[str, Any]:
    provider = row["provider_name"]
    original_id = int(row["pointid"])
    return {
        "saasPlugId": f"{provider}-{original_id}",
        "originalId": original_id,
        "provider": provider,
        "status": row["status"],
        "pricePerKwh": float(row["kwhprice"]) if row["kwhprice"] is not None else None,
        "capacity": row["cap"],
        "longitude": float(row["lon"]),
        "latitude": float(row["lat"]),
        "connectorType": row.get("connector_type"),
        "locationName": row.get("location_name"),
        "address": row.get("address"),
        "reservationEndTime": row["reservationendtime"].isoformat()
        if row["reservationendtime"]
        else None,
    }


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "search-points",
        "mode": "orchestrator-driven",
        "databaseConfigured": bool(DATABASE_URL),
    }


@app.get("/api/v1/providers")
def list_providers() -> list[dict[str, Any]]:
    return [
        {"providerId": provider_id, "name": name}
        for name, provider_id in PROVIDER_IDS.items()
    ]


@app.post("/api/v1/points/sync")
def sync_points(snapshot: PointSnapshot) -> dict[str, int]:
    written = upsert_charging_points(snapshot.points)
    return {"received": len(snapshot.points), "written": written}


@app.get("/api/v1/points", response_model=list[UnifiedPoint])
def list_points(
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    minLat: Optional[float] = Query(None),
    maxLat: Optional[float] = Query(None),
    minLon: Optional[float] = Query(None),
    maxLon: Optional[float] = Query(None),
    lat: Optional[float] = Query(None),
    lon: Optional[float] = Query(None),
    radiusKm: Optional[float] = Query(None, gt=0),
    minCap: Optional[int] = Query(None, ge=0),
) -> list[dict[str, Any]]:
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
        raise HTTPException(400, "lat, lon and radiusKm must all be provided together")

    clauses: list[str] = []
    params: list[Any] = []
    if provider is not None:
        clauses.append("p.provider_name = %s")
        params.append(provider)
    if normalized_status is not None:
        clauses.append("cp.status = %s")
        params.append(normalized_status)
    if minCap is not None:
        clauses.append("cp.cap >= %s")
        params.append(minCap)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Search points database unavailable")

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT cp.*, p.provider_name
                    FROM charging_point cp
                    JOIN provider p ON p.provider_id = cp.provider_id
                    {where}
                    ORDER BY p.provider_name, cp.pointid
                    """,
                    params,
                )
                points = [row_to_point(row) for row in cursor.fetchall()]
    except psycopg.Error as exc:
        raise HTTPException(500, f"Point search failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    def matches_geo(point: dict[str, Any]) -> bool:
        latitude = point["latitude"]
        longitude = point["longitude"]
        if minLat is not None and latitude < minLat:
            return False
        if maxLat is not None and latitude > maxLat:
            return False
        if minLon is not None and longitude < minLon:
            return False
        if maxLon is not None and longitude > maxLon:
            return False
        if lat is not None and lon is not None and radiusKm is not None:
            return haversine_km(lat, lon, latitude, longitude) <= radiusKm
        return True

    return [point for point in points if matches_geo(point)]


@app.get("/api/v1/points/{saasPlugId}", response_model=UnifiedPoint)
def get_point(saasPlugId: str) -> dict[str, Any]:
    provider, point_id = parse_saasplug_id(saasPlugId)
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Search points database unavailable")

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT cp.*, p.provider_name
                    FROM charging_point cp
                    JOIN provider p ON p.provider_id = cp.provider_id
                    WHERE p.provider_name = %s AND cp.pointid = %s
                    """,
                    (provider, point_id),
                )
                row = cursor.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Point lookup failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    if row is None:
        raise HTTPException(404, "Charging point not found in search read model")
    return row_to_point(row)
