from sqlalchemy.orm import Session
from sqlalchemy import func
from decimal import Decimal
from datetime import date

import models
import schemas


# ── Converters (ORM → Response Schema) ────────────────────────

def event_to_response(event: models.AnalyticsEvent) -> schemas.EventResponse:
    return schemas.EventResponse(
        eventId=event.event_id,
        providerId=event.provider_id,
        eventTime=event.event_time,
        eventType=event.event_type,
        pointId=event.point_id,
        userId=event.user_id,
        metadata=event.event_metadata,
        cost=event.cost or Decimal("0.00"),
        isPaid=event.is_paid or False,
    )


def invoice_to_response(
    invoice: models.ProviderInvoice,
    provider_name: str | None = None,
) -> schemas.InvoiceResponse:
    return schemas.InvoiceResponse(
        analyticsId=invoice.analytics_id,
        providerId=invoice.provider_id,
        providerName=provider_name,
        periodStartDate=invoice.period_start_date,
        periodEndDate=invoice.period_end_date,
        searchesCount=invoice.searches_count or 0,
        clicksCount=invoice.clicks_count or 0,
        reservationsCount=invoice.reservations_count or 0,
        totalAmount=invoice.total_amount or Decimal("0.00"),
        isPaid=invoice.is_paid or False,
    )


# ── Event Repository ─────────────────────────────────────────

def create_event(
    db: Session,
    event: schemas.EventCreate,
    cost: Decimal,
) -> models.AnalyticsEvent:
    db_event = models.AnalyticsEvent(
        provider_id=event.providerId,
        event_type=event.eventType.upper(),
        point_id=event.pointId,
        user_id=event.userId,
        event_metadata=event.metadata,
        cost=cost,
        is_paid=False,
    )
    db.add(db_event)
    db.commit()
    db.refresh(db_event)
    return db_event


# ── Analytics Repository ─────────────────────────────────────

def count_events_by_type(
    db: Session,
    provider_id: int,
    event_type: str,
) -> int:
    return (
        db.query(func.count(models.AnalyticsEvent.event_id))
        .filter(
            models.AnalyticsEvent.provider_id == provider_id,
            models.AnalyticsEvent.event_type == event_type,
        )
        .scalar()
        or 0
    )


def get_global_event_counts(db: Session):
    return (
        db.query(
            models.AnalyticsEvent.event_type,
            func.count(models.AnalyticsEvent.event_id),
        )
        .group_by(models.AnalyticsEvent.event_type)
        .all()
    )


def get_total_event_count(db: Session) -> int:
    return (
        db.query(func.count(models.AnalyticsEvent.event_id)).scalar() or 0
    )


def get_top_providers_by_reservations(db: Session, limit: int = 5):
    return (
        db.query(
            models.AnalyticsEvent.provider_id,
            func.count(models.AnalyticsEvent.event_id).label("res_count"),
        )
        .filter(models.AnalyticsEvent.event_type == "RESERVATION")
        .group_by(models.AnalyticsEvent.provider_id)
        .order_by(func.count(models.AnalyticsEvent.event_id).desc())
        .limit(limit)
        .all()
    )


# ── Invoice Repository ───────────────────────────────────────

def get_invoices_for_provider(
    db: Session,
    provider_id: int,
) -> list[models.ProviderInvoice]:
    return (
        db.query(models.ProviderInvoice)
        .filter(models.ProviderInvoice.provider_id == provider_id)
        .order_by(models.ProviderInvoice.period_start_date.desc())
        .all()
    )


def get_invoice_by_id(
    db: Session,
    invoice_id: int,
) -> models.ProviderInvoice | None:
    return (
        db.query(models.ProviderInvoice)
        .filter(models.ProviderInvoice.analytics_id == invoice_id)
        .first()
    )


def get_invoice_for_period(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
) -> models.ProviderInvoice | None:
    return (
        db.query(models.ProviderInvoice)
        .filter(
            models.ProviderInvoice.provider_id == provider_id,
            models.ProviderInvoice.period_start_date == start_date,
            models.ProviderInvoice.period_end_date == end_date,
        )
        .first()
    )


def count_events_in_period(
    db: Session,
    provider_id: int,
    event_type: str,
    start_date: date,
    end_date: date,
) -> int:
    return (
        db.query(func.count(models.AnalyticsEvent.event_id))
        .filter(
            models.AnalyticsEvent.provider_id == provider_id,
            models.AnalyticsEvent.event_type == event_type,
            func.date(models.AnalyticsEvent.event_time) >= start_date,
            func.date(models.AnalyticsEvent.event_time) <= end_date,
        )
        .scalar()
        or 0
    )


def sum_cost_in_period(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
) -> Decimal:
    return (
        db.query(func.sum(models.AnalyticsEvent.cost))
        .filter(
            models.AnalyticsEvent.provider_id == provider_id,
            models.AnalyticsEvent.event_type == "RESERVATION",
            func.date(models.AnalyticsEvent.event_time) >= start_date,
            func.date(models.AnalyticsEvent.event_time) <= end_date,
        )
        .scalar()
        or Decimal("0.00")
    )


def create_invoice(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
    searches: int,
    clicks: int,
    reservations: int,
    total_amount: Decimal,
) -> models.ProviderInvoice:
    invoice = models.ProviderInvoice(
        provider_id=provider_id,
        period_start_date=start_date,
        period_end_date=end_date,
        searches_count=searches,
        clicks_count=clicks,
        reservations_count=reservations,
        total_amount=total_amount,
        is_paid=False,
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


# ── Provider Repository ──────────────────────────────────────

def get_provider(db: Session, provider_id: int) -> models.Provider | None:
    return (
        db.query(models.Provider)
        .filter(models.Provider.provider_id == provider_id)
        .first()
    )


def get_provider_name(db: Session, provider_id: int) -> str | None:
    provider = get_provider(db, provider_id)
    return provider.provider_name if provider else None


def get_all_providers(db: Session) -> list[models.Provider]:
    return db.query(models.Provider).all()


def upsert_provider(db: Session, provider_id: int, provider_name: str) -> models.Provider:
    provider = get_provider(db, provider_id)
    if provider:
        provider.provider_name = provider_name
    else:
        provider = models.Provider(
            provider_id=provider_id,
            provider_name=provider_name,
        )
        db.add(provider)
    db.commit()
    db.refresh(provider)
    return provider
