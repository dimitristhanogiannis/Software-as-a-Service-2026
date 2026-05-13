from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime, date
from decimal import Decimal


# ── Request Schemas (camelCase to match Orchestrator) ─────────

class EventCreate(BaseModel):
    providerId: int
    eventType: str
    eventTime: Optional[datetime] = None
    pointId: Optional[int] = None
    userId: Optional[int] = None
    metadata: Optional[str] = None
    eventKey: Optional[str] = None


class ProviderRegisterRequest(BaseModel):
    providerId: int
    providerName: str


class InvoiceGenerateRequest(BaseModel):
    providerId: int
    periodStartDate: str
    periodEndDate: str


# ── Response Schemas (camelCase for consistency) ──────────────

class EventResponse(BaseModel):
    eventId: int
    providerId: int
    eventTime: datetime
    eventType: str
    pointId: Optional[int] = None
    userId: Optional[int] = None
    metadata: Optional[str] = None
    eventKey: Optional[str] = None
    cost: Decimal
    isPaid: bool


class ProviderAnalyticsResponse(BaseModel):
    providerId: int
    providerName: str
    totalSearches: int
    totalClicks: int
    totalReservations: int


class GlobalAnalyticsResponse(BaseModel):
    totalEvents: int
    eventsByType: Dict[str, int]
    topProvidersByReservations: List[Dict[str, Any]]


class InvoiceResponse(BaseModel):
    analyticsId: int
    providerId: int
    providerName: Optional[str] = None
    periodStartDate: date
    periodEndDate: date
    searchesCount: int
    clicksCount: int
    reservationsCount: int
    searchUnitFee: Decimal
    clickUnitFee: Decimal
    reservationUnitFee: Decimal
    searchesAmount: Decimal
    clicksAmount: Decimal
    reservationsAmount: Decimal
    subtotalAmount: Decimal
    vatRate: Decimal
    vatAmount: Decimal
    totalAmount: Decimal
    isPaid: bool
