from sqlalchemy.orm import Session
from sqlalchemy import func
from decimal import Decimal
from datetime import date, datetime

import models
import schemas

SEARCH_SHOW_FEE = Decimal("0.01")
CLICK_FEE = Decimal("0.10")
RESERVATION_COMPLETED_FEE = Decimal("1.00")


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
        eventKey=event.event_key,
        cost=event.cost or Decimal("0.00"),
        isPaid=event.is_paid or False,
    )


def invoice_to_response(
    invoice: models.ProviderInvoice,
    provider_name: str | None = None,
) -> schemas.InvoiceResponse:
    searches_amount = Decimal(invoice.searches_count or 0) * SEARCH_SHOW_FEE
    clicks_amount = Decimal(invoice.clicks_count or 0) * CLICK_FEE
    reservations_amount = Decimal(invoice.reservations_count or 0) * RESERVATION_COMPLETED_FEE
    subtotal_amount = invoice.subtotal_amount or Decimal("0.00")
    vat_rate = invoice.vat_rate or Decimal("0.24")
    vat_amount = invoice.vat_amount or Decimal("0.00")
    return schemas.InvoiceResponse(
        analyticsId=invoice.analytics_id,
        providerId=invoice.provider_id,
        providerName=provider_name,
        periodStartDate=invoice.period_start_date,
        periodEndDate=invoice.period_end_date,
        searchesCount=invoice.searches_count or 0,
        clicksCount=invoice.clicks_count or 0,
        reservationsCount=invoice.reservations_count or 0,
        searchUnitFee=SEARCH_SHOW_FEE,
        clickUnitFee=CLICK_FEE,
        reservationUnitFee=RESERVATION_COMPLETED_FEE,
        searchesAmount=searches_amount,
        clicksAmount=clicks_amount,
        reservationsAmount=reservations_amount,
        subtotalAmount=subtotal_amount,
        vatRate=vat_rate,
        vatAmount=vat_amount,
        totalAmount=invoice.total_amount or Decimal("0.00"),
        isPaid=invoice.is_paid or False,
    )


# ── Event Repository ─────────────────────────────────────────

def create_event(
    db: Session,
    event: schemas.EventCreate,
    cost: Decimal,
) -> models.AnalyticsEvent:
    event_key = event.eventKey.strip() if event.eventKey else None
    if event_key:
        billed_key = db.query(models.BilledEventKey).filter(
            models.BilledEventKey.event_key == event_key
        ).first()
        if billed_key:
            existing = models.AnalyticsEvent(
                event_id=0,
                provider_id=event.providerId,
                event_time=datetime.utcnow(),
                event_type=event.eventType.upper(),
                point_id=event.pointId,
                user_id=event.userId,
                event_metadata=event.metadata,
                event_key=event_key,
                cost=cost,
                is_paid=True,
            )
            return existing

        existing = db.query(models.AnalyticsEvent).filter(
            models.AnalyticsEvent.event_key == event_key
        ).first()
        if existing:
            return existing

    event_values = {
        "provider_id": event.providerId,
        "event_type": event.eventType.upper(),
        "point_id": event.pointId,
        "user_id": event.userId,
        "event_metadata": event.metadata,
        "event_key": event_key,
        "cost": cost,
        "is_paid": False,
    }
    if event.eventTime is not None:
        event_values["event_time"] = event.eventTime
    db_event = models.AnalyticsEvent(**event_values)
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
    paid: bool | None = None,
    sort: str = "newest",
) -> list[models.ProviderInvoice]:
    query = db.query(models.ProviderInvoice).filter(models.ProviderInvoice.provider_id == provider_id)
    if paid is not None:
        query = query.filter(models.ProviderInvoice.is_paid == paid)
    if sort == "amount_desc":
        query = query.order_by(models.ProviderInvoice.total_amount.desc())
    elif sort == "amount_asc":
        query = query.order_by(models.ProviderInvoice.total_amount.asc())
    elif sort == "activity_desc":
        query = query.order_by(
            (
                models.ProviderInvoice.searches_count
                + models.ProviderInvoice.clicks_count
                + models.ProviderInvoice.reservations_count
            ).desc()
        )
    elif sort == "activity_asc":
        query = query.order_by(
            (
                models.ProviderInvoice.searches_count
                + models.ProviderInvoice.clicks_count
                + models.ProviderInvoice.reservations_count
            ).asc()
        )
    elif sort == "oldest":
        query = query.order_by(models.ProviderInvoice.period_start_date.asc())
    else:
        query = query.order_by(models.ProviderInvoice.period_start_date.desc())
    return query.all()


def get_all_invoices(
    db: Session,
    paid: bool | None = None,
    sort: str = "newest",
) -> list[models.ProviderInvoice]:
    query = db.query(models.ProviderInvoice)
    if paid is not None:
        query = query.filter(models.ProviderInvoice.is_paid == paid)
    if sort == "amount_desc":
        query = query.order_by(models.ProviderInvoice.total_amount.desc())
    elif sort == "amount_asc":
        query = query.order_by(models.ProviderInvoice.total_amount.asc())
    elif sort == "activity_desc":
        query = query.order_by(
            (
                models.ProviderInvoice.searches_count
                + models.ProviderInvoice.clicks_count
                + models.ProviderInvoice.reservations_count
            ).desc()
        )
    elif sort == "activity_asc":
        query = query.order_by(
            (
                models.ProviderInvoice.searches_count
                + models.ProviderInvoice.clicks_count
                + models.ProviderInvoice.reservations_count
            ).asc()
        )
    elif sort == "oldest":
        query = query.order_by(models.ProviderInvoice.period_start_date.asc())
    else:
        query = query.order_by(models.ProviderInvoice.period_start_date.desc())
    return query.all()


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


def get_billable_events_in_period(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
) -> list[models.AnalyticsEvent]:
    return (
        db.query(models.AnalyticsEvent)
        .filter(
            models.AnalyticsEvent.provider_id == provider_id,
            func.date(models.AnalyticsEvent.event_time) >= start_date,
            func.date(models.AnalyticsEvent.event_time) <= end_date,
            models.AnalyticsEvent.event_type.in_(("SEARCH", "CLICK", "RESERVATION")),
        )
        .order_by(models.AnalyticsEvent.event_time.asc())
        .all()
    )


def create_invoice_from_events(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
    searches: int,
    clicks: int,
    reservations: int,
    subtotal_amount: Decimal,
    vat_rate: Decimal,
    vat_amount: Decimal,
    total_amount: Decimal,
    events: list[models.AnalyticsEvent],
) -> models.ProviderInvoice:
    invoice = models.ProviderInvoice(
        provider_id=provider_id,
        period_start_date=start_date,
        period_end_date=end_date,
        searches_count=searches,
        clicks_count=clicks,
        reservations_count=reservations,
        subtotal_amount=subtotal_amount,
        vat_rate=vat_rate,
        vat_amount=vat_amount,
        total_amount=total_amount,
        is_paid=False,
    )
    db.add(invoice)
    db.flush()
    for event in events:
        if event.event_key:
            db.add(models.BilledEventKey(event_key=event.event_key, invoice_id=invoice.analytics_id))
        db.delete(event)
    db.commit()
    db.refresh(invoice)
    return invoice


def mark_invoice_paid(
    db: Session,
    invoice_id: int,
) -> models.ProviderInvoice | None:
    invoice = get_invoice_by_id(db, invoice_id)
    if not invoice:
        return None
    invoice.is_paid = True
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
