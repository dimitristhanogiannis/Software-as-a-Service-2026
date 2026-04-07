CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE search_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id UUID,
    provider_filter TEXT,
    city_filter TEXT,
    status_filter TEXT,
    bbox TEXT,
    result_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE point_view_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id UUID,
    charging_point_id UUID NOT NULL,
    provider_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE reservation_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reservation_id UUID,
    provider_id UUID,
    charging_point_id UUID,
    action TEXT NOT NULL,
    result TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE status_update_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID,
    charging_point_id UUID NOT NULL,
    old_status TEXT,
    new_status TEXT,
    provider_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE export_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID NOT NULL,
    export_type TEXT NOT NULL,
    file_name TEXT NOT NULL,
    requested_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE notification_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID,
    user_id UUID,
    channel TEXT NOT NULL,
    notification_type TEXT NOT NULL,
    delivery_status TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_search_logs_created_at ON search_logs(created_at);
CREATE INDEX idx_point_view_logs_point ON point_view_logs(charging_point_id);
CREATE INDEX idx_reservation_logs_provider ON reservation_logs(provider_id);
CREATE INDEX idx_status_update_logs_point ON status_update_logs(charging_point_id);
CREATE INDEX idx_export_logs_provider ON export_logs(provider_id);
CREATE INDEX idx_notification_logs_provider ON notification_logs(provider_id);
