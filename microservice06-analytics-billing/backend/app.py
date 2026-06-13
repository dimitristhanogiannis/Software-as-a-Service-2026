"""
saasPlug – microservice06 – Analytics & Billing
=================================================

Tracks analytics events (search, click, reservation) emitted by the
Orchestrator and produces provider invoices.

All communication flows through the Orchestrator (microservice01).
"""

from datetime import date
from typing import List, Optional

import uvicorn
from fastapi import FastAPI, Depends, HTTPException, Query

from sqlalchemy import text
from sqlalchemy.orm import Session

import models
import schemas
import services
from database import engine, get_db

# Ensure tables exist (also handled by init.sql in Docker)
models.Base.metadata.create_all(bind=engine)


def ensure_schema_updates() -> None:
    statements = [
        "ALTER TABLE analytics_event ADD COLUMN IF NOT EXISTS cost NUMERIC(12,2) DEFAULT 0",
        "ALTER TABLE analytics_event ADD COLUMN IF NOT EXISTS is_paid BOOLEAN DEFAULT FALSE",
        "ALTER TABLE analytics_event ADD COLUMN IF NOT EXISTS event_key VARCHAR(255)",
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_ev_event_key_unique
        ON analytics_event(event_key)
        WHERE event_key IS NOT NULL
        """,
        """
        CREATE TABLE IF NOT EXISTS billed_event_key (
            event_key VARCHAR(255) PRIMARY KEY,
            invoice_id INTEGER,
            billed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS searches_count INTEGER DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS clicks_count INTEGER DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS reservations_count INTEGER DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS subtotal_amount NUMERIC(12,2) DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS vat_rate NUMERIC(5,4) DEFAULT 0.24",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS vat_amount NUMERIC(12,2) DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS total_amount NUMERIC(12,2) DEFAULT 0",
        "ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS is_paid BOOLEAN DEFAULT FALSE",
        """
        ALTER TABLE provider_invoice
        DROP CONSTRAINT IF EXISTS provider_invoice_provider_id_period_start_date_period_end_date_key
        """,
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


ensure_schema_updates()

app = FastAPI(title="Analytics and Billing Service", version="1.0.0")


def reset_analytics_data_on_startup() -> None:
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE analytics_event, provider_invoice, billed_event_key RESTART IDENTITY"))


@app.on_event("startup")
def reset_local_analytics_data() -> None:
    reset_analytics_data_on_startup()


# ── Health ────────────────────────────────────────────────────

@app.get("/health")
@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "analytics-billing"}


# ── Events (called by Orchestrator on every user action) ─────

@app.post("/api/v1/events", response_model=schemas.EventResponse, status_code=201)
def create_event(event: schemas.EventCreate, db: Session = Depends(get_db)):
    return services.process_event(db, event)


# ── Provider Registration (called during provider onboarding) ─

@app.post("/api/v1/providers/register", status_code=201)
def register_provider(
    request: schemas.ProviderRegisterRequest,
    db: Session = Depends(get_db),
):
    return services.register_provider(db, request)


# ── Analytics ────────────────────────────────────────────────

@app.get("/api/v1/analytics/providers/{providerId}", response_model=schemas.ProviderAnalyticsResponse)
def get_provider_analytics(providerId: int, db: Session = Depends(get_db)):
    provider = models.Provider
    exists = db.query(provider).filter(provider.provider_id == providerId).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Provider not found")
    return services.get_provider_analytics(db, providerId)


@app.get("/api/v1/analytics/global", response_model=schemas.GlobalAnalyticsResponse)
def get_global_analytics(
    provider: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return services.get_global_analytics(db, provider)


# ── Invoices ─────────────────────────────────────────────────

@app.get("/api/v1/invoices", response_model=List[schemas.InvoiceResponse])
def list_invoices(
    paid: Optional[bool] = Query(None),
    sort: str = Query("newest"),
    db: Session = Depends(get_db),
):
    return services.get_all_invoices(db, paid=paid, sort=sort)


@app.get("/api/v1/invoices/providers/{providerId}", response_model=List[schemas.InvoiceResponse])
def list_provider_invoices(
    providerId: int,
    paid: Optional[bool] = Query(None),
    sort: str = Query("newest"),
    db: Session = Depends(get_db),
):
    provider = models.Provider
    exists = db.query(provider).filter(provider.provider_id == providerId).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Provider not found")
    return services.get_invoices_for_provider(db, providerId, paid=paid, sort=sort)


@app.get("/api/v1/invoices/{invoiceId}", response_model=schemas.InvoiceResponse)
def get_invoice(invoiceId: int, db: Session = Depends(get_db)):
    invoice = services.get_invoice_by_id(db, invoiceId)
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@app.post("/api/v1/invoices/generate", response_model=schemas.InvoiceResponse, status_code=201)
def generate_invoice(
    request: schemas.InvoiceGenerateRequest,
    db: Session = Depends(get_db),
):
    provider = models.Provider
    exists = db.query(provider).filter(provider.provider_id == request.providerId).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Provider not found")

    try:
        start = date.fromisoformat(request.periodStartDate)
        end = date.fromisoformat(request.periodEndDate)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format, use YYYY-MM-DD")

    if start > end:
        raise HTTPException(status_code=400, detail="periodStartDate must be before periodEndDate")

    try:
        return services.generate_invoice(db, request.providerId, start, end)
    except services.NoBillableAmountError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/payments/invoices/{invoiceId}", response_model=schemas.InvoiceResponse)
def pay_invoice(invoiceId: int, db: Session = Depends(get_db)):
    invoice = services.mark_invoice_paid(db, invoiceId)
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
