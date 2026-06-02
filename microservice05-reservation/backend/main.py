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
import threading
import time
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
DEFAULT_RESERVATION_FEE_EUR = float(os.getenv("RESERVATION_FEE_EUR", "0.00"))
RESET_RESERVATIONS_ON_STARTUP = os.getenv("RESET_RESERVATIONS_ON_STARTUP", "false").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
EXPIRY_SWEEP_SECONDS = int(os.getenv("RESERVATION_EXPIRY_SWEEP_SECONDS", "30"))

ALLOWED_STATUSES = {"reserved", "failed", "completed", "cancelled"}


class ProviderRegisterRequest(BaseModel):
    providerId: int
    providerName: str


class ReservationCreateRequest(BaseModel):
    saasPlugId: str = Field(..., examples=["greenPlug-45"])
    providerId: Optional[int] = Field(None, gt=0)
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
    provider, separator, point_id = saasplug_id.rpartition("-")
    if not separator or not provider or not point_id:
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


def get_provider_id(connection, provider_name: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT provider_id FROM provider WHERE provider_name = %s",
            (provider_name,),
        )
        row = cursor.fetchone()
    if row is None:
        raise HTTPException(400, f"Provider is not registered: {provider_name}")
    return row["provider_id"]


def upsert_provider(connection, provider_id: int, provider_name: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO provider(provider_id, provider_name)
            VALUES (%s, %s)
            ON CONFLICT (provider_id) DO UPDATE
            SET provider_name = EXCLUDED.provider_name
            """,
            (provider_id, provider_name),
        )
    return provider_id


def complete_expired_reservations() -> int:
    """Mark active holds as completed once their stored end time has passed."""
    connection = db_connect()
    if connection is None:
        return 0

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE reservation
                    SET status = 'completed'
                    WHERE status = 'reserved'
                      AND reservationendtime <= CURRENT_TIMESTAMP
                    """
                )
                return cursor.rowcount
    except psycopg.Error as exc:
        print(f"[reservation] Expired reservation sweep failed: {exc}")
        return 0
    finally:
        try:
            connection.close()
        except Exception:
            pass


@app.on_event("startup")
def reset_reservations_on_startup() -> None:
    if not RESET_RESERVATIONS_ON_STARTUP:
        return

    connection = db_connect()
    if connection is None:
        print("[reservation] Startup reset skipped: reservation database unavailable")
        return

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("TRUNCATE TABLE reservation RESTART IDENTITY")
        print("[reservation] Startup reset cleared local reservations")
    except psycopg.Error as exc:
        print(f"[reservation] Startup reset failed: {exc}")
    finally:
        try:
            connection.close()
        except Exception:
            pass


def expiry_sweeper() -> None:
    while True:
        time.sleep(EXPIRY_SWEEP_SECONDS)
        complete_expired_reservations()


@app.on_event("startup")
def start_expiry_sweeper() -> None:
    if EXPIRY_SWEEP_SECONDS <= 0:
        return
    thread = threading.Thread(target=expiry_sweeper, name="reservation-expiry-sweeper", daemon=True)
    thread.start()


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
    completed_expired = complete_expired_reservations()
    return {
        "status": "ok",
        "service": "reservation",
        "mode": "orchestrator-driven",
        "databaseConfigured": bool(DATABASE_URL),
        "resetReservationsOnStartup": RESET_RESERVATIONS_ON_STARTUP,
        "expirySweepSeconds": EXPIRY_SWEEP_SECONDS,
        "completedExpiredReservations": completed_expired,
    }


@app.post("/api/v1/providers/register", status_code=201)
def register_provider(request: ProviderRegisterRequest) -> dict[str, Any]:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Reservation database unavailable")
    try:
        with connection:
            upsert_provider(connection, request.providerId, request.providerName)
    except psycopg.Error as exc:
        raise HTTPException(500, f"Provider registration failed: {exc}") from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass

    return {"status": "registered", "providerId": request.providerId, "providerName": request.providerName}


@app.post("/api/v1/reservations", response_model=ReservationRecord)
def create_reservation(request: ReservationCreateRequest) -> ReservationRecord:
    complete_expired_reservations()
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
            provider_id = (
                upsert_provider(connection, request.providerId, provider)
                if request.providerId is not None
                else get_provider_id(connection, provider)
            )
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
                        provider_id,
                        point_id,
                        request.userId,
                        status,
                        request.reservationEndTime,
                        billing_fee,
                    ),
                )
                row = cursor.fetchone()
                row["provider_name"] = provider
    except HTTPException:
        raise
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
    complete_expired_reservations()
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
    complete_expired_reservations()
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
    complete_expired_reservations()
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
