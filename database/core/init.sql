CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TYPE app_role AS ENUM ('EV_USER', 'PROVIDER_ADMIN', 'OPERATOR');
CREATE TYPE user_status AS ENUM ('ACTIVE', 'INACTIVE', 'SUSPENDED');
CREATE TYPE provider_status AS ENUM ('PENDING', 'ACTIVE', 'SUSPENDED');
CREATE TYPE point_status AS ENUM ('AVAILABLE', 'BUSY', 'OFFLINE', 'UNKNOWN', 'OUT_OF_SERVICE');
CREATE TYPE reservation_status AS ENUM ('PENDING', 'CONFIRMED', 'REJECTED', 'EXPIRED', 'CANCELLED');
CREATE TYPE invoice_status AS ENUM ('ISSUED', 'PAID', 'OVERDUE', 'VOID');
CREATE TYPE payment_status AS ENUM ('PENDING', 'SUCCESS', 'FAILED', 'REFUNDED');

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role app_role NOT NULL,
    status user_status NOT NULL DEFAULT 'ACTIVE',
    phone_number TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT users_email_lowercase_ck CHECK (email = lower(email))
);

CREATE TABLE providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE,
    legal_name TEXT NOT NULL,
    tax_id TEXT,
    billing_email TEXT,
    support_email TEXT,
    support_phone TEXT,
    api_base_url TEXT NOT NULL,
    auth_type TEXT NOT NULL,
    status provider_status NOT NULL DEFAULT 'PENDING',
    registered_by UUID REFERENCES users(id),
    registered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE provider_credentials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    key_name TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    rotated_at TIMESTAMPTZ,
    UNIQUE (provider_id, key_name)
);

CREATE TABLE provider_users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    is_primary_contact BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider_id, user_id)
);

CREATE TABLE charging_points (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    external_point_id TEXT NOT NULL,
    title TEXT NOT NULL,
    external_station_id TEXT,
    address TEXT,
    city TEXT,
    country TEXT,
    access_type TEXT,
    operator_name TEXT,
    connector_types TEXT[] NOT NULL DEFAULT '{}',
    max_power_kw NUMERIC(8,2),
    reservation_fee NUMERIC(10,2),
    currency CHAR(3) NOT NULL DEFAULT 'EUR',
    coming_soon BOOLEAN NOT NULL DEFAULT FALSE,
    latitude NUMERIC(9,6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude NUMERIC(9,6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    current_status point_status NOT NULL DEFAULT 'UNKNOWN',
    last_status_at TIMESTAMPTZ,
    last_status_source TEXT,
    raw_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_point_id),
    CONSTRAINT charging_points_max_power_nonneg CHECK (max_power_kw IS NULL OR max_power_kw >= 0),
    CONSTRAINT charging_points_reservation_fee_nonneg CHECK (reservation_fee IS NULL OR reservation_fee >= 0)
);

CREATE TABLE charging_point_connectors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    charging_point_id UUID NOT NULL REFERENCES charging_points(id) ON DELETE CASCADE,
    external_connector_id TEXT,
    connector_type TEXT,
    power_kw NUMERIC(8,2),
    current_type TEXT,
    status TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT charging_point_connectors_power_nonneg CHECK (power_kw IS NULL OR power_kw >= 0),
    UNIQUE (charging_point_id, external_connector_id)
);

CREATE TABLE tariff_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    charging_point_id UUID NOT NULL REFERENCES charging_points(id) ON DELETE CASCADE,
    reservation_fee NUMERIC(10,2) NOT NULL CHECK (reservation_fee >= 0),
    energy_price NUMERIC(10,4),
    currency CHAR(3) NOT NULL DEFAULT 'EUR',
    valid_from TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE reservations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    charging_point_id UUID NOT NULL REFERENCES charging_points(id) ON DELETE CASCADE,
    tariff_snapshot_id UUID REFERENCES tariff_snapshots(id),
    provider_reservation_ref TEXT,
    status reservation_status NOT NULL DEFAULT 'PENDING',
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    requested_duration_minutes INTEGER,
    provider_response_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    expires_at TIMESTAMPTZ,
    reserved_from TIMESTAMPTZ,
    reserved_until TIMESTAMPTZ,
    confirmed_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ,
    rejection_reason TEXT,
    CONSTRAINT reservations_duration_nonneg CHECK (requested_duration_minutes IS NULL OR requested_duration_minutes > 0)
);

CREATE TABLE billable_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    reservation_id UUID REFERENCES reservations(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    amount NUMERIC(10,2) NOT NULL CHECK (amount >= 0),
    currency CHAR(3) NOT NULL DEFAULT 'EUR',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    invoice_number TEXT NOT NULL UNIQUE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    total_amount NUMERIC(10,2) NOT NULL CHECK (total_amount >= 0),
    currency CHAR(3) NOT NULL DEFAULT 'EUR',
    status invoice_status NOT NULL DEFAULT 'ISSUED',
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at TIMESTAMPTZ,
    paid_at TIMESTAMPTZ
);

CREATE TABLE invoice_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    billable_event_id UUID REFERENCES billable_events(id) ON DELETE SET NULL,
    description TEXT NOT NULL,
    line_amount NUMERIC(10,2) NOT NULL CHECK (line_amount >= 0)
);

CREATE TABLE payments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    gateway_name TEXT NOT NULL,
    external_payment_ref TEXT,
    amount NUMERIC(10,2) NOT NULL CHECK (amount >= 0),
    status payment_status NOT NULL DEFAULT 'PENDING',
    provider_response_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    failure_reason TEXT,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    paid_at TIMESTAMPTZ
);

CREATE INDEX idx_users_role ON users(role);
CREATE INDEX idx_users_status ON users(status);
CREATE INDEX idx_provider_users_provider ON provider_users(provider_id);
CREATE INDEX idx_provider_users_user ON provider_users(user_id);
CREATE INDEX idx_charging_points_provider ON charging_points(provider_id);
CREATE INDEX idx_charging_points_city ON charging_points(city);
CREATE INDEX idx_charging_points_status ON charging_points(current_status);
CREATE INDEX idx_reservations_point ON reservations(charging_point_id);
CREATE INDEX idx_reservations_user ON reservations(user_id);
CREATE INDEX idx_billable_events_provider ON billable_events(provider_id);
CREATE INDEX idx_invoices_provider ON invoices(provider_id);
