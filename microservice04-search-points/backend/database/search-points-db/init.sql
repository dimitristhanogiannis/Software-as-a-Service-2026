-- ============================================================
-- Search Points Database  (PostgreSQL)
-- Aggregated/cached charging points across all providers
-- ============================================================

CREATE TABLE IF NOT EXISTS provider (
    provider_id   INTEGER PRIMARY KEY,
    provider_name VARCHAR(255) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS charging_point (
    point_id            SERIAL PRIMARY KEY,
    provider_id         INTEGER NOT NULL
                        REFERENCES provider(provider_id) ON DELETE CASCADE,
    pointid             VARCHAR(20) NOT NULL,
    lon                 VARCHAR(20) NOT NULL,     -- WGS84
    lat                 VARCHAR(20) NOT NULL,     -- WGS84
    status              VARCHAR(20) NOT NULL,     -- available/charging/reserved/malfunction/offline
    cap                 INTEGER     NOT NULL,     -- max kW
    reservationendtime  TIMESTAMP,
    kwhprice            REAL,
    connector_type      VARCHAR(255),
    location_name       VARCHAR(255),
    address             VARCHAR(500),
    last_synced_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (provider_id, pointid)
);

CREATE INDEX IF NOT EXISTS idx_cp_status ON charging_point(status);
CREATE INDEX IF NOT EXISTS idx_cp_geo    ON charging_point(lat, lon);

-- Seed: replica of providers
INSERT INTO provider(provider_id, provider_name) VALUES
    (1, 'redPlug'), (2, 'greenPlug'), (3, 'bluePlug')
ON CONFLICT DO NOTHING;
