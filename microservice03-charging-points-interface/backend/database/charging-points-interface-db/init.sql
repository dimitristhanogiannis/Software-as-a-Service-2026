-- ============================================================
-- Charging Points Interface Database (PostgreSQL)
--
-- Stores provider connection configuration and an optional cache of
-- normalized charging points returned through the CPI backend.
-- ============================================================

CREATE TABLE IF NOT EXISTS provider_config (
    provider_config_id SERIAL PRIMARY KEY,
    provider_name      VARCHAR(255) NOT NULL UNIQUE,
    base_url           VARCHAR(500) NOT NULL,
    api_key            VARCHAR(255),
    auth_type          VARCHAR(50) NOT NULL DEFAULT 'Bearer',
    api_type           VARCHAR(50),
    last_checked_at    TIMESTAMP,
    provider_id        INTEGER
);

ALTER TABLE provider_config ADD COLUMN IF NOT EXISTS api_type VARCHAR(50);
ALTER TABLE provider_config DROP COLUMN IF EXISTS is_active;

CREATE TABLE IF NOT EXISTS cached_point (
    cache_id             SERIAL PRIMARY KEY,
    pointid              VARCHAR(50) NOT NULL,
    provider_name        VARCHAR(255) NOT NULL
                         REFERENCES provider_config(provider_name) ON DELETE CASCADE,
    saasplug_id          VARCHAR(320) NOT NULL UNIQUE,
    status               VARCHAR(20) NOT NULL,
    lon                  NUMERIC(12, 8),
    lat                  NUMERIC(12, 8),
    cap                  INTEGER,
    price_per_kwh        NUMERIC(10, 4),
    connector_type       VARCHAR(255),
    location_name        VARCHAR(255),
    address              VARCHAR(500),
    reservation_end_time TIMESTAMP,
    cached_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    raw_payload          JSONB,
    UNIQUE (provider_name, pointid)
);

CREATE INDEX IF NOT EXISTS idx_cached_point_provider ON cached_point(provider_name);
CREATE INDEX IF NOT EXISTS idx_cached_point_status ON cached_point(status);
CREATE INDEX IF NOT EXISTS idx_cached_point_cached_at ON cached_point(cached_at);
