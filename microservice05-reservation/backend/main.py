"""
saasPlug - microservice05 - Reservation Service
===============================================

FastAPI service that implements UC02 Reservation. It validates the selected
charging point through the Charging Points Interface (MS03), forwards the
reservation command to the correct provider through MS03, persists the local
reservation outcome, and emits billing-relevant analytics events on a
best-effort basis.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


PORT = int(os.getenv("PORT", "8080"))

CPI_BASE_URL = os.getenv(
    "CHARGING_POINTS_INTERFACE_SERVICE_URL",
    "http://charging-points-interface-backend:8080",
).rstrip("/")
CPI_TIMEOUT_SECONDS = float(os.getenv("CPI_TIMEOUT_SECONDS", "10"))

DATABASE_URL = os.getenv("DATABASE_URL", "")

ANALYTICS_URL = os.getenv("ANALYTICS_BILLING_SERVICE_URL", "").rstrip("/")
ANALYTICS_TIMEOUT_SECONDS = float(os.getenv("ANALYTICS_TIMEOUT_SECONDS", "2"))

RESERVATION_FEE_EUR = float(os.getenv("RESERVATION_FEE_EUR", "1.00"))

ALLOWED_PROVIDERS = {"redPlug", "greenPlug", "bluePlug"}
PROVIDER_IDS = {"redPlug": 1, "greenPlug": 2, "bluePlug": 3}
SUCCESS_STATUSES = {"RESERVED"}


class ReservationRequest(BaseModel):
    saasPlugId: str = Field(..., examples=["greenPlug-45"])
    userId: int = Field(..., gt=0)
    durationMinutes: int = Field(60, gt=0, le=24 * 60)


class ReservationResponse(BaseModel):
    reservationId: Optional[int] = None
    saasPlugId: str
    provider: str
    pointId: str
    userId: int
    status: str
    reservationStartTime: str
    reservationEndTime: str
    billingFee: float
    message: str


class ReservationRecord(BaseModel):
    reservationId: int
    saasPlugId: str
    provider: str
    pointId: str
    userId: int
    status: str
    reservationStartTime: str
    reservationEndTime: str
    billingFee: float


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
    title="saasPlug Reservation Service",
    description="Reservation workflow service for EV charging points.",
    version="1.0.0",
    lifespan=lifespan,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_saasplug_id(saasplug_id: str) -> tuple[str, str]:
    provider, separator, point_id = saasplug_id.partition("-")
    if not separator or provider not in ALLOWED_PROVIDERS or not point_id:
        raise HTTPException(400, "Invalid saasPlugId format")
    return provider, point_id


def db_connect():
    if not DATABASE_URL or psycopg is None:
        return None
    try:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.Error as exc:
        print(f"[reservation] DB connect failed: {exc}")
        return None


def iso_from_db(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def calculate_billing_fee(reservation_status: str) -> float:
    return RESERVATION_FEE_EUR if reservation_status in SUCCESS_STATUSES else 0.0


def persist_reservation(
    provider: str,
    point_id: str,
    user_id: int,
    status: str,
    reservation_end_time: str,
    billing_fee: float,
) -> int | None:
    connection = db_connect()
    if connection is None:
        return None

    provider_id = PROVIDER_IDS[provider]
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO reservation(
                        provider_id, pointid, user_id, status,
                        reservationendtime, billing_fee
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING reservation_id
                    """,
                    (
                        provider_id,
                        point_id,
                        user_id,
                        status.lower(),
                        reservation_end_time,
                        billing_fee,
                    ),
                )
                row = cursor.fetchone()
                return int(row["reservation_id"]) if row else None
    except psycopg.Error as exc:
        print(f"[reservation] persist failed: {exc}")
        return None
    finally:
        try:
            connection.close()
        except Exception:
            pass


async def emit_analytics_event(event_type: str, payload: dict[str, Any]) -> None:
    if not ANALYTICS_URL or http_client is None:
        return
    try:
        await http_client.post(
            f"{ANALYTICS_URL}/api/v1/events",
            json={
                "type": event_type,
                "source": "reservation",
                "occurredAt": now_iso(),
                "payload": payload,
            },
            timeout=ANALYTICS_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        print(f"[reservation] analytics emit failed ({event_type}): {exc}")


async def cpi_get_point(saasplug_id: str) -> dict[str, Any]:
    if http_client is None:
        raise HTTPException(503, "HTTP client not initialized")
    try:
        response = await http_client.get(f"{CPI_BASE_URL}/api/v1/points/{saasplug_id}")
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"CPI unreachable: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(404, "Charging point not found")
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"CPI returned HTTP {response.status_code}: {response.text}",
        )
    data = response.json()
    if not isinstance(data, dict):
        raise HTTPException(502, "CPI returned a non-object point payload")
    return data


async def cpi_reserve_point(saasplug_id: str, duration_minutes: int) -> dict[str, Any]:
    if http_client is None:
        raise HTTPException(503, "HTTP client not initialized")
    try:
        response = await http_client.post(
            f"{CPI_BASE_URL}/api/v1/points/{saasplug_id}/reserve",
            json={"durationMinutes": duration_minutes},
        )
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"CPI unreachable: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(404, "Charging point not found")
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"CPI reservation failed with HTTP {response.status_code}: {response.text}",
        )
    data = response.json()
    if not isinstance(data, dict):
        raise HTTPException(502, "CPI returned a non-object reservation payload")
    return data


def row_to_record(row: dict[str, Any]) -> ReservationRecord:
    provider_name = row["provider_name"]
    point_id = row["pointid"]
    return ReservationRecord(
        reservationId=row["reservation_id"],
        saasPlugId=f"{provider_name}-{point_id}",
        provider=provider_name,
        pointId=point_id,
        userId=row["user_id"],
        status=row["status"],
        reservationStartTime=iso_from_db(row["reservationstarttime"]),
        reservationEndTime=iso_from_db(row["reservationendtime"]),
        billingFee=float(row["billing_fee"] or 0),
    )


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "reservation",
        "cpiBaseUrl": CPI_BASE_URL,
        "databaseConfigured": bool(DATABASE_URL),
    }


@app.post("/api/v1/reservations", response_model=ReservationResponse)
async def create_reservation(request: ReservationRequest) -> ReservationResponse:
    provider, point_id = parse_saasplug_id(request.saasPlugId)

    point = await cpi_get_point(request.saasPlugId)
    if point.get("status") != "AVAILABLE":
        reservation_end_time = point.get("reservationEndTime") or now_iso()
        reservation_id = persist_reservation(
            provider,
            point_id,
            request.userId,
            "failed",
            reservation_end_time,
            0.0,
        )
        await emit_analytics_event(
            "ReservationFailed",
            {
                "reservationId": reservation_id,
                "saasPlugId": request.saasPlugId,
                "userId": request.userId,
                "reason": "point-not-available",
                "pointStatus": point.get("status"),
            },
        )
        return ReservationResponse(
            reservationId=reservation_id,
            saasPlugId=request.saasPlugId,
            provider=provider,
            pointId=point_id,
            userId=request.userId,
            status="failed",
            reservationStartTime=now_iso(),
            reservationEndTime=reservation_end_time,
            billingFee=0.0,
            message="Charging point is not available",
        )

    reservation = await cpi_reserve_point(request.saasPlugId, request.durationMinutes)
    reservation_status = (
        "reserved" if reservation.get("status") in SUCCESS_STATUSES else "failed"
    )
    reservation_end_time = reservation.get("reservationEndTime") or now_iso()
    billing_fee = calculate_billing_fee(reservation_status.upper())
    reservation_id = persist_reservation(
        provider,
        point_id,
        request.userId,
        reservation_status,
        reservation_end_time,
        billing_fee,
    )

    event_type = "ReservationCreated" if reservation_status == "reserved" else "ReservationFailed"
    await emit_analytics_event(
        event_type,
        {
            "reservationId": reservation_id,
            "saasPlugId": request.saasPlugId,
            "provider": provider,
            "pointId": point_id,
            "userId": request.userId,
            "durationMinutes": request.durationMinutes,
            "billingFee": billing_fee,
        },
    )

    return ReservationResponse(
        reservationId=reservation_id,
        saasPlugId=request.saasPlugId,
        provider=provider,
        pointId=point_id,
        userId=request.userId,
        status=reservation_status,
        reservationStartTime=now_iso(),
        reservationEndTime=reservation_end_time,
        billingFee=billing_fee,
        message="Reservation confirmed"
        if reservation_status == "reserved"
        else "Provider did not confirm the reservation",
    )


@app.get("/api/v1/reservations/{reservationId}", response_model=ReservationRecord)
def get_reservation(reservationId: int) -> ReservationRecord:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Reservation database unavailable")
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT r.*, p.provider_name
                    FROM reservation r
                    JOIN provider p ON p.provider_id = r.provider_id
                    WHERE r.reservation_id = %s
                    """,
                    (reservationId,),
                )
                row = cursor.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Reservation lookup failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    if row is None:
        raise HTTPException(404, "Reservation not found")
    return row_to_record(row)


@app.get("/api/v1/reservations", response_model=list[ReservationRecord])
def list_reservations(
    userId: Optional[int] = Query(None, gt=0),
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
) -> list[ReservationRecord]:
    if provider is not None and provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")

    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Reservation database unavailable")

    clauses: list[str] = []
    params: list[Any] = []
    if userId is not None:
        clauses.append("r.user_id = %s")
        params.append(userId)
    if provider is not None:
        clauses.append("p.provider_name = %s")
        params.append(provider)
    if status is not None:
        clauses.append("r.status = %s")
        params.append(status.lower())

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT r.*, p.provider_name
                    FROM reservation r
                    JOIN provider p ON p.provider_id = r.provider_id
                    {where}
                    ORDER BY r.reservationstarttime DESC
                    LIMIT 100
                    """,
                    params,
                )
                rows = cursor.fetchall()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Reservation list failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    return [row_to_record(row) for row in rows]
