from sqlalchemy import Column, Integer, String, Boolean, Numeric, Date, ForeignKey, DateTime, text
from sqlalchemy.orm import relationship

from database import Base


class Provider(Base):
    __tablename__ = "provider"

    provider_id = Column(Integer, primary_key=True, index=True)
    provider_name = Column(String(255), unique=True, nullable=False)


class AnalyticsEvent(Base):
    __tablename__ = "analytics_event"

    event_id = Column(Integer, primary_key=True, index=True)
    provider_id = Column(Integer, ForeignKey("provider.provider_id", ondelete="CASCADE"), nullable=False)
    event_time = Column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"), index=True)
    event_type = Column(String(50), nullable=False, index=True)
    point_id = Column(Integer, nullable=True)
    user_id = Column(Integer, nullable=True)
    event_metadata = Column("metadata", String(255), nullable=True)
    event_key = Column(String(255), nullable=True, unique=True)
    cost = Column(Numeric(12, 2), default=0)
    is_paid = Column(Boolean, default=False)

    provider = relationship("Provider")


class ProviderInvoice(Base):
    __tablename__ = "provider_invoice"

    analytics_id = Column(Integer, primary_key=True, index=True)
    provider_id = Column(Integer, ForeignKey("provider.provider_id", ondelete="CASCADE"), nullable=False)
    period_start_date = Column(Date, nullable=False)
    period_end_date = Column(Date, nullable=False)
    searches_count = Column(Integer, default=0)
    clicks_count = Column(Integer, default=0)
    reservations_count = Column(Integer, default=0)
    subtotal_amount = Column(Numeric(12, 2), default=0)
    vat_rate = Column(Numeric(5, 4), default=0.24)
    vat_amount = Column(Numeric(12, 2), default=0)
    total_amount = Column(Numeric(12, 2), default=0)
    is_paid = Column(Boolean, default=False)

    provider = relationship("Provider")


class BilledEventKey(Base):
    __tablename__ = "billed_event_key"

    event_key = Column(String(255), primary_key=True)
    invoice_id = Column(Integer, nullable=True)
    billed_at = Column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"))
