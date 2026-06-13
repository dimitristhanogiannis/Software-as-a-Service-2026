from sqlalchemy.orm import Session
from decimal import Decimal
from datetime import date

import repositories
import schemas

SEARCH_SHOW_FEE = Decimal("0.00")
CLICK_FEE = Decimal("0.00")
RESERVATION_COMPLETED_FEE = Decimal("1.00")
VAT_RATE = Decimal("0.24")


class NoBillableAmountError(ValueError):
    pass


# ── Event Service ────────────────────────────────────────────

def process_event(db: Session, event: schemas.EventCreate) -> schemas.EventResponse:
    costs = {
        "SEARCH": SEARCH_SHOW_FEE,
        "CLICK": CLICK_FEE,
        "RESERVATION": RESERVATION_COMPLETED_FEE,
    }
    cost = costs.get(event.eventType.upper(), Decimal("0.00"))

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
    paid: bool | None = None,
    sort: str = "newest",
) -> list[schemas.InvoiceResponse]:
    invoices = repositories.get_invoices_for_provider(db, provider_id, paid=paid, sort=sort)
    provider_name = repositories.get_provider_name(db, provider_id)
    return [repositories.invoice_to_response(inv, provider_name) for inv in invoices]


def get_all_invoices(
    db: Session,
    paid: bool | None = None,
    sort: str = "newest",
) -> list[schemas.InvoiceResponse]:
    invoices = repositories.get_all_invoices(db, paid=paid, sort=sort)
    return [
        repositories.invoice_to_response(invoice, repositories.get_provider_name(db, invoice.provider_id))
        for invoice in invoices
    ]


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
    events = repositories.get_billable_reservation_events_in_period(db, provider_id, start_date, end_date)
    searches = 0
    clicks = 0
    reservations = sum(1 for event in events if event.event_type == "RESERVATION")
    subtotal_amount = sum((event.cost for event in events), Decimal("0.00"))
    vat_amount = (subtotal_amount * VAT_RATE).quantize(Decimal("0.01"))
    total_amount = subtotal_amount + vat_amount

    if total_amount <= Decimal("0.00"):
        raise NoBillableAmountError("No uninvoiced amount is owed for the selected period")

    invoice = repositories.create_invoice_from_events(
        db, provider_id, start_date, end_date,
        searches, clicks, reservations, subtotal_amount, VAT_RATE, vat_amount,
        total_amount, events,
    )
    provider_name = repositories.get_provider_name(db, provider_id)
    return repositories.invoice_to_response(invoice, provider_name)


def mark_invoice_paid(
    db: Session,
    invoice_id: int,
) -> schemas.InvoiceResponse | None:
    invoice = repositories.mark_invoice_paid(db, invoice_id)
    if not invoice:
        return None
    provider_name = repositories.get_provider_name(db, invoice.provider_id)
    return repositories.invoice_to_response(invoice, provider_name)


# ── Provider Service ─────────────────────────────────────────

def register_provider(
    db: Session,
    request: schemas.ProviderRegisterRequest,
) -> dict:
    repositories.upsert_provider(db, request.providerId, request.providerName)
    return {"status": "registered", "providerId": request.providerId}
