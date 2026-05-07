"""
saasPlug - microservice05 - Reservation Service
===============================================

Orchestrator-driven reservation persistence service.

This service does not call the Charging Points Interface or Analytics &
Billing directly. The orchestrator owns the reservation workflow: it checks
availability, calls CPI to reserve the point, then asks this service to store
the final reservation outcome.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


DATABASE_URL = os.getenv("DATABASE_URL", "")
DEFAULT_RESERVATION_FEE_EUR = float(os.getenv("RESERVATION_FEE_EUR", "1.00"))

ALLOWED_PROVIDERS = {"redPlug", "greenPlug", "bluePlug"}
ALLOWED_STATUSES = {"reserved", "failed", "completed", "cancelled"}
PROVIDER_IDS = {"redPlug": 1, "greenPlug": 2, "bluePlug": 3}


class ReservationCreateRequest(BaseModel):
    saasPlugId: str = Field(..., examples=["greenPlug-45"])
    userId: int = Field(..., gt=0)
    status: str = Field(..., examples=["reserved"])
    reservationEndTime: datetime
    billingFee: Optional[float] = None


class ReservationStatusUpdate(BaseModel):
    status: str
    reservationEndTime: Optional[datetime] = None
    billingFee: Optional[float] = None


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


app = FastAPI(
    title="saasPlug Reservation Service",
    description=(
        "Reservation persistence service. The orchestrator performs CPI calls "
        "and supplies final reservation outcomes here."
    ),
    version="1.0.0",
)


def parse_saasplug_id(saasplug_id: str) -> tuple[str, str]:
    provider, separator, point_id = saasplug_id.partition("-")
    if not separator or provider not in ALLOWED_PROVIDERS or not point_id:
        raise HTTPException(400, "Invalid saasPlugId format")
    return provider, point_id


def normalize_status(status: str) -> str:
    normalized = status.strip().lower()
    if normalized not in ALLOWED_STATUSES:
        raise HTTPException(400, f"Unknown reservation status: {status}")
    return normalized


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


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_billing_fee(status: str) -> float:
    return DEFAULT_RESERVATION_FEE_EUR if status == "reserved" else 0.0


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
        "mode": "orchestrator-driven",
        "databaseConfigured": bool(DATABASE_URL),
    }


@app.post("/api/v1/reservations", response_model=ReservationRecord)
def create_reservation(request: ReservationCreateRequest) -> ReservationRecord:
    provider, point_id = parse_saasplug_id(request.saasPlugId)
    status = normalize_status(request.status)
    billing_fee = (
        request.billingFee if request.billingFee is not None else default_billing_fee(status)
    )

    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Reservation database unavailable")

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
                    RETURNING *
                    """,
                    (
                        PROVIDER_IDS[provider],
                        point_id,
                        request.userId,
                        status,
                        request.reservationEndTime,
                        billing_fee,
                    ),
                )
                row = cursor.fetchone()
                row["provider_name"] = provider
    except psycopg.Error as exc:
        raise HTTPException(500, f"Reservation persist failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    return row_to_record(row)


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


@app.patch("/api/v1/reservations/{reservationId}", response_model=ReservationRecord)
def update_reservation_status(
    reservationId: int, update: ReservationStatusUpdate
) -> ReservationRecord:
    status = normalize_status(update.status)
    # If billingFee is omitted, keep whatever is stored. Only fall back to the
    # status-based default when the row had no fee at all (NULL).
    billing_fee = update.billingFee
    # If reservationEndTime is omitted, keep the value already in the DB.
    reservation_end_time = update.reservationEndTime

    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Reservation database unavailable")
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE reservation r
                    SET status             = %s,
                        reservationendtime = COALESCE(%s, r.reservationendtime),
                        billing_fee        = COALESCE(%s, r.billing_fee, %s)
                    WHERE r.reservation_id = %s
                    RETURNING r.*
                    """,
                    (
                        status,
                        reservation_end_time,
                        billing_fee,
                        default_billing_fee(status),
                        reservationId,
                    ),
                )
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(404, "Reservation not found")
                cursor.execute(
                    "SELECT provider_name FROM provider WHERE provider_id = %s",
                    (row["provider_id"],),
                )
                provider_row = cursor.fetchone()
                if provider_row is None:
                    raise HTTPException(
                        500,
                        f"Provider id {row['provider_id']} not found in provider table",
                    )
                row["provider_name"] = provider_row["provider_name"]
    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise HTTPException(500, f"Reservation update failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    return row_to_record(row)


@app.get("/api/v1/reservations", response_model=list[ReservationRecord])
def list_reservations(
    userId: Optional[int] = Query(None, gt=0),
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
) -> list[ReservationRecord]:
    if provider is not None and provider not in ALLOWED_PROVIDERS:
        raise HTTPException(400, f"Unknown provider: {provider}")
    normalized_status = normalize_status(status) if status is not None else None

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
    if normalized_status is not None:
        clauses.append("r.status = %s")
        params.append(normalized_status)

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
