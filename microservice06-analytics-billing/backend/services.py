from sqlalchemy.orm import Session
from decimal import Decimal
from datetime import date

import repositories
import schemas

# Fixed cost charged to the provider per reservation event.
COST_PER_RESERVATION = Decimal("1.00")


# ── Event Service ────────────────────────────────────────────

def process_event(db: Session, event: schemas.EventCreate) -> schemas.EventResponse:
    cost = Decimal("0.00")
    if event.eventType.upper() == "RESERVATION":
        cost = COST_PER_RESERVATION

    db_event = repositories.create_event(db, event, cost)
    return repositories.event_to_response(db_event)


# ── Analytics Service ────────────────────────────────────────

def get_provider_analytics(
    db: Session,
    provider_id: int,
) -> schemas.ProviderAnalyticsResponse:
    provider_name = repositories.get_provider_name(db, provider_id)
    return schemas.ProviderAnalyticsResponse(
        providerId=provider_id,
        providerName=provider_name or "unknown",
        totalSearches=repositories.count_events_by_type(db, provider_id, "SEARCH"),
        totalClicks=repositories.count_events_by_type(db, provider_id, "CLICK"),
        totalReservations=repositories.count_events_by_type(db, provider_id, "RESERVATION"),
    )


def get_global_analytics(
    db: Session,
    provider_filter: str | None = None,
) -> schemas.GlobalAnalyticsResponse:
    total_events = repositories.get_total_event_count(db)
    event_counts = repositories.get_global_event_counts(db)
    events_by_type = {etype: count for etype, count in event_counts}
    top_providers = repositories.get_top_providers_by_reservations(db)
    top_list = [
        {"providerId": row.provider_id, "reservations": row.res_count}
        for row in top_providers
    ]
    return schemas.GlobalAnalyticsResponse(
        totalEvents=total_events,
        eventsByType=events_by_type,
        topProvidersByReservations=top_list,
    )


# ── Invoice Service ──────────────────────────────────────────

def get_invoices_for_provider(
    db: Session,
    provider_id: int,
) -> list[schemas.InvoiceResponse]:
    invoices = repositories.get_invoices_for_provider(db, provider_id)
    provider_name = repositories.get_provider_name(db, provider_id)
    return [repositories.invoice_to_response(inv, provider_name) for inv in invoices]


def get_invoice_by_id(
    db: Session,
    invoice_id: int,
) -> schemas.InvoiceResponse | None:
    invoice = repositories.get_invoice_by_id(db, invoice_id)
    if not invoice:
        return None
    provider_name = repositories.get_provider_name(db, invoice.provider_id)
    return repositories.invoice_to_response(invoice, provider_name)


def generate_invoice(
    db: Session,
    provider_id: int,
    start_date: date,
    end_date: date,
) -> schemas.InvoiceResponse:
    # Return existing invoice if already generated for this period
    existing = repositories.get_invoice_for_period(db, provider_id, start_date, end_date)
    if existing:
        provider_name = repositories.get_provider_name(db, provider_id)
        return repositories.invoice_to_response(existing, provider_name)

    # Calculate counts from events
    searches = repositories.count_events_in_period(db, provider_id, "SEARCH", start_date, end_date)
    clicks = repositories.count_events_in_period(db, provider_id, "CLICK", start_date, end_date)
    reservations = repositories.count_events_in_period(db, provider_id, "RESERVATION", start_date, end_date)
    total_amount = repositories.sum_cost_in_period(db, provider_id, start_date, end_date)

    # Create and persist the invoice
    invoice = repositories.create_invoice(
        db, provider_id, start_date, end_date,
        searches, clicks, reservations, total_amount,
    )
    provider_name = repositories.get_provider_name(db, provider_id)
    return repositories.invoice_to_response(invoice, provider_name)


# ── Provider Service ─────────────────────────────────────────

def register_provider(
    db: Session,
    request: schemas.ProviderRegisterRequest,
) -> dict:
    repositories.upsert_provider(db, request.providerId, request.providerName)
    return {"status": "registered", "providerId": request.providerId}
