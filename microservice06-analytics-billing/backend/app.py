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

from sqlalchemy.orm import Session

import models
import schemas
import services
from database import engine, get_db

# Ensure tables exist (also handled by init.sql in Docker)
models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Analytics and Billing Service", version="1.0.0")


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

@app.get("/api/v1/invoices/providers/{providerId}", response_model=List[schemas.InvoiceResponse])
def list_provider_invoices(providerId: int, db: Session = Depends(get_db)):
    provider = models.Provider
    exists = db.query(provider).filter(provider.provider_id == providerId).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Provider not found")
    return services.get_invoices_for_provider(db, providerId)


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

    return services.generate_invoice(db, request.providerId, start, end)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
