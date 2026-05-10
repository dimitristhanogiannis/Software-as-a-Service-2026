-- ============================================================
-- Analytics & Billing Database  (PostgreSQL)
-- Tracks events and produces provider invoices
-- ============================================================

CREATE TABLE IF NOT EXISTS provider (
    provider_id   INTEGER PRIMARY KEY,
    provider_name VARCHAR(255) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS analytics_event (
    event_id     SERIAL PRIMARY KEY,
    provider_id  INTEGER NOT NULL
                 REFERENCES provider(provider_id) ON DELETE CASCADE,
    event_time   TIMESTAMP   NOT NULL DEFAULT CURRENT_TIMESTAMP,
    event_type   VARCHAR(50) NOT NULL,   -- SEARCH / CLICK / RESERVATION / LOGIN ...
    point_id     INTEGER,
    user_id      INTEGER,
    metadata     VARCHAR(255),
    cost         NUMERIC(12,2) DEFAULT 0,
    is_paid      BOOLEAN DEFAULT FALSE
);

ALTER TABLE analytics_event ADD COLUMN IF NOT EXISTS cost NUMERIC(12,2) DEFAULT 0;
ALTER TABLE analytics_event ADD COLUMN IF NOT EXISTS is_paid BOOLEAN DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_ev_time   ON analytics_event(event_time);
CREATE INDEX IF NOT EXISTS idx_ev_type   ON analytics_event(event_type);
CREATE INDEX IF NOT EXISTS idx_ev_prov_t ON analytics_event(provider_id, event_time);

CREATE TABLE IF NOT EXISTS provider_invoice (
    analytics_id        SERIAL PRIMARY KEY,
    provider_id         INTEGER NOT NULL
                        REFERENCES provider(provider_id) ON DELETE CASCADE,
    period_start_date   DATE NOT NULL,
    period_end_date     DATE NOT NULL,
    searches_count      INTEGER DEFAULT 0,
    clicks_count        INTEGER DEFAULT 0,
    reservations_count  INTEGER DEFAULT 0,
    total_amount        NUMERIC(12,2) DEFAULT 0,
    is_paid             BOOLEAN DEFAULT FALSE,
    UNIQUE (provider_id, period_start_date, period_end_date)
);

ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS searches_count INTEGER DEFAULT 0;
ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS clicks_count INTEGER DEFAULT 0;
ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS reservations_count INTEGER DEFAULT 0;
ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS total_amount NUMERIC(12,2) DEFAULT 0;
ALTER TABLE provider_invoice ADD COLUMN IF NOT EXISTS is_paid BOOLEAN DEFAULT FALSE;

-- Seed: replica of providers
INSERT INTO provider(provider_id, provider_name) VALUES
    (1, 'redPlug'), (2, 'greenPlug'), (3, 'bluePlug')
ON CONFLICT DO NOTHING;
