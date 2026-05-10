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
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    last_checked_at    TIMESTAMP,
    provider_id        INTEGER
);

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

INSERT INTO provider_config(provider_config_id, provider_name, base_url, auth_type, is_active, provider_id)
VALUES
    (1, 'redPlug',   'https://davinci.softlab.ntua.gr/saas26/redPlug/api',   'Bearer', TRUE, 1),
    (2, 'greenPlug', 'https://davinci.softlab.ntua.gr/saas26/greenPlug/api', 'Bearer', TRUE, 2),
    (3, 'bluePlug',  'https://davinci.softlab.ntua.gr/saas26/bluePlug/api',  'Bearer', TRUE, 3)
ON CONFLICT (provider_name) DO UPDATE
SET
    base_url = EXCLUDED.base_url,
    api_key = NULL,
    auth_type = EXCLUDED.auth_type,
    is_active = EXCLUDED.is_active,
    provider_id = EXCLUDED.provider_id;
